# ============================================================
# STEP 2 - LOCAL SYNTHETIC DATA GENERATOR  (Privacy-Safe Analysis Kit v1.0.0)
# ------------------------------------------------------------
# Reads profiler_output/metadata.json (from step 1) and builds an
# entirely fictional dataset with the same STRUCTURE and LOGIC:
#   - every table, with the same column aliases, types and formats
#   - links between tables: child keys come from the parent table,
#     with the same share of orphans, so joins behave the same way
#   - rules: totals that equal quantity x price, dates in the right
#     order, each product mapped to one category, etc.
#   - missing values, duplicates, quality problems and odd values
#
# Runs fully offline and never reads the real data.
# Output: synthetic_data/
#   one table  -> synthetic_dataset.csv
#   several    -> synthetic_dataset.xlsx (one sheet per table)
#                 + table_01.csv, table_02.csv ... (for R or other tools)
# ============================================================

import json
import string
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from kit_common import (band_rate, band_upper, band_lower, parse_number_text, to_dates,
                        special_kind, nhs_check_digit)

# ============================================================
# 1. CONFIGURATION
# ============================================================

METADATA_PATH = "profiler_output/metadata.json"
OUTPUT_DIR = "synthetic_data"

RANDOM_SEED = 42

# Row counts. None = automatic from the metadata ranges.
# Override per table, e.g. {"table_01": 5000, "table_02": 400}.
ROWS_PER_TABLE = {}
MAX_AUTO_ROWS = 20_000

# Typical size of numbers when the metadata gives no magnitude.
DEFAULT_NUMBER_SCALE = 500

# Latest date in the fictional data.
END_DATE = datetime(2025, 12, 31)

# Rates for injected data-quality problems (when the metadata notes them).
SPACE_ISSUE_RATE = 0.05
CASE_ISSUE_RATE = 0.05
PLACEHOLDER_RATE = 0.03
MIXED_TYPE_RATE = 0.30

# Stress test: a small share of common real-world problems even if the
# profiler did not see them (impossible dates, "#VALUE!", accented text,
# extreme numbers, rare new categories). 0 = off.
EDGE_CASE_RATE = 0.005

# Copy links between tables and logical rules from the metadata.
ENFORCE_LINKS = True
ENFORCE_RULES = True

# ============================================================
# 2. SET-UP
# ============================================================

rng = np.random.default_rng(RANDOM_SEED)

try:
    from faker import Faker
    fake = Faker("en_GB")
    Faker.seed(RANDOM_SEED)
except ImportError:
    fake = None

FIRST_NAMES = ["Alex", "Sam", "Jordan", "Taylor", "Morgan", "Casey", "Riley",
               "Jamie", "Avery", "Quinn", "Rowan", "Harper", "Ellis", "Reese",
               "Skyler", "Drew", "Blake", "Cameron", "Logan", "Parker"]
LAST_NAMES = ["Ashford", "Brook", "Calder", "Denholm", "Everly", "Fenwick",
              "Garland", "Hollis", "Ingram", "Jarvis", "Kendall", "Linton",
              "Marlow", "Norbury", "Oakley", "Pemberton", "Quarry", "Radley",
              "Stanton", "Thornby"]
TOWNS = ["Ashbury", "Brockwell", "Coldmere", "Dunford", "Elmstead",
         "Fairholt", "Greywick", "Hallowby", "Ivybridge Vale", "Kestrel Bay"]
WORDS = ("data sample record order item service product review update "
         "customer request process status general note check follow").split()

# ============================================================
# 3. VALUE GENERATORS (all values are invented)
# ============================================================

def person_names(n):
    if fake:
        return [fake.name() for _ in range(n)]
    return [f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            for _ in range(n)]


def emails(n):
    return [f"user{i:06d}@example.com" for i in rng.permutation(n * 3)[:n]]


def phones(n):
    # 07700 900000-900999 is reserved by Ofcom for fiction.
    return [f"07700 900{rng.integers(0, 1000):03d}" for _ in range(n)]


def postcodes(n):
    letters = string.ascii_uppercase
    return [f"{rng.choice(list(letters))}{rng.choice(list(letters))}"
            f"{rng.integers(1, 30)} {rng.integers(1, 10)}"
            f"{rng.choice(list(letters))}{rng.choice(list(letters))}"
            for _ in range(n)]


def codes(n, prefix="REF"):
    return [f"{prefix}-{i:07d}" for i in rng.permutation(n * 5)[:n]]


def sentences(n):
    return [" ".join(rng.choice(WORDS, rng.integers(8, 20))).capitalize() + "."
            for _ in range(n)]


def short_text(n, length_hint):
    k = 1 if not length_hint or length_hint.startswith("short") else \
        3 if length_hint.startswith("medium") else 8
    return [" ".join(rng.choice(WORDS, k)).title() for _ in range(n)]


