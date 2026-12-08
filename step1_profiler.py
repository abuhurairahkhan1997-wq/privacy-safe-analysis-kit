# ============================================================
# STEP 1 - PRIVACY-SAFE DATASET PROFILER  (Privacy-Safe Analysis Kit v1.0.0)
# ------------------------------------------------------------
# Reads your data LOCALLY and records its STRUCTURE only:
#   - every table (CSV, every sheet of an Excel workbook, or every
#     data file in a folder)
#   - every column's type, format, missing-value and quality signals
#   - links between tables (e.g. Orders.customer_id -> Customers.id)
#   - logical rules inside a table (e.g. total = quantity x price,
#     ship date on/after order date, product -> one category)
# No real values, records, names or statistics are exported.
#
# Output (profiler_output/):
#   metadata.json                -> used by step 2 (stays local)
#   synthetic_dataset_prompt.txt -> share ONLY with approval
#   PRIVATE_column_mapping.json  -> NEVER share
#   PRIVATE_data_dictionary.csv  -> your own reference, NEVER share
# ============================================================

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from kit_common import (
    PLACEHOLDERS, load_tables, percentage_band, count_band, normalise_name,
    to_numbers, to_dates, parse_number_text, SPECIAL_FORMATS, nhs_valid,
    text_mask, __version__,
)

# ============================================================
# 1. CONFIGURATION  (change these lines only)
# ============================================================

# A file (CSV, Excel, Parquet, JSON) or a FOLDER of data files.
DATA_PATH = "example_data/demo_dataset.csv"   # change to your real data

# Excel only: None = every sheet, or a list e.g. ["Orders", "Customers"].
SHEETS = None

# Keep False unless policy allows real column/sheet names.
SHARE_COLUMN_NAMES = False

# Exact row counts can be commercially sensitive. False = ranges.
SHARE_EXACT_ROW_COUNT = False

# Low-risk shape hints (negatives, skew, outlier range, date span,
# text length, size order of numeric columns). No real numbers.
SHARE_SHAPE_HINTS = True

# Typical value and typical range of each number column, rounded to ONE
# significant figure (e.g. "around 60", "10 to 100"). Makes fake ages, blood
# pressures, prices and p-values realistic so pipeline checks behave the same.
# No exact figure is shared. Set False for the strictest mode.
SHARE_NUMERIC_MAGNITUDE = True

# Detect links between tables and logical rules within tables, so the
# synthetic data behaves like the real data (joins work, totals add up).
DETECT_RELATIONSHIPS = True
DETECT_RULES = True

# Add links the detector misses, using REAL names (stays local):
# [("Orders", "cust_ref", "Customers", "customer_id"), ...]
#   = (child table, child column, parent table, parent column)
MANUAL_RELATIONSHIPS = []

OUTPUT_DIR = "profiler_output"

# ============================================================
# 2. DETECTION HELPERS (return labels only, never values)
# ============================================================

def span_band(days):
    if days < 31:
        return "under 1 month"
    if days < 366:
        return "1-12 months"
    if days < 366 * 5:
        return "1-5 years"
    return "more than 5 years"

# ============================================================
# 4. DETECTION HELPERS (return labels only, never values)
# ============================================================

NAME_RULES = [
    ("Potential credential field - should not be in an analysis dataset",
     r"password|passwd|pwd|secret|token|api_?key"),
    ("Potentially sensitive personal field (e.g. health, identity, demographic)",
     r"(^|_)(dob|birth|birthday|nhs|ssn|ni_?number|national_insurance|passport|"
     r"ethnicity|ethnic|religion|diagnosis|disability|gender|sex)(_|$)"),
    ("Email-like field", r"e_?mail"),
    ("Telephone-like field", r"phone|mobile|(^|_)tel(_|$)|telephone|fax"),
    ("Address or location field",
     r"address|street|post_?code|zip|postal|(^|_)city(_|$)|(^|_)town(_|$)|county"),
    ("Gene or feature identifier",
     r"(^|_)(gene|genes|transcript|probe|feature|symbol|ensembl|entrez|locus)(_|$)"),
    ("Identifier or key",
     r"(^|_)(id|uuid|guid|key|ref|reference|code|no|number|num|mrn|barcode|accession)(_|$)"),
    ("Name-like text (person, product or organisation)", r"(^|_)name(_|$)"),
    ("Monetary-like field",
     r"amount|price|cost|revenue|sales|salary|income|balance|payment|fee|"
     r"total|value|spend|profit|margin"),
    ("Date or time field", r"date|time|(^|_)dt(_|$)|timestamp|(^|_)year(_|$)|month"),
]