def categories(n, n_categories, name_hint):
    n_categories = max(1, n_categories)
    if name_hint and "location" in name_hint.lower():
        labels = (TOWNS * (n_categories // len(TOWNS) + 1))[:n_categories]
        labels = [f"{t}" if i < len(TOWNS) else f"{t} {i}"
                  for i, t in enumerate(labels)]
    else:
        labels = [f"Category {chr(65 + i)}" if i < 26 else f"Category {i + 1}"
                  for i in range(n_categories)]
    weights = rng.dirichlet(np.ones(n_categories) * 1.5)
    return list(rng.choice(labels, n, p=weights))


def numbers(n, col):
    """Create numeric values following the shape hints."""
    scale = {
        "below 1": 0.5, "units": 5, "tens": 50, "hundreds": 500,
        "thousands": 5_000, "millions": 5_000_000,
        "billions or more": 5_000_000_000,
    }.get(col.get("typical_magnitude")) if isinstance(col.get("typical_magnitude"), str) \
        else col.get("typical_magnitude")
    if not scale:
        # Keep the real size order between columns (rank 1 = largest).
        rank = col.get("size_rank_among_numeric_columns")
        scale = DEFAULT_NUMBER_SCALE / (1.5 ** min(rank - 1, 12)) if rank \
            else DEFAULT_NUMBER_SCALE
    value_range = col.get("typical_range")
    spread = {"narrow": 0.1, "moderate": 0.3, "wide": 0.6,
              "very wide": 1.2}.get(col.get("spread"), 0.25)
    distinct_upper = band_upper(col.get("distinct_value_band", "1-10"))

    # NHS numbers stored as numbers: fictional test range (999...).
    if (col.get("format_hint") or "").startswith("NHS"):
        return np.array([float(v.replace(" ", "")) for v in nhs_numbers(n, spaced=False)])

    # Identifier-like: unique whole numbers.
    if col.get("whole_numbers_only") and (
            col.get("all_non_null_values_unique") or
            (col.get("uniqueness_percentage_band") in ("75-100%", "100%")
             and distinct_upper > 100)):
        start = 1 if distinct_upper <= 1000 else 100_001
        return rng.permutation(np.arange(start, start + n)).astype(float)

    # Few distinct values: flags or small codes.
    if distinct_upper <= 10:
        k = 2 if distinct_upper <= 2 else int(rng.integers(3, distinct_upper + 1))
        start = 0 if col.get("contains_zero_values", True) else 1
        return rng.choice(np.arange(start, start + k), n).astype(float)

    shape = col.get("distribution_shape", "roughly symmetric")
    zero_rate = band_rate(col.get("zero_percentage_band", "0%"))
    if shape.startswith("right") and col.get("whole_numbers_only") and zero_rate > 0:
        # Count data (e.g. read counts, admissions): overdispersed integers.
        mean = max(scale / 10, 1)
        values = rng.negative_binomial(1.5, 1.5 / (1.5 + mean), n).astype(float)
    elif shape.startswith("right"):
        values = rng.lognormal(np.log(scale), min(0.3 + spread, 1.5), n)
    elif value_range and value_range[1] > value_range[0]:
        # Use the typical range (rounded): centre and width.
        low, high = value_range
        values = rng.normal((low + high) / 2, (high - low) / 4.65, n)
        if shape.startswith("left"):
            values = high - np.abs(values - high) * 0.8
    elif shape.startswith("left"):
        values = scale * 2 - rng.lognormal(np.log(scale / 2), 0.5, n)
    else:
        values = rng.normal(scale, scale * spread, n)

    negative_rate = band_rate(col.get("negative_percentage_band", "0%"))
    if value_range and value_range[0] < 0 and not shape.startswith("right"):
        pass                                     # range already includes negatives
    elif col.get("contains_negative_values"):
        flip = rng.random(n) < (negative_rate or 0.1)
        values = np.abs(values)
        values[flip] = -values[flip]
    else:
        values = np.abs(values)
    if value_range and value_range[1] > value_range[0]:
        values = np.clip(values, value_range[0], value_range[1])

    outlier_rate = band_rate(col.get("outlier_percentage_band", "0%"))
    if outlier_rate > 0:
        idx = rng.random(n) < outlier_rate
        values[idx] = values[idx] * rng.uniform(4, 10, idx.sum())

    if zero_rate > 0:
        values[rng.random(n) < zero_rate] = 0
    elif col.get("contains_zero_values") and "zero_percentage_band" not in col:
        values[rng.random(n) < 0.02] = 0

    if col.get("whole_numbers_only") or col.get("field_type") == "Integer":
        values = np.round(values)
    else:
        decimals = int(col.get("decimal_places", 2))
        if scale and scale < 1:      # e.g. p-values: keep enough digits
            decimals = max(decimals, int(-np.floor(np.log10(scale))) + 3)
        values = np.round(values, decimals)
    return values


def dates(n, col):
    span_days = {
        "under 1 month": 28, "1-12 months": 300,
        "1-5 years": 3 * 365, "more than 5 years": 8 * 365,
    }.get(col.get("date_span_band"), 2 * 365)
    offsets = rng.integers(0, span_days, n)
    result = [END_DATE - timedelta(days=int(d)) for d in offsets]
    if col.get("includes_time_of_day"):
        result = [d + timedelta(minutes=int(rng.integers(0, 1440)))
                  for d in result]
    return pd.Series(result)


def date_strftime(format_hint):
    """Turn the profiler's format label into a strftime pattern."""
    hint = format_hint or "%Y-%m-%d"
    if hint.startswith("%"):
        return hint
    month_first = "(month first)" in hint
    if hint.startswith("DD/MM/YYYY HH:MM"):
        return "%m/%d/%Y %H:%M" if month_first else "%d/%m/%Y %H:%M"
    if hint.startswith("DD/MM"):
        return "%m/%d/%Y" if month_first else "%d/%m/%Y"
    if hint.startswith("DD-MM"):
        return "%m-%d-%Y" if month_first else "%d-%m-%Y"
    if hint.startswith("DD.MM"):
        return "%d.%m.%Y"
    if hint.startswith("D Mon"):
        return "%d %b %Y"
    if hint.startswith("Mon D"):
        return "%b %d, %Y"
    if hint.startswith("YYYYMMDD"):
        return "%Y%m%d"
    return "%Y-%m-%d"


def numbers_as_text(values, format_hint, decimals=2):
    hint = (format_hint or "").lower()
    out = []
    if "unit suffix" in hint or "scientific" in hint or "qualifiers" in hint:
        for v in values:
            text = f"{v:.2e}" if "scientific" in hint else f"{v:.{decimals}f}"
            if "qualifiers" in hint and rng.random() < 0.03:
                text = "<" + f"{abs(v) / 10:.{max(decimals, 1)}f}"
            if "unit suffix" in hint:
                text += " units"
            out.append(text)
        return out
    if "european" in hint:
        for v in values:
            text = f"{abs(v):,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")
            if "currency" in hint:
                text += " \u20ac"
            out.append(("-" if v < 0 else "") + text)
        return out
    for v in values:
        if "thousands separator" in hint:
            text = f"{abs(v):,.2f}"
        else:
            text = f"{abs(v):.2f}"
        if "currency" in hint:
            text = "£" + text
        if v < 0:
            text = f"({text})" if "brackets" in hint else "-" + text
        if "percent" in hint:
            text += "%"
        out.append(text)
    return out

# ============================================================
# 4. BUILD ONE COLUMN
# ============================================================

def nhs_numbers(n, spaced=True):
    """Fictional NHS numbers from the 999 test range, valid check digit."""
    out = []
    while len(out) < n:
        first9 = "999" + "".join(str(d) for d in rng.integers(0, 10, 6))
        check = nhs_check_digit(first9)
        if check is None:
            continue
        number = first9 + str(check)
        out.append(f"{number[:3]} {number[3:6]} {number[6:]}" if spaced else number)
    return out


def from_mask(mask, n, unique, same_letters):
    """'AAA-999999' -> 'QZK-482913' (letters fixed per column if the real
    data uses the same letters every time)."""
    fixed = {i: rng.choice(list(string.ascii_uppercase)) for i, ch in enumerate(mask)
             if ch == "A"}
    fixed.update({i: rng.choice(list(string.ascii_lowercase)) for i, ch in enumerate(mask)
                  if ch == "a"})
    digit_slots = mask.count("9")
    if digit_slots == 0:                       # letters only, e.g. 'A' or 'AAA'
        pool, attempts = set(), 0
        while len(pool) < n and attempts < n * 50:
            attempts += 1
            pool.add("".join(rng.choice(list(string.ascii_uppercase)) if ch == "A" else
                             rng.choice(list(string.ascii_lowercase)) if ch == "a" else ch
                             for ch in mask))
        pool = list(pool)
        return pool if len(pool) >= n else list(rng.choice(pool, n))
    numbers_ = (rng.permutation(min(10 ** digit_slots, max(n * 3, 10)))[:n]
                if unique else rng.integers(0, 10 ** digit_slots, n))
    out = []
    for value in numbers_:
        digits = iter(str(int(value)).zfill(digit_slots)[-digit_slots:])
        chars = []
        for i, ch in enumerate(mask):
            if ch == "9":
                chars.append(next(digits))
            elif ch in "Aa":
                chars.append(fixed[i] if same_letters else
                             rng.choice(list(string.ascii_uppercase if ch == "A"
                                             else string.ascii_lowercase)))
            else:
                chars.append(ch)
        out.append("".join(chars))
    return out


def special_values(kind, n, col):
    """Fictional values in healthcare / bioinformatics formats."""
    hint = col.get("format_hint") or ""
    distinct_upper = band_upper(col.get("distinct_value_band", "1-10"))
    unique = bool(col.get("all_non_null_values_unique"))
    pool_size = n if unique else max(1, min(distinct_upper, n))
    if col.get("field_type") == "Categorical text":
        pool_size = max(2, min(distinct_upper, 50))
    if kind == "nhs":
        pool = nhs_numbers(pool_size, spaced="spaced" in hint)
    elif kind == "icd10":
        letters = rng.choice(list("ABCDEFGHIJKLMNOPQRSTVWXYZ"), pool_size)
        pool = [f"{l}{rng.integers(0, 100):02d}" + (f".{rng.integers(0, 10)}" if rng.random() < 0.8 else "")
                for l in letters]
    elif kind == "ensembl":
        prefix = hint.split("type ")[-1].split(",")[0].strip() if "type " in hint else "ENSG"
        pool = [f"{prefix}{v:011d}" + (f".{rng.integers(1, 20)}" if "version" in hint else "")
                for v in rng.permutation(10 ** 7)[:pool_size] * 1000 + rng.integers(0, 999, pool_size)]
    elif kind == "refseq":
        pool = [f"NM_{v:06d}" for v in rng.permutation(10 ** 6)[:pool_size]]
    elif kind == "rsid":
        pool = [f"rs{v}" for v in rng.permutation(10 ** 8)[:pool_size] + 1000]
    elif kind == "genomic_position":
        chroms = [str(c) for c in range(1, 23)] + ["X", "Y"]
        pool = [f"chr{rng.choice(chroms)}:{rng.integers(10_000, 200_000_000)}"
                for _ in range(pool_size)]
    elif kind in ("dna", "protein"):
        letters = list("ACGT") if kind == "dna" else list("ACDEFGHIKLMNPQRSTVWY")
        length = 30 if "short" in str(col.get("typical_text_length", "")) else 60
        pool = ["".join(rng.choice(letters, length)) for _ in range(pool_size)]
        if "lower case" in hint:
            pool = [p.lower() for p in pool]
    elif kind == "uniprot":
        pool = [f"P{rng.integers(0, 10)}{''.join(rng.choice(list(string.ascii_uppercase), 3))}"
                f"{rng.integers(0, 10)}" for _ in range(pool_size)]
    elif kind == "tcga":
        pool = [f"TCGA-{''.join(rng.choice(list('ABCDEFGH'), 2))}-{v:04d}"
                for v in rng.permutation(10 ** 4)[:pool_size]]
    elif kind == "time":
        pool = [f"{rng.integers(0, 24):02d}:{rng.integers(0, 60):02d}" for _ in range(pool_size)]
    elif kind == "mask":
        mask = hint.split("pattern ")[1].split(" (")[0]
        pool = from_mask(mask, pool_size, unique or pool_size >= n,
                         "same letters" in hint)
    else:
        return None
    if unique and len(pool) >= n:
        return pd.Series(pool[:n])
    return pd.Series(rng.choice(pool, n))


def build_column(col, n, raw=False):
    """raw=True returns numbers for 'Numeric stored as text' and
    datetimes for 'Date stored as text', so rules can be applied
    before formatting (see finalise_column)."""
    ftype = col.get("field_type", "General text")
    name_hint = col.get("name_based_hint") or ""
    format_hint = col.get("format_hint") or ""
    distinct_upper = band_upper(col.get("distinct_value_band", "1-10"))

    if ftype in ("Completely empty column", "Empty text"):
        return pd.Series([np.nan] * n, dtype="object")
    if ftype == "Placeholder-only text":
        return pd.Series(["N/A"] * n)
    if ftype == "Boolean":
        return pd.Series(rng.choice([True, False], n))
    if ftype == "Boolean stored as text":
        return pd.Series(rng.choice(["Y", "N"], n))
    if ftype == "Date or datetime":
        return dates(n, col)
    if ftype == "Date stored as text":
        d = dates(n, col)
        return d if raw else d.dt.strftime(date_strftime(format_hint))
    if ftype == "Duration":
        return pd.Series(pd.to_timedelta(rng.integers(1, 600, n), unit="m"))
    if ftype == "Integer":
        return pd.Series(numbers(n, col)).astype("Int64")
    if ftype == "Decimal numeric":
        return pd.Series(numbers(n, col))
    if ftype == "Numeric stored as text":
        if raw:
            return pd.Series(numbers(n, col))
        text = numbers_as_text(numbers(n, col), format_hint)
        if "leading zeros" in format_hint:
            text = [f"{int(abs(float(v.strip('£%()-').replace(',', '')))):08d}"
                    for v in text]
        return pd.Series(text)

    # Healthcare / bioinformatics / structured-code formats.
    kind = special_kind(format_hint)
    if kind:
        values = special_values(kind, n, col)
        if values is not None:
            return values

    # Sensitive or credential fields: obvious fakes only.
    if "credential" in name_hint.lower() or "sensitive" in name_hint.lower():
        if distinct_upper <= 50:
            return pd.Series(categories(n, distinct_upper, None)).str.replace(
                "Category", "FAKE")
        return pd.Series(codes(n, "FAKE"))

    # Personal-data style values (from value patterns or name hints).
    combined = f"{format_hint} {name_hint}".lower()
    if "email" in combined:
        return pd.Series(emails(n))
    if "telephone" in combined:
        return pd.Series(phones(n))
    if "postcode" in combined:
        return pd.Series(postcodes(n)) if distinct_upper > 50 else \
            pd.Series(rng.choice(postcodes(distinct_upper), n))
    if "url" in combined:
        return pd.Series([f"https://www.example.com/page/{i}" for i in range(n)])

    if "identifier" in name_hint.lower():
        # ID-style codes, repeated to match the uniqueness (e.g. customer IDs).
        n_distinct = max(1, min(distinct_upper, n))
        if col.get("all_non_null_values_unique") or n_distinct >= n:
            return pd.Series(codes(n, "ID"))
        pool = codes(int(rng.integers(band_lower(col.get("distinct_value_band", "1")),
                                      n_distinct + 1)), "ID")
        return pd.Series(rng.choice(pool, n))
    if ftype == "Categorical text":
        lower = band_lower(col.get("distinct_value_band", "2-10"))
        k = int(rng.integers(max(lower, 2), min(distinct_upper, 50) + 1)) \
            if distinct_upper > 2 else distinct_upper
        return pd.Series(categories(n, k, name_hint))
    if "name-like" in name_hint.lower():
        return pd.Series(person_names(n))
    if ftype.startswith("High-uniqueness"):
        return pd.Series(codes(n))
    if ftype.startswith("Free text"):
        return pd.Series(sentences(n))
    if "location" in name_hint.lower():
        return pd.Series(rng.choice(TOWNS, n))
    return pd.Series(short_text(n, col.get("typical_text_length")))

# ============================================================
# 5. INJECT DATA-QUALITY PROBLEMS
# ============================================================

def add_quality_issues(series, col):
    s = series.copy()
    n = len(s)
    notes = " ".join(col.get("data_quality_notes", [])).lower()
    is_text = s.dtype == object or pd.api.types.is_string_dtype(s)

    if is_text and "spaces" in notes:
        idx = rng.random(n) < SPACE_ISSUE_RATE
        s[idx] = s[idx].astype(str) + "  "
    if is_text and "capitalisation" in notes:
        idx = rng.random(n) < CASE_ISSUE_RATE
        s[idx] = s[idx].astype(str).str.upper()
        idx = rng.random(n) < CASE_ISSUE_RATE
        s[idx] = s[idx].astype(str).str.lower()
    if "mixed types" in notes:
        s = s.astype(object)
        idx = rng.random(n) < MIXED_TYPE_RATE
        pool = rng.integers(1, 999, 3 if col.get("field_type") ==
                            "Categorical text" else 1000)
        s[idx] = [str(x) for x in rng.choice(pool, idx.sum())]

    # Missing values.
    missing_rate = band_rate(col.get("missing_percentage_band", "0%"))
    if 0 < missing_rate < 1:
        if not (pd.api.types.is_float_dtype(s) or str(s.dtype) == "Int64"):
            s = s.astype(object)
        s[rng.random(n) < missing_rate] = np.nan
    elif missing_rate == 1:
        s = pd.Series([np.nan] * n, dtype="object")

    if "placeholders" in notes:
        s = s.astype(object)
        idx = rng.random(n) < PLACEHOLDER_RATE
        s[idx] = rng.choice(["N/A", "unknown", "-", ""], idx.sum())
    return s

def add_off_format_values(series, col):
    """Copy the real data's share of values that break the usual format."""
    rate = band_rate(col.get("off_format_value_percentage_band", "0%"))
    ftype = col.get("field_type")
    if rate == 0 or ftype not in ("Date stored as text", "Numeric stored as text"):
        return series
    s = series.astype(object).copy()
    idx = s.notna() & (rng.random(len(s)) < rate)
    if ftype == "Date stored as text":
        options = ["2024-03-15", "15 Mar 2024", "TBC", "15/03/24", "2024/03/15"]
    else:
        options = ["approx 250", "#VALUE!", "1.234,50", "250 GBP", "n/k"]
    s[idx] = rng.choice(options, idx.sum())
    return s


def add_edge_cases(series, col):
    """Generic robustness cases, at EDGE_CASE_RATE."""
    if EDGE_CASE_RATE <= 0:
        return series
    ftype = col.get("field_type", "")
    kind = special_kind(col.get("format_hint"))
    if kind == "nhs":
        # Realistic problem: 999-range numbers with a WRONG check digit.
        numeric = pd.api.types.is_numeric_dtype(series)
        s = series.copy() if numeric else series.astype(object).copy()
        idx = s.notna() & (rng.random(len(s)) < EDGE_CASE_RATE)
        for i in s.index[idx]:
            digits = str(int(s[i])) if numeric else str(s[i]).replace(" ", "")
            check = nhs_check_digit(digits[:9])
            wrong = str(((check if check is not None else 0) + 1) % 10)
            bad = digits[:9] + wrong
            s[i] = (float(bad) if numeric else
                    f"{bad[:3]} {bad[3:6]} {bad[6:]}" if " " in str(s[i]) else bad)
        return s
    if kind:
        return series             # other special formats: keep the format intact
    s = series.copy()
    idx = s.notna() & (rng.random(len(s)) < EDGE_CASE_RATE)
    k = int(idx.sum())
    if k == 0:
        return s
    if ftype in ("Integer", "Decimal numeric"):
        bigger = s[idx].astype(float) * rng.uniform(10, 30, k)   # extreme but plausible
        s[idx] = bigger.round().astype(s.dtype) if str(s.dtype) == "Int64" else bigger
    elif ftype == "Date stored as text":
        fmt = date_strftime(col.get("format_hint"))
        bad = "31/02/2024" if fmt.startswith("%d/%m") else "02/31/2024" \
            if fmt.startswith("%m/%d") else "2024-02-31"
        s = s.astype(object)
        s[idx] = rng.choice([bad, "#VALUE!", "00/00/0000"], k)
    elif ftype == "Numeric stored as text":
        s = s.astype(object)
        s[idx] = rng.choice(["#VALUE!", "#DIV/0!", " "], k)
    elif ftype == "Boolean stored as text":
        s = s.astype(object)
        s[idx] = rng.choice(["Maybe", "?"], k)
    elif ftype == "Categorical text":
        s = s.astype(object)
        s[idx] = rng.choice(["Other (rare)", "Caf\u00e9 Zone", "O\u2019Neill Group"], k)
    elif "email" in f"{col.get('format_hint', '')} {col.get('name_based_hint', '')}".lower():
        s = s.astype(object)
        s[idx] = rng.choice(["no-at-sign.example.com", "user@", "user @example.com"], k)
    elif s.dtype == object or pd.api.types.is_string_dtype(s):
        s = s.astype(object)
        s[idx] = rng.choice(["Caf\u00e9 \u00c9lise", "O\u2019Brien", "x" * 300], k)
    return s


# ============================================================
# 6. LINKS AND RULES
# ============================================================

def finalise_column(col, s):
    """Format raw numbers/dates as the real data stores them."""
    ftype = col.get("field_type", "")
    hint = col.get("format_hint") or ""
    if ftype == "Date stored as text" and pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.strftime(date_strftime(hint))
    if ftype == "Numeric stored as text" and pd.api.types.is_numeric_dtype(s):
        return pd.Series(numbers_as_text(s.to_numpy(dtype=float), hint,
                                         int(col.get("decimal_places", 2))))
    if ftype == "Integer" and pd.api.types.is_numeric_dtype(s):
        return pd.Series(np.round(s.astype(float))).astype("Int64")
    return s


def link_values(n, parent_keys, rel):
    """Child key values drawn from the parent's keys."""
    keys = pd.Series(parent_keys).dropna().unique()
    if len(keys) == 0:
        return None
    coverage = band_rate(rel.get("parents_with_children_percentage_band", "100%"))
    coverage = 1.0 if coverage >= 0.875 else max(coverage, 0.05)
    used = rng.choice(keys, max(1, int(len(keys) * coverage)), replace=False)
    if rel.get("one_to_one") and n <= len(used):
        values = rng.choice(used, n, replace=False)
    else:
        weights = rng.gamma(1.5, 1, len(used))       # some parents busier
        values = rng.choice(used, n, p=weights / weights.sum())
    values = pd.Series(values, dtype=object)
    orphan_rate = band_rate(rel.get("orphan_percentage_band", "0%"))
    if orphan_rate:
        idx = rng.random(n) < orphan_rate
        if pd.api.types.is_numeric_dtype(pd.Series(keys)):
            start = int(pd.Series(keys).max()) + 1000
            values[idx] = np.arange(start, start + idx.sum())
        else:
            values[idx] = [f"ORPHAN-{i:06d}" for i in range(idx.sum())]
    if pd.api.types.is_numeric_dtype(pd.Series(keys)):
        values = pd.to_numeric(values)
    return values


STRENGTH = {"moderate": 0.4, "strong": 0.6, "very strong": 0.85}


def apply_correlations(raw, correlations, columns, n):
    """Reorder numeric columns so they move together like the real data
    (rank correlation). Groups of linked columns share one hidden factor,
    which also keeps many correlated columns (e.g. samples) consistent."""
    if not correlations:
        return raw
    # Build groups of connected columns and the sign of each column.
    adjacency = defaultdict(list)
    for c in correlations:
        a, b = c["columns"]
        if a in raw and b in raw:
            words = c["strength"].rsplit(" ", 1)
            r = STRENGTH.get(words[0], 0.4)
            sign = 1 if words[1] == "positive" else -1
            adjacency[a].append((b, r, sign))
            adjacency[b].append((a, r, sign))
    seen = set()
    for start in list(adjacency):
        if start in seen:
            continue
        group, signs, loads = [start], {start: 1}, {start: []}
        seen.add(start)
        i = 0
        while i < len(group):
            col = group[i]
            for other, r, sign in adjacency[col]:
                loads.setdefault(other, []).append(r)
                loads[col].append(r)
                if other not in seen:
                    seen.add(other)
                    signs[other] = signs[col] * sign
                    group.append(other)
            i += 1
        factor = rng.normal(size=n)
        for col in group:
            values = pd.to_numeric(pd.Series(raw[col]), errors="coerce").to_numpy(dtype=float)
            if np.isnan(values).all():
                continue
            loading = np.sqrt(np.mean(loads[col]))      # pairwise corr ~ loading^2
            score = signs[col] * loading * factor + np.sqrt(1 - loading ** 2) * rng.normal(size=n)
            ordered = np.sort(values)                      # keep the same values
            new = np.empty(n)
            new[np.argsort(score, kind="stable")] = ordered
            raw[col] = pd.Series(new)
    return raw


def add_missing_codes(series, col):
    """Copy numeric missing-value codes such as -999."""
    codes = col.get("missing_value_codes")
    if not codes:
        return series
    rate = band_rate(col.get("missing_value_code_percentage_band", "1-5%"))
    s = series.copy()
    idx = s.notna() & (rng.random(len(s)) < rate)
    if str(s.dtype) == "Int64":
        s[idx] = pd.array(rng.choice(codes, idx.sum()), dtype="Int64")
    else:
        s = s.astype(object) if not pd.api.types.is_numeric_dtype(s) else s
        s[idx] = rng.choice(codes, idx.sum())
    return s


GAP_DAYS = {"same day": (0, 1), "1-7 days": (1, 8), "1-4 weeks": (7, 32),
            "1-6 months": (31, 184), "over 6 months": (183, 730)}


def apply_rules(raw, rules, n):
    for rule in rules:
        kind = rule["type"]
        if kind == "one_value_per_group" and rule["from"] in raw and rule["to"] in raw:
            source, target = raw[rule["from"]], raw[rule["to"]]
            pool = pd.Series(target).dropna().unique()
            if len(pool) == 0:
                continue
            lookup = {v: rng.choice(pool) for v in pd.Series(source).dropna().unique()}
            mapped = pd.Series(source).map(lookup)
            breaking = band_rate(rule.get("groups_breaking_rule_band", "0%"))
            idx = rng.random(n) < breaking
            mapped[idx] = rng.choice(pool, idx.sum())
            raw[rule["to"]] = mapped
        elif kind in ("multiplication", "addition") and all(c in raw for c in rule["inputs"] + [rule["result"]]):
            x = pd.to_numeric(raw[rule["inputs"][0]], errors="coerce").astype(float)
            y = pd.to_numeric(raw[rule["inputs"][1]], errors="coerce").astype(float)
            result = np.round(x * y if kind == "multiplication" else x + y, 2)
            breaking = band_rate(rule.get("rows_breaking_rule_band", "0%"))
            idx = rng.random(n) < breaking
            result[idx] = np.round(result[idx] * rng.uniform(0.5, 1.5, idx.sum()), 2)
            raw[rule["result"]] = pd.Series(result)
        elif kind == "date_order" and rule["earlier"] in raw and rule["later"] in raw:
            earlier = pd.to_datetime(raw[rule["earlier"]], errors="coerce")
            low, high = GAP_DAYS.get(rule.get("typical_gap"), (1, 30))
            gap = pd.to_timedelta(rng.integers(low, high, n), unit="D")
            later = earlier + gap
            breaking = band_rate(rule.get("rows_breaking_rule_band", "0%"))
            idx = rng.random(n) < breaking
            later[idx] = earlier[idx] - pd.to_timedelta(rng.integers(1, 30, idx.sum()), unit="D")
            raw[rule["later"]] = later
    return raw

# ============================================================
# 7. BUILD ONE TABLE
# ============================================================

def table_rows(table):
    alias = table["table"]
    if alias in ROWS_PER_TABLE:
        return int(ROWS_PER_TABLE[alias])
    rows = table["number_of_rows"]
    if isinstance(rows, int):
        return max(rows, 1)
    lower, upper = band_lower(rows), band_upper(rows)
    return max(1, int(min(max(lower, (lower + upper) // 2), MAX_AUTO_ROWS)))


def build_table(table, links_in, finished):
    n_rows = table_rows(table)
    dup_rate = band_rate(table.get("duplicate_row_percentage_band", "0%"))
    empty_rate = band_rate(table.get("fully_empty_row_percentage_band", "0%"))
    n_dups = int(round(n_rows * dup_rate))
    n_empty = int(round(n_rows * empty_rate))
    n = max(n_rows - n_dups - n_empty, 1)

    columns = {c["column"]: c for c in table["columns"]}
    raw = {alias: build_column(col, n, raw=True).reset_index(drop=True)
           for alias, col in columns.items()}

    # Keys that other tables point to must be unique.
    for alias in columns:
        if alias in PARENT_KEYS and pd.Series(raw[alias]).duplicated().any():
            s = pd.Series(raw[alias])
            if pd.api.types.is_numeric_dtype(s):
                raw[alias] = pd.Series(rng.permutation(np.arange(1, n + 1)).astype(float))
            else:
                raw[alias] = pd.Series(codes(n, "KEY"))

    key_columns = set()
    if ENFORCE_LINKS:
        for rel in links_in:
            parent = finished.get(rel["parent_table"])
            if parent is None or rel["parent_column"] not in parent:
                continue
            values = link_values(n, parent[rel["parent_column"]], rel)
            if values is not None:
                raw[rel["child_column"]] = values.reset_index(drop=True)
                key_columns.add(rel["child_column"])

    if ENFORCE_RULES:
        rule_results = {r["result"] for r in table.get("rules", []) if "result" in r}
        corr = [c for c in table.get("correlations", [])
                if not set(c["columns"]) & (rule_results | key_columns | PARENT_KEYS)]
        raw = apply_correlations(raw, corr, columns, n)
        raw = apply_rules(raw, table.get("rules", []), n)

    # Columns in a "one_value_per_group" rule keep their one-to-one mapping:
    # no random odd values that would break whole groups.
    protected = set(key_columns) | PARENT_KEYS
    for rule in table.get("rules", []):
        if rule["type"] == "one_value_per_group":
            protected |= {rule["from"], rule["to"]}

    data = {}
    for alias, col in columns.items():
        s = finalise_column(col, raw[alias]).reset_index(drop=True)
        s = add_missing_codes(s, col)
        if alias not in protected:
            s = add_off_format_values(s, col)
            s = add_edge_cases(s, col)
        data[alias] = add_quality_issues(s, col)
    df = pd.DataFrame(data)

    if n_dups:
        df = pd.concat([df, df.sample(n_dups, replace=True, random_state=RANDOM_SEED)])
    if n_empty:
        df = pd.concat([df, pd.DataFrame(np.nan, index=range(n_empty), columns=df.columns)])
    return df.sample(frac=1, random_state=RANDOM_SEED).reset_index(drop=True)

# ============================================================
# 8. BUILD ALL TABLES (parents before children)
# ============================================================

meta = json.loads(Path(METADATA_PATH).read_text(encoding="utf-8"))
if "tables" not in meta:                          # older single-table metadata
    meta = {"tables": [dict(meta, table="table_01")], "relationships": []}
relationships = meta.get("relationships", [])
PARENT_KEYS = {r["parent_column"] for r in relationships}

order, remaining = [], [t["table"] for t in meta["tables"]]
parents_of = defaultdict(set)
for r in relationships:
    if r["parent_table"] != r["child_table"]:
        parents_of[r["child_table"]].add(r["parent_table"])
while remaining:
    ready = [t for t in remaining if parents_of[t] <= set(order)] or [remaining[0]]
    order.append(ready[0])
    remaining.remove(ready[0])

tables_by_alias = {t["table"]: t for t in meta["tables"]}
finished = {}
for alias in order:
    links_in = [r for r in relationships if r["child_table"] == alias]
    finished[alias] = build_table(tables_by_alias[alias], links_in, finished)

# ============================================================
# 9. SAVE AND VALIDATE
# ============================================================

out_dir = Path(OUTPUT_DIR)
out_dir.mkdir(parents=True, exist_ok=True)
# Remove files from earlier runs so old tables are never picked up.
for old_file in list(out_dir.glob("synthetic_dataset.*")) + list(out_dir.glob("table_*.csv")):
    old_file.unlink()
aliases = [t["table"] for t in meta["tables"]]
if len(aliases) == 1:
    saved = [out_dir / "synthetic_dataset.csv"]
    finished[aliases[0]].to_csv(saved[0], index=False, encoding="utf-8")
else:
    saved = []
    for alias in aliases:
        path = out_dir / f"{alias}.csv"
        finished[alias].to_csv(path, index=False, encoding="utf-8")
        saved.append(path)
    if max(len(df) for df in finished.values()) < 1_000_000:
        book = out_dir / "synthetic_dataset.xlsx"
        with pd.ExcelWriter(book, engine="openpyxl") as writer:
            for alias in aliases:
                finished[alias].to_excel(writer, sheet_name=alias, index=False)
        saved.insert(0, book)

print("=" * 60)
print("SYNTHETIC DATASET CREATED (all values fictional)")
print("=" * 60)
for path in saved:
    print(f"File   : {path.resolve()}")
print(f"Faker  : {'used' if fake else 'not installed - built-in lists used'}")
print(f"Edge cases added at {EDGE_CASE_RATE:.1%} per column "
      "(set EDGE_CASE_RATE = 0 to switch off)")
print("-" * 60)
for t in meta["tables"]:
    df = finished[t["table"]]
    print(f"{t['table']}: {len(df):,} rows x {df.shape[1]} columns | duplicates "
          f"target {t.get('duplicate_row_percentage_band')}, actual "
          f"{df.duplicated().mean() * 100:.1f}%")

if relationships:
    print("-" * 60)
    print("Links (child keys found in parent):")
    for r in relationships:
        child = finished[r["child_table"]][r["child_column"]].dropna().astype(str)
        parent = set(finished[r["parent_table"]][r["parent_column"]].dropna().astype(str))
        found = child.isin(parent).mean() * 100 if len(child) else 0
        print(f"  {r['child_table']}.{r['child_column']} -> {r['parent_table']}."
              f"{r['parent_column']}: {found:.1f}% matched "
              f"(target orphans {r['orphan_percentage_band']})")

corrs = [(t["table"], c) for t in meta["tables"] for c in t.get("correlations", [])]
if corrs:
    print("-" * 60)
    print(f"Correlations (first 5 of {len(corrs)}; target band vs synthetic rank correlation):")
    for alias, c in corrs[:5]:
        df = finished[alias]
        a, b = (pd.to_numeric(df[x], errors="coerce") if pd.api.types.is_numeric_dtype(df[x])
                else parse_number_text(df[x]) for x in c["columns"])
        print(f"  {alias}: {c['columns'][0]} ~ {c['columns'][1]}: target {c['strength']}, "
              f"got {a.rank().corr(b.rank()):.2f}")   # Spearman via ranks, no SciPy needed

rules = [(t["table"], r) for t in meta["tables"] for r in t.get("rules", [])]
if rules:
    print("-" * 60)
    print("Rules (rows following the rule):")
    for alias, r in rules:
        df = finished[alias]
        if r["type"] in ("multiplication", "addition"):
            info = {c["column"]: c for c in tables_by_alias[alias]["columns"]}
            nums = [parse_number_text(df[c], "European" in (info[c].get("format_hint") or ""))
                    if not pd.api.types.is_numeric_dtype(df[c])
                    else pd.to_numeric(df[c], errors="coerce")
                    for c in r["inputs"] + [r["result"]]]
            calc = nums[0] * nums[1] if r["type"] == "multiplication" else nums[0] + nums[1]
            ok = ((calc - nums[2]).abs() <= 0.01 * nums[2].abs() + 0.011)
            share = ok[nums[0].notna() & nums[1].notna() & nums[2].notna()].mean()
        elif r["type"] == "date_order":

            info = {c["column"]: c for c in tables_by_alias[alias]["columns"]}
            e = to_dates(df[r["earlier"]], info[r["earlier"]]["field_type"],
                         info[r["earlier"]].get("format_hint"))
            l = to_dates(df[r["later"]], info[r["later"]]["field_type"],
                         info[r["later"]].get("format_hint"))
            both = e.notna() & l.notna()
            share = (l[both] >= e[both]).mean()
        else:
            pair = df[[r["from"], r["to"]]].dropna().astype(str)
            pair[r["to"]] = pair[r["to"]].str.strip().str.lower()
            share = (pair.groupby(r["from"])[r["to"]].nunique() <= 1).mean()
        print(f"  {alias}: {r['rule']}: {share * 100:.1f}%")
print("=" * 60)