VALUE_PATTERNS = [
    ("Email-like values", r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$"),
    ("UK postcode-like values",
     r"^[A-Za-z]{1,2}\d[A-Za-z\d]?\s*\d[A-Za-z]{2}$"),
    ("Telephone-like values", r"^\+?[\d\s\-()]{10,16}$"),
    ("URL-like values", r"^(https?://|www\.)"),
]

DATE_FORMATS = [
    ("%Y-%m-%d", r"^\d{4}-\d{2}-\d{2}$"),
    ("%Y-%m-%d %H:%M:%S", r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}"),
    ("%Y/%m/%d", r"^\d{4}/\d{1,2}/\d{1,2}$"),
    ("DD/MM/YYYY or MM/DD/YYYY", r"^\d{1,2}/\d{1,2}/\d{4}$"),
    ("DD/MM/YYYY HH:MM or MM/DD/YYYY HH:MM", r"^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}"),
    ("DD-MM-YYYY or MM-DD-YYYY", r"^\d{1,2}-\d{1,2}-\d{4}$"),
    ("DD.MM.YYYY", r"^\d{1,2}\.\d{1,2}\.\d{4}$"),
    ("D Mon YYYY (e.g. 5 Jan 2024)", r"^\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{2,4}$"),
    ("Mon D, YYYY (e.g. Jan 5, 2024)", r"^[A-Za-z]{3,9} \d{1,2},? \d{4}$"),
    ("YYYYMMDD", r"^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$"),
]

BOOLEAN_TEXT = {
    "y", "n", "yes", "no", "true", "false", "t", "f", "1", "0", "on", "off",
}

NUMERIC_TEXT = r"^(<=|>=|[<>~])?\s?\(?[£$€]?\s?-?[\d,]*\.?\d+([eE][-+]?\d+)?\)?%?$"
# Number followed by a unit, e.g. "5.6 mmol/L", "120 mg", "37.5C"
UNIT_NUMERIC_TEXT = r"^(<=|>=|[<>~])?\s?-?\d*\.?\d+([eE][-+]?\d+)?\s?[A-Za-z%/][A-Za-z0-9%/.^*]*$"
# European style: 1.234,50 / 99,00 / 12,50 €
EURO_NUMERIC_TEXT = r"^\(?[£$€]?\s?-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?\s?[£$€]?\)?%?$"


def share_of(text_values, pattern):
    if len(text_values) == 0:
        return 0.0
    return float(text_values.str.match(pattern).mean())


def resolve_day_month_order(text_values, separator):
    """Use only the rule 'a part above 12 must be the day'."""
    parts = text_values.str.extract(
        rf"^(\d{{1,2}}){re.escape(separator)}(\d{{1,2}}){re.escape(separator)}"
    ).dropna().astype(int)
    if parts.empty:
        return None
    if (parts[0] > 12).any():
        return "day first"
    if (parts[1] > 12).any():
        return "month first"
    return "ambiguous"


def off_format_band(series, field_type, format_hint):
    """Share of ALL values (not just the sample) that do not match the
    detected format. Lets step 2 copy rare odd values into the
    synthetic data, so the pipeline meets them before the real run."""
    values = series.dropna().astype(str).str.strip()
    values = values[(values != "") & ~values.str.lower().isin(PLACEHOLDERS)]
    if len(values) == 0 or not format_hint:
        return None
    if field_type == "Date stored as text":
        pattern = next((p for label, p in DATE_FORMATS
                        if format_hint == label
                        or format_hint.startswith(label + " (")), None)
    elif field_type == "Numeric stored as text":
        pattern = (EURO_NUMERIC_TEXT if "European" in format_hint else
                   UNIT_NUMERIC_TEXT if "unit suffix" in format_hint else NUMERIC_TEXT)
    else:
        return None
    if pattern is None:
        return None
    share = (~values.str.match(pattern)).mean() * 100
    return percentage_band(share) if share > 0 else None


def describe_text(series, notes):
    """Profile text columns. Returns (field_type, format_hint)."""
    raw = series.dropna().astype(str)
    stripped = raw.str.strip()
    sample = stripped.head(5000)
    non_empty = sample[sample != ""]

    if len(non_empty) == 0:
        return "Empty text", None

    # Data-quality signals useful for building cleaning steps.
    lowered = stripped.str.lower()
    if lowered.isin(PLACEHOLDERS).any():
        notes.append("Contains text placeholders for missing values "
                     "(e.g. 'N/A', 'unknown', '-' or blank strings)")
    if (raw != stripped).any():
        notes.append("Some values have leading or trailing spaces")
    distinct = stripped[~lowered.isin(PLACEHOLDERS)].unique()
    if len(distinct) <= 5000 and len(distinct) > len(
        pd.Series(distinct).str.lower().unique()
    ):
        notes.append("Same values appear with inconsistent capitalisation")

    clean_sample = non_empty[~non_empty.str.lower().isin(PLACEHOLDERS)]
    if len(clean_sample) == 0:
        return "Placeholder-only text", None

    # Booleans stored as text.
    if clean_sample.str.lower().isin(BOOLEAN_TEXT).mean() >= 0.98 \
            and clean_sample.str.lower().nunique() <= 4:
        return "Boolean stored as text", "Yes/No, Y/N, True/False or 1/0 style"

    # Dates stored as text.
    for label, pattern in DATE_FORMATS:
        if share_of(clean_sample, pattern) >= 0.9:
            if label.startswith("DD/MM"):
                order = resolve_day_month_order(clean_sample, "/")
                label = f"{label} ({order})" if order else label
            elif label.startswith("DD-MM"):
                order = resolve_day_month_order(clean_sample, "-")
                label = f"{label} ({order})" if order else label
            return "Date stored as text", label

    # Healthcare / bioinformatics / time formats (label only).
    upper_sample = clean_sample.str.upper()
    for kind, label, pattern in SPECIAL_FORMATS:
        test = upper_sample if kind in ("dna", "protein") else clean_sample
        if share_of(test, pattern) < 0.9:
            continue
        if kind == "nhs" and clean_sample.map(nhs_valid).mean() < 0.9:
            continue
        hint = label
        if kind == "nhs" and clean_sample.str.contains(r"\d \d").any():
            hint += " - spaced 3 3 4"
        if kind == "ensembl":
            prefix = clean_sample.str.extract(r"^(ENS[A-Z]*[GTPE])", expand=False).mode()
            hint += f" - type {prefix.iloc[0]}" if len(prefix) else ""
            if clean_sample.str.contains(r"\.\d+$").any():
                hint += ", with version suffix"
        if kind == "dna" and clean_sample.str.contains("[acgtun]").any():
            hint += " - lower case"
        distinct = stripped.nunique()
        ftype = "Categorical text" if distinct <= 50 or \
            distinct / max(len(stripped), 1) <= 0.05 else "Coded text"
        return ftype, hint

    # European numbers (comma decimals) - checked first.
    if share_of(clean_sample, EURO_NUMERIC_TEXT) >= 0.9 and \
            clean_sample.str.contains(r",\d{1,2}\s?[£$€]?\)?%?$").any() and \
            not clean_sample.str.contains(r"\.\d{1,2}$").any():
        hint = "Number stored as text with European format (1.234,50)"
        if clean_sample.str.contains(r"[£$€]").any():
            hint += ", currency symbol"
        if clean_sample.str.contains("%").any():
            hint += ", percent sign"
        return "Numeric stored as text", hint

    # Numbers stored as text (currency, commas, %, brackets).
    if share_of(clean_sample, NUMERIC_TEXT) >= 0.9:
        features = []
        if clean_sample.str.contains(r"[£$€]").any():
            features.append("currency symbol")
        if clean_sample.str.contains(r"\d,\d").any():
            features.append("thousands separator")
        if clean_sample.str.contains("%").any():
            features.append("percent sign")
        if clean_sample.str.contains(r"^\(").any():
            features.append("brackets for negatives")
        if clean_sample.str.match(r"^0\d").any():
            features.append("leading zeros (may be a code, not a number)")
        if clean_sample.str.match(r"^(<=|>=|[<>~])").any():
            features.append("< or > qualifiers (e.g. detection limits)")
        if clean_sample.str.contains(r"\d[eE][-+]?\d").any():
            features.append("scientific notation")
        hint = "Number stored as text"
        if features:
            hint += " with " + ", ".join(features)
        return "Numeric stored as text", hint

    # Numbers with a unit, e.g. "5.6 mmol/L" (the unit itself is not exported).
    if share_of(clean_sample, UNIT_NUMERIC_TEXT) >= 0.9:
        units = clean_sample.str.extract(r"([A-Za-z%/][A-Za-z0-9%/.^*]*)$", expand=False)
        if units.nunique() <= 3:
            hint = "Number stored as text with a unit suffix (e.g. 5.6 mmol/L)"
            if clean_sample.str.match(r"^(<=|>=|[<>~])").any():
                hint += ", < or > qualifiers (e.g. detection limits)"
            if units.nunique() > 1:
                hint += ", mixed units"
            return "Numeric stored as text", hint

    # Mixed numeric and text values.
    numeric_share = share_of(clean_sample, NUMERIC_TEXT)
    if 0.1 <= numeric_share < 0.9:
        notes.append(f"Mixed types: about {percentage_band(numeric_share * 100)} "
                     "of values look numeric, the rest are text")

    # Personal-data patterns detected from values (label only).
    for label, pattern in VALUE_PATTERNS:
        if share_of(clean_sample, pattern) >= 0.8:
            return "Text", label

    # Cardinality-based classification.
    unique_ratio = stripped.nunique() / max(len(stripped), 1)
    distinct_count = stripped.nunique()
    if distinct_count <= 50 or unique_ratio <= 0.05:
        # Short coded labels (e.g. 'M'/'F', 'A'/'C'/'G'/'T', 'A12'): keep the shape.
        masks = clean_sample.map(text_mask).value_counts(normalize=True)
        if len(masks) and masks.iloc[0] >= 0.9 and len(masks.index[0]) <= 12 and \
                re.search(r"[A9]", masks.index[0]) and "a" not in masks.index[0]:
            return "Categorical text", f"Structured code with pattern {masks.index[0]}"
        return "Categorical text", None
    if clean_sample.str.len().median() > 40:
        return "Free text (long, sentence-like)", None

    # Structured codes such as 'ORD-100000' or 'CUST-8270': the SHAPE is
    # recorded ('AAA-999999'), never the letters or digits themselves.
    masks = clean_sample.map(text_mask)
    top = masks.value_counts(normalize=True)
    shape_hint = None
    if len(top) and top.iloc[0] >= 0.9 and "9" in top.index[0] and len(top.index[0]) <= 40:
        same_letters = clean_sample.str.replace(r"[^A-Za-z]", "", regex=True).nunique() == 1
        shape_hint = f"Structured code with pattern {top.index[0]}" + \
            (" (same letters in every value)" if same_letters else "")
    if unique_ratio >= 0.98:
        return "High-uniqueness text (identifier or free text)", shape_hint
    return "General text", shape_hint


MISSING_CODE_CANDIDATES = [-9, -99, -999, -9999, -99999, 99, 999, 9999,
                           99999, 999999]


def describe_numeric(series, notes):
    values = pd.to_numeric(series, errors="coerce").dropna()
    values = values[np.isfinite(values)]
    shape = {}
    if len(values) == 0:
        return shape

    # Numeric missing-value codes such as -999 or 9999 (common in health
    # and survey data): frequent, and far outside the other values.
    codes = []
    for code in MISSING_CODE_CANDIDATES:
        share = (values == code).mean()
        if share < 0.005:
            continue
        others = values[values != code]
        if len(others) < 20:
            continue
        q1, q3 = others.quantile([0.25, 0.75])
        iqr = max(q3 - q1, 1e-9)
        if code > q3 + 3 * iqr or code < q1 - 3 * iqr or \
                (code < 0 and (others >= 0).all()):
            codes.append(code)
    if codes:
        shape["missing_value_codes"] = codes
        shape["missing_value_code_percentage_band"] = percentage_band(
            values.isin(codes).mean() * 100)
        notes.append("Uses numeric codes for missing values (see missing_value_codes)")
        values = values[~values.isin(codes)]
        if len(values) == 0:
            return shape

    # Typical number of decimal places (format only).
    text = values.head(2000).map(lambda v: repr(float(v)))
    text = text[~text.str.contains("e")]
    if len(text):
        decimals = text.str.split(".").str[1].str.rstrip("0").str.len()
        shape["decimal_places"] = int(decimals.mode().iloc[0])

    is_whole = bool((values % 1 == 0).all())
    shape["whole_numbers_only"] = is_whole
    if is_whole and pd.api.types.is_float_dtype(series) and series.isna().any():
        notes.append("Whole numbers stored as decimals because of missing "
                     "values (pandas behaviour)")
    if values.nunique() <= 2:
        notes.append("Only 1-2 distinct numeric values (possibly a flag "
                     "such as 0/1)")

    if SHARE_SHAPE_HINTS:
        shape["contains_negative_values"] = bool((values < 0).any())
        shape["contains_zero_values"] = bool((values == 0).any())
        shape["zero_percentage_band"] = percentage_band((values == 0).mean() * 100)
        if len(values) >= 20 and values.std() > 0:
            skew = float(values.skew())
            shape["distribution_shape"] = (
                "roughly symmetric" if abs(skew) < 0.5 else
                "right-skewed (long tail of high values)" if skew > 0 else
                "left-skewed (long tail of low values)"
            )
            q1, q3 = values.quantile([0.25, 0.75])
            iqr = q3 - q1
            if iqr > 0:
                outliers = ((values < q1 - 1.5 * iqr) |
                            (values > q3 + 1.5 * iqr)).mean() * 100
                shape["outlier_percentage_band"] = percentage_band(outliers)

    if SHARE_SHAPE_HINTS:
        shape["negative_percentage_band"] = percentage_band((values < 0).mean() * 100)
    if SHARE_NUMERIC_MAGNITUDE and len(values) >= 10:
        shape["typical_magnitude"] = one_sig(float(values.abs().median()))
        low, high = values.quantile([0.01, 0.99])
        shape["typical_range"] = [one_sig(float(low), "down"), one_sig(float(high), "up")]
        q1, q3 = values.quantile([0.25, 0.75])
        centre = abs(float(values.median())) or float(values.abs().mean()) or 1.0
        ratio = (q3 - q1) / centre
        shape["spread"] = ("narrow" if ratio < 0.2 else "moderate" if ratio < 0.6
                           else "wide" if ratio < 1.5 else "very wide")
    return shape


def one_sig(x, direction=None):
    """Round to ONE significant figure: 152 -> 200, 0.0137 -> 0.01."""
    if x == 0 or not np.isfinite(x):
        return 0.0
    base = 10 ** np.floor(np.log10(abs(x)))
    if direction == "down":
        return float(np.floor(x / base) * base)
    if direction == "up":
        return float(np.ceil(x / base) * base)
    return float(np.round(x / base) * base)


def describe_datetime(series):
    values = pd.to_datetime(series, errors="coerce").dropna()
    hint = {}
    if len(values) == 0:
        return hint
    has_time = bool(
        (values.dt.hour.ne(0) | values.dt.minute.ne(0) |
         values.dt.second.ne(0)).any()
    )
    hint["includes_time_of_day"] = has_time
    if SHARE_SHAPE_HINTS:
        hint["date_span_band"] = span_band(
            (values.max() - values.min()).days
        )
    return hint


def name_hint(column_name):
    name = normalise_name(column_name)
    for label, pattern in NAME_RULES:
        if re.search(pattern, name):
            return label
    return None


# ============================================================
# 3. PROFILE ONE COLUMN
# ============================================================

def profile_column(series, alias, real_name, row_count):
    notes = []
    non_null = series.dropna()
    non_null_count = len(non_null)
    try:
        unique_count = int(series.nunique(dropna=True))
    except TypeError:
        unique_count = int(series.astype(str).nunique(dropna=True))

    p = {
        "column": alias,
        "storage_dtype": str(series.dtype),
        "field_type": None,
        "name_based_hint": name_hint(real_name),
        "format_hint": None,
        "missing_percentage_band": percentage_band(
            series.isna().mean() * 100 if row_count else 0),
        "distinct_value_band": count_band(unique_count),
        "uniqueness_percentage_band": percentage_band(
            unique_count / non_null_count * 100 if non_null_count else 0),
        "all_non_null_values_unique": bool(
            non_null_count > 0 and unique_count == non_null_count),
    }
    median = None

    if non_null_count == 0:
        p["field_type"] = "Completely empty column"
    elif pd.api.types.is_bool_dtype(series):
        p["field_type"] = "Boolean"
    elif pd.api.types.is_datetime64_any_dtype(series):
        p["field_type"] = "Date or datetime"
        p.update(describe_datetime(series))
    elif pd.api.types.is_timedelta64_dtype(series):
        p["field_type"] = "Duration"
    elif pd.api.types.is_numeric_dtype(series):
        p["field_type"] = ("Integer" if pd.api.types.is_integer_dtype(series)
                           else "Decimal numeric")
        p.update(describe_numeric(series, notes))
        median = pd.to_numeric(series, errors="coerce").median()
        whole = non_null[(non_null % 1 == 0)] if len(non_null) else non_null
        if len(whole) and whole.between(1e9, 1e10 - 1).mean() > 0.9 and \
                whole.head(2000).astype("int64").astype(str).map(nhs_valid).mean() >= 0.9:
            p["format_hint"] = "NHS number (10 digits)"
            median = None
        if p["all_non_null_values_unique"] and p.get("whole_numbers_only"):
            notes.append("Every value unique and whole - likely a numeric ID")
    else:
        field_type, format_hint = describe_text(series, notes)
        p["field_type"] = field_type
        p["format_hint"] = format_hint
        p["off_format_value_percentage_band"] = off_format_band(
            series, field_type, format_hint)
        if field_type == "Date stored as text":
            parsed = pd.to_datetime(series, errors="coerce", format="mixed",
                                    dayfirst=True)
            p.update(describe_datetime(parsed))
        elif field_type == "Numeric stored as text":
            cleaned = parse_number_text(series, "European" in (format_hint or ""))
            p.update(describe_numeric(cleaned, notes))
            median = pd.to_numeric(cleaned, errors="coerce").median()
        elif SHARE_SHAPE_HINTS and field_type in (
                "General text", "Categorical text",
                "High-uniqueness text (identifier or free text)"):
            median_length = non_null.astype(str).str.len().median()
            p["typical_text_length"] = (
                "short (1-10 characters)" if median_length <= 10 else
                "medium (11-40 characters)" if median_length <= 40 else
                "long (over 40 characters)")

    p["data_quality_notes"] = notes
    p = {k: v for k, v in p.items() if v not in (None, [], "")}
    return p, median

# ============================================================
# 4. RELATIONSHIPS BETWEEN TABLES (keys only, no values exported)
# ============================================================

def key_values(series):
    s = series.dropna()
    if pd.api.types.is_float_dtype(s) and (s % 1 == 0).all():
        s = s.astype("int64")
    return s.astype(str).str.strip()


def names_suggest_link(child_name, parent_name, parent_table):
    c, p = normalise_name(child_name), normalise_name(parent_name)
    t = normalise_name(parent_table).rstrip("s")
    return (c == p or c.endswith("_" + p) or c == f"{t}_{p}"
            or c == f"{t}_id" or (p in ("id", "key", "code") and c.startswith(t)))


def detect_relationships(tables, colmeta):
    """tables: {table_alias: (real_table_name, df)};
    colmeta: {(table_alias, real_col): profile dict incl. alias}."""
    found = []
    parents = []
    for t_alias, (t_real, df) in tables.items():
        for col in df.columns:
            s = key_values(df[col])
            raw = df[col].dropna()
            fractional = pd.api.types.is_float_dtype(raw) and not (raw % 1 == 0).all()
            if len(s) >= 2 and s.is_unique and s.nunique() >= 2 and not fractional:
                parents.append((t_alias, t_real, col, set(s)))
    for c_alias, (c_real, df) in tables.items():
        for col in df.columns:
            child = key_values(df[col])
            if child.nunique() < 2:
                continue
            numeric_like = child.str.fullmatch(r"-?\d+(\.\d+)?").mean() > 0.9
            for p_alias, p_real, p_col, p_set in parents:
                if p_alias == c_alias:
                    continue
                match = child.isin(p_set).mean()
                if match < 0.8:
                    continue
                named = names_suggest_link(col, p_col, p_real)
                # Numbers like 1..N match many things: require a name link.
                if numeric_like and not named:
                    continue
                if not named and child.nunique() < 5:
                    continue
                found.append((c_alias, col, p_alias, p_col, match, named))
    # Keep the best parent per child column.
    best = {}
    for item in found:
        key = (item[0], item[1])
        score = (item[5], item[4])
        if key not in best or score > (best[key][5], best[key][4]):
            best[key] = item
    links = list(best.values())
    # One-to-one tables match both ways: keep one direction, with the
    # wider/larger table (the data) as the child and the other as parent.
    kept = []
    for item in links:
        reverse = next((o for o in links if (o[0], o[1], o[2], o[3]) ==
                        (item[2], item[3], item[0], item[1])), None)
        if reverse is not None:
            size = lambda t: (tables[t][1].shape[1], len(tables[t][1]))
            if size(item[0]) < size(item[2]) or \
                    (size(item[0]) == size(item[2]) and item[0] > item[2]):
                continue
        kept.append(item)
    return kept


def describe_relationship(tables, colmeta, c_alias, c_col, p_alias, p_col):
    child = key_values(tables[c_alias][1][c_col])
    parent = key_values(tables[p_alias][1][p_col])
    matched = child.isin(set(parent))
    per_parent = child[matched].value_counts()
    used = parent.isin(set(child)).mean() if len(parent) else 0
    typical = per_parent.median() if len(per_parent) else 0
    return {
        "child_table": c_alias,
        "child_column": colmeta[(c_alias, c_col)]["column"],
        "parent_table": p_alias,
        "parent_column": colmeta[(p_alias, p_col)]["column"],
        "orphan_percentage_band": percentage_band((1 - matched.mean()) * 100
                                                  if len(child) else 0),
        "parents_with_children_percentage_band": percentage_band(used * 100),
        "typical_child_rows_per_parent": count_band(int(round(typical))),
        "one_to_one": bool(len(per_parent) and per_parent.max() == 1),
    }

# ============================================================
# 5. LOGICAL RULES INSIDE A TABLE
# ============================================================

GAP_BANDS = [(0, "same day"), (7, "1-7 days"), (31, "1-4 weeks"),
             (183, "1-6 months"), (10 ** 9, "over 6 months")]


def gap_band(days):
    for upper, label in GAP_BANDS:
        if days <= upper:
            return label
    return "over 6 months"


def detect_rules(df, colprofiles):
    """Return rules using aliases only. Checked on the real data,
    exported as labels and broad percentage ranges."""
    rules = []
    by_col = {real: p for real, p in colprofiles.items()}
    sample = df if len(df) <= 200_000 else df.sample(200_000, random_state=1)

    numbers = {}
    dates = {}
    for real, p in by_col.items():
        if p.get("name_based_hint", "").startswith("Identifier") or \
                (p.get("all_non_null_values_unique") and p.get("whole_numbers_only", True)):
            continue
        n = to_numbers(sample[real], p.get("field_type"), p.get("format_hint"))
        if n is not None and n.notna().mean() > 0.5 and n.nunique() > 2:
            numbers[real] = n
        d = to_dates(sample[real], p.get("field_type"), p.get("format_hint"))
        if d is not None and d.notna().mean() > 0.5:
            dates[real] = d

    # a x b = c  and  a + b = c
    names = list(numbers)[:30]
    for c in names:
        for i, a in enumerate(names):
            for b in names[i:]:
                if c in (a, b):
                    continue
                both = numbers[a].notna() & numbers[b].notna() & numbers[c].notna()
                if both.sum() < 20:
                    continue
                x, y, z = numbers[a][both], numbers[b][both], numbers[c][both]
                tol = 0.01 * z.abs() + 0.011
                for kind, calc in (("multiplication", x * y), ("addition", x + y)):
                    if kind == "addition" and a == b:
                        continue
                    share = ((calc - z).abs() <= tol).mean()
                    if share >= 0.9:
                        rules.append({
                            "type": kind,
                            "inputs": [by_col[a]["column"], by_col[b]["column"]],
                            "result": by_col[c]["column"],
                            "rule": f"{by_col[c]['column']} = {by_col[a]['column']} "
                                    f"{'x' if kind == 'multiplication' else '+'} {by_col[b]['column']}",
                            "rows_breaking_rule_band": percentage_band((1 - share) * 100),
                        })

    # later date on/after earlier date
    dnames = list(dates)
    for a in dnames:
        for b in dnames:
            if a == b:
                continue
            both = dates[a].notna() & dates[b].notna()
            if both.sum() < 20:
                continue
            diff = (dates[b][both] - dates[a][both]).dt.days
            share = (diff >= 0).mean()
            if share >= 0.95 and (diff > 0).mean() > 0.2:
                rules.append({
                    "type": "date_order",
                    "earlier": by_col[a]["column"],
                    "later": by_col[b]["column"],
                    "rule": f"{by_col[b]['column']} is on or after {by_col[a]['column']}",
                    "typical_gap": gap_band(float(diff[diff >= 0].median())),
                    "rows_breaking_rule_band": percentage_band((1 - share) * 100),
                })

    # A determines B (e.g. product -> category, customer -> country)
    candidates_b = [r for r, p in by_col.items()
                    if p.get("field_type") in ("Categorical text", "Boolean stored as text")]
    candidates_a = [r for r, p in by_col.items()
                    if p.get("field_type") in ("Categorical text", "General text",
                                               "High-uniqueness text (identifier or free text)")
                    or p.get("name_based_hint", "").startswith(("Identifier", "Name-like"))]
    for a in candidates_a:
        a_vals = sample[a].astype(str).where(sample[a].notna())
        n_a = a_vals.nunique()
        if n_a < 3 or n_a > 50_000 or by_col[a].get("all_non_null_values_unique"):
            continue
        for b in candidates_b:
            if a == b:
                continue
            b_vals = sample[b].astype(str).str.strip().str.lower().where(sample[b].notna())
            n_b = b_vals.nunique()
            if n_b < 2 or n_b >= n_a:
                continue
            pair = pd.DataFrame({"a": a_vals, "b": b_vals}).dropna()
            if len(pair) < 20:
                continue
            groups = pair.groupby("a")["b"].nunique()
            consistent = (groups <= 1).mean()
            if consistent >= 0.95 and (pair.groupby("a").size() > 1).mean() > 0.5:
                rules.append({
                    "type": "one_value_per_group",
                    "from": by_col[a]["column"],
                    "to": by_col[b]["column"],
                    "rule": f"each {by_col[a]['column']} value has one "
                            f"{by_col[b]['column']} value",
                    "groups_breaking_rule_band": percentage_band((1 - consistent) * 100),
                })
    return rules

def correlation_band(rho):
    strength = abs(rho)
    label = ("very strong" if strength >= 0.7 else
             "strong" if strength >= 0.5 else "moderate")
    return f"{label} {'positive' if rho > 0 else 'negative'}"


def detect_correlations(df, colprofiles, rules, max_pairs=200):
    """Rank correlations between numeric columns, as broad bands
    (moderate / strong / very strong, positive / negative).
    Lets the synthetic data keep e.g. 'older patients have higher BP'."""
    sample = df if len(df) <= 20_000 else df.sample(20_000, random_state=1)
    numbers = {}
    for real, p in colprofiles.items():
        if p.get("name_based_hint", "").startswith(("Identifier", "Gene")) or \
                (p.get("all_non_null_values_unique") and p.get("whole_numbers_only")) or \
                (p.get("format_hint") or "").startswith("NHS"):
            continue
        n = to_numbers(sample[real], p.get("field_type"), p.get("format_hint"))
        if n is None:
            continue
        n = n.mask(n.isin(p.get("missing_value_codes", [])))
        if n.notna().mean() > 0.5 and n.nunique() > 5:
            numbers[p["column"]] = n
        if len(numbers) >= 300:
            break
    if len(numbers) < 2:
        return []
    implied = set()
    for r in rules:
        if r["type"] in ("multiplication", "addition"):
            cols = r["inputs"] + [r["result"]]
            implied |= {frozenset((a, b)) for a in cols for b in cols if a != b}
    # Spearman correlation computed as Pearson on ranks (no SciPy needed).
    corr = pd.DataFrame(numbers).rank().corr(min_periods=20)
    pairs = []
    names = list(corr.columns)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            rho = corr.loc[a, b]
            if pd.notna(rho) and abs(rho) >= 0.3 and frozenset((a, b)) not in implied:
                pairs.append((abs(rho), a, b, rho))
    pairs.sort(reverse=True)
    return [{"columns": [a, b], "strength": correlation_band(rho)}
            for _, a, b, rho in pairs[:max_pairs]]

# ============================================================
# 6. RUN THE PROFILE
# ============================================================

real_tables = load_tables(DATA_PATH, SHEETS)

tables = {}                    # table_alias -> (real name, df)
for i, (name, df) in enumerate(real_tables.items(), start=1):
    tables[f"table_{i:02d}"] = (name, df)

mapping = {"tables": {}, "columns": {}}
colmeta = {}                   # (table_alias, real col) -> profile (with alias)
profile = {
    "kit_version": __version__,
    "dataset_purpose": "Synthetic data generation for pipeline development",
    "source_file_type": Path(DATA_PATH).suffix.lower() or "folder",
    "number_of_tables": len(tables),
    "tables": [],
    "relationships": [],
}

position = 0
numeric_medians = {}
all_names = [str(c) for _, df in tables.values() for c in df.columns]
table_profiles = {}
for t_alias, (t_real, df) in tables.items():
    mapping["tables"][t_alias] = t_real
    row_count = len(df)
    try:
        dup = df.duplicated().mean() * 100 if row_count else 0
    except TypeError:
        dup = df.astype(str).duplicated().mean() * 100
    tp = {
        "table": t_alias,
        "number_of_rows": row_count if SHARE_EXACT_ROW_COUNT else count_band(row_count),
        "number_of_columns": df.shape[1],
        "duplicate_row_percentage_band": percentage_band(dup),
        "fully_empty_row_percentage_band": percentage_band(
            df.isna().all(axis=1).mean() * 100 if row_count else 0),
        "columns": [],
        "rules": [],
    }
    colprofiles = {}
    for column in df.columns:
        position += 1
        alias = f"column_{position:03d}"
        if SHARE_COLUMN_NAMES:     # real names, made unique across tables
            alias = str(column) if all_names.count(str(column)) == 1 else f"{t_real}__{column}"
        mapping["columns"][alias] = {"table": t_alias, "name": str(column)}
        p, median = profile_column(df[column], alias, str(column), row_count)
        tp["columns"].append(p)
        colmeta[(t_alias, column)] = p
        colprofiles[column] = p
        if median is not None and pd.notna(median):
            numeric_medians[alias] = (p, median)
    if DETECT_RULES:
        tp["rules"] = detect_rules(df, colprofiles)
        if SHARE_SHAPE_HINTS:
            tp["correlations"] = detect_correlations(df, colprofiles, tp["rules"])
    for key in ("rules", "correlations"):
        if not tp.get(key):
            tp.pop(key, None)
    profile["tables"].append(tp)

# Size order of numeric columns (1 = largest). Order only, no values.
if SHARE_SHAPE_HINTS:
    ranked = sorted(numeric_medians.values(), key=lambda pm: pm[1], reverse=True)
    for rank, (p, _) in enumerate(ranked, start=1):
        p["size_rank_among_numeric_columns"] = rank

if DETECT_RELATIONSHIPS and len(tables) > 1:
    links = [(c, cc, p, pc) for c, cc, p, pc, _, _ in
             detect_relationships(tables, colmeta)]
    real_to_alias = {real: alias for alias, (real, _) in tables.items()}
    for c_t, c_c, p_t, p_c in MANUAL_RELATIONSHIPS:
        if c_t in real_to_alias and p_t in real_to_alias:
            links = [l for l in links if (l[0], l[1]) != (real_to_alias[c_t], c_c)]
            links.append((real_to_alias[c_t], c_c, real_to_alias[p_t], p_c))
    for c_t, c_c, p_t, p_c in links:
        profile["relationships"].append(
            describe_relationship(tables, colmeta, c_t, c_c, p_t, p_c))

if not profile["relationships"]:
    del profile["relationships"]

# ============================================================
# 7. BUILD THE AI PROMPT (optional - for approved AI tools only)
# ============================================================

prompt = """Act as a senior data engineer and data analyst.

TASK
Write one complete, executable Python script that generates an
entirely fictional synthetic dataset matching the structural
metadata below. It may contain several linked tables. I will use it
to build and test a reusable data analytics pipeline, and later run
that pipeline on the real data inside my organisation's secure
environment after renaming its tables and columns to the same aliases.

SYNTHETIC DATA REQUIREMENTS
- Create every table listed, keeping the exact table aliases, column
  aliases and column order. Use a configurable row count per table
  within each range given.
- Reproduce each column's field_type, storage_dtype and format_hint
  exactly (e.g. DD/MM/YYYY text dates stay text; "£1,234.50" text
  amounts stay text). The pipeline must handle the real formats.
- Relationships: child key values must come from the parent table's
  key column, with the given orphan share and rows-per-parent range,
  so joins behave like the real data.
- Rules: enforce every listed rule (e.g. column_009 = column_007 x
  column_008; a date on/after another; each value of one column maps
  to one value of another), breaking it only for the given share.
- Approximate missing-value, uniqueness and duplicate bands, and
  reproduce every data_quality_note at a configurable rate.
- Where off_format_value_percentage_band is given, make that share of
  values deliberately inconsistent (another date format, "TBC",
  "#VALUE!") so the pipeline learns to handle them.
- Use realistic but fictional values (Faker; example.com emails;
  invented categories). Credential or sensitive fields get obvious fakes.
- Do NOT invent rules or links that are not listed.
- Configurable random seed; all settings at the top.
- Save each table as CSV (and all tables as one Excel workbook if there
  are several), and print a validation summary against the metadata.
- Use pandas, NumPy and Faker only.

IMPORTANT
- This metadata contains no real records, values or names.
- Every generated value must be fictional.
- Do not try to reconstruct or guess the original data.

DATASET METADATA
"""
prompt += json.dumps(profile, indent=2, default=str)

# ============================================================
# 8. PRIVACY LEAK CHECK BEFORE SAVING
# ============================================================

leaks = []
metadata_text = prompt.split("DATASET METADATA", 1)[1].lower()
if not SHARE_COLUMN_NAMES:
    for c in mapping["columns"].values():
        if json.dumps(c["name"].strip().lower()) in metadata_text:
            leaks.append(f"column name '{c['name']}'")
    for t in mapping["tables"].values():
        if json.dumps(str(t).strip().lower()) in metadata_text:
            leaks.append(f"table name '{t}'")

checked = 0
for t_alias, (t_real, df) in tables.items():
    for column in df.columns:
        if pd.api.types.is_numeric_dtype(df[column]) or \
                pd.api.types.is_bool_dtype(df[column]):
            continue
        for value in df[column].dropna().astype(str).str.strip().unique()[:500]:
            checked += 1
            if value.lower() in PLACEHOLDERS:
                continue
            if json.dumps(value.lower()) in metadata_text:
                leaks.append(f"a value from {t_real}.{column}")
                break

# ============================================================
# 9. SAVE OUTPUTS LOCALLY
# ============================================================

out_dir = Path(OUTPUT_DIR)
out_dir.mkdir(exist_ok=True)
(out_dir / "metadata.json").write_text(
    json.dumps(profile, indent=2, default=str), encoding="utf-8")
(out_dir / "synthetic_dataset_prompt.txt").write_text(prompt, encoding="utf-8")
(out_dir / "PRIVATE_column_mapping.json").write_text(
    json.dumps(mapping, indent=2, ensure_ascii=False), encoding="utf-8")

# A readable data dictionary for YOUR reference (real names - never share).
dictionary = []
for tp_, (t_alias, (t_real, _)) in zip(profile["tables"], tables.items()):
    for c in tp_["columns"]:
        alias_name = c["column"]
        real = mapping["columns"].get(alias_name, {}).get("name", alias_name)
        dictionary.append({
            "table_alias": t_alias, "real_table": t_real,
            "column_alias": alias_name, "real_column": real,
            "field_type": c.get("field_type"), "format": c.get("format_hint", ""),
            "hint": c.get("name_based_hint", ""),
            "missing": c.get("missing_percentage_band"),
            "notes": "; ".join(c.get("data_quality_notes", [])),
        })
pd.DataFrame(dictionary).to_csv(out_dir / "PRIVATE_data_dictionary.csv",
                                index=False, encoding="utf-8-sig")

print("=" * 60)
print("DATASET PROFILING COMPLETED")
print("=" * 60)
for t_alias, (t_real, df) in tables.items():
    print(f"{t_alias}: {df.shape[0]:,} rows x {df.shape[1]} columns")
n_rules = sum(len(t.get("rules", [])) for t in profile["tables"])
n_corr = sum(len(t.get("correlations", [])) for t in profile["tables"])
special = [c.get("format_hint") for t in profile["tables"] for c in t["columns"]
           if c.get("format_hint", "").startswith(tuple(l for _, l, _ in SPECIAL_FORMATS))
           or c.get("missing_value_codes")]
print(f"Links between tables found: {len(profile.get('relationships', []))}")
print(f"Logical rules found       : {n_rules}")
print(f"Correlations kept (bands) : {n_corr}")
print(f"Special formats found     : {len(special)}")
for t in profile["tables"]:
    for r in t.get("rules", []):
        print(f"   {t['table']}: {r['rule']}")
for r in profile.get("relationships", []):
    print(f"   link: {r['child_table']}.{r['child_column']} -> "
          f"{r['parent_table']}.{r['parent_column']}")
print("-" * 60)
print(f"Metadata for step 2        : {(out_dir / 'metadata.json').resolve()}")
print(f"Prompt (share ONLY if approved): "
      f"{(out_dir / 'synthetic_dataset_prompt.txt').resolve()}")
print(f"PRIVATE mapping (never share)  : "
      f"{(out_dir / 'PRIVATE_column_mapping.json').resolve()}")
print(f"PRIVATE data dictionary        : "
      f"{(out_dir / 'PRIVATE_data_dictionary.csv').resolve()}")
print("-" * 60)
if leaks:
    print("WARNING - possible leaks found. Review before sharing:")
    for item in leaks:
        print("  -", item)
else:
    print(f"Leak check passed ({checked:,} distinct text values checked; "
          "no names or values found in the metadata).")
print("Check the links and rules above. If one is wrong or missing, use")
print("MANUAL_RELATIONSHIPS or set DETECT_RULES = False, then re-run.")
print("=" * 60)
