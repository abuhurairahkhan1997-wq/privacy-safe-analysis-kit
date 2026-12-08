# ============================================================
# SHARED HELPERS USED BY ALL STEPS
# ------------------------------------------------------------
# Loading (single files, multi-sheet Excel, folders of files),
# header repair, banding, parsing, and the private name mapping.
# You do not normally need to edit this file.
# ============================================================

import csv
import json
import re
from pathlib import Path

import pandas as pd

__version__ = "1.0.0"

PLACEHOLDERS = {
    "na", "n/a", "n.a.", "null", "none", "nan", "-", "--", "?", "unknown",
    "missing", "not available", "tbc", "tbd", "0000-00-00", "#n/a", "",
}
TRUE_TEXT = {"y", "yes", "true", "t", "1", "on"}
FALSE_TEXT = {"n", "no", "false", "f", "0", "off"}
DATA_SUFFIXES = {".csv", ".txt", ".tsv", ".xlsx", ".xlsm", ".xls",
                 ".parquet", ".json"}

# ============================================================
# LOADING
# ============================================================

def read_csv_robust(path, sep=None):
    """Try common encodings; detect the delimiter automatically."""
    last_error = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            use_sep = sep
            if use_sep is None:
                with open(path, "r", encoding=encoding, newline="") as f:
                    sample = f.read(65536)
                try:
                    use_sep = csv.Sniffer().sniff(
                        sample, delimiters=",;\t|").delimiter
                except csv.Error:
                    use_sep = ","
            return pd.read_csv(path, sep=use_sep, encoding=encoding,
                               low_memory=False)
        except UnicodeDecodeError as error:
            last_error = error
    raise last_error


def fix_header(df):
    """Repair common spreadsheet layouts:
    - title rows above the real header ('Unnamed: 1' columns)
    - fully empty rows/columns around the table
    - multi-level headers."""
    df.columns = ["_".join(map(str, c)) if isinstance(c, tuple) else str(c)
                  for c in df.columns]
    unnamed = sum(str(c).startswith("Unnamed") for c in df.columns)
    if len(df.columns) and unnamed / len(df.columns) >= 0.5:
        filled = df.notna().sum(axis=1)
        if len(filled) and filled.max() > 0:
            header_row = int((filled >= filled.max() * 0.8).idxmax())
            new_header = df.loc[header_row].astype(str).str.strip()
            df = df.loc[header_row + 1:].copy()
            df.columns = [h if h not in ("nan", "") else f"Unnamed_{i}"
                          for i, h in enumerate(new_header)]
            df = df.infer_objects()   # restore number/date types below the header
    # Drop columns that are completely empty AND unnamed (layout artefacts).
    drop = [c for c in df.columns
            if str(c).startswith("Unnamed") and df[c].isna().all()]
    df = df.drop(columns=drop)
    # Drop leading/trailing fully empty rows only (keep gaps inside).
    non_empty = df.notna().any(axis=1)
    if non_empty.any():
        first = non_empty.idxmax()
        last = non_empty[::-1].idxmax()
        df = df.loc[first:last]
    df = df.reset_index(drop=True)
    # Make duplicate column names unique.
    seen = {}
    names = []
    for c in df.columns:
        seen[c] = seen.get(c, 0) + 1
        names.append(c if seen[c] == 1 else f"{c}_{seen[c]}")
    df.columns = names
    return df


def _read_one_file(path, sheets=None):
    """Return {table_name: DataFrame} for one file."""
    suffix = path.suffix.lower()
    if suffix in (".csv", ".txt"):
        return {path.stem: read_csv_robust(path)}
    if suffix == ".tsv":
        return {path.stem: read_csv_robust(path, sep="\t")}
    if suffix in (".xlsx", ".xlsm", ".xls"):
        book = pd.read_excel(path, sheet_name=sheets if sheets else None)
        if isinstance(book, pd.DataFrame):
            book = {str(sheets): book}
        return {str(name): df for name, df in book.items()}
    if suffix == ".parquet":
        return {path.stem: pd.read_parquet(path)}
    if suffix == ".json":
        try:
            return {path.stem: pd.read_json(path)}
        except ValueError:
            return {path.stem: pd.read_json(path, lines=True)}
    raise ValueError(f"Unsupported file format: {suffix}")


def load_tables(path_text, sheets=None):
    """Load a single file, every sheet of an Excel workbook, or every
    data file in a folder. Returns {table_name: DataFrame}, skipping
    empty sheets. Table names are the sheet names or file names."""
    path = Path(path_text)
    if not path.exists():
        raise FileNotFoundError(f"Not found: {path}")
    if path.is_dir():
        tables = {}
        for file in sorted(path.iterdir()):
            if file.suffix.lower() in DATA_SUFFIXES and not file.name.startswith("~$"):
                for name, df in _read_one_file(file, sheets).items():
                    key = name if name not in tables else f"{file.stem}_{name}"
                    tables[key] = df
    else:
        tables = _read_one_file(path, sheets)
    cleaned = {}
    for name, df in tables.items():
        df = fix_header(df)
        if df.shape[0] > 0 and df.shape[1] > 0:
            cleaned[name] = df
    if not cleaned:
        raise ValueError("No non-empty tables found.")
    return cleaned

# ============================================================
# BANDS (broad ranges instead of exact figures)
# ============================================================

BAND_ORDER = ["0%", "0-1%", "1-5%", "5-25%", "25-50%", "50-75%",
              "75-100%", "100%"]
BAND_TO_RATE = {"0%": 0.0, "0-1%": 0.005, "1-5%": 0.03, "5-25%": 0.15,
                "25-50%": 0.375, "50-75%": 0.625, "75-100%": 0.875,
                "100%": 1.0}


def percentage_band(value):
    if value == 0:
        return "0%"
    for upper, label in [(1, "0-1%"), (5, "1-5%"), (25, "5-25%"),
                         (50, "25-50%"), (75, "50-75%")]:
        if value <= upper:
            return label
    return "75-100%" if value < 100 else "100%"


def count_band(value):
    if value == 0:
        return "0"
    if value == 1:
        return "1"
    for upper, label in [
        (10, "2-10"), (50, "11-50"), (100, "51-100"),
        (1_000, "101-1,000"), (10_000, "1,001-10,000"),
        (100_000, "10,001-100,000"), (1_000_000, "100,001-1,000,000"),
    ]:
        if value <= upper:
            return label
    return "More than 1,000,000"


def band_rate(band):
    return BAND_TO_RATE.get(band, 0.0)


def band_upper(band):
    text = str(band).replace(",", "")
    if text.startswith("More than"):
        return int(text.split()[-1]) * 2
    return int(text.split("-")[-1])


def band_lower(band):
    text = str(band).replace(",", "")
    if text.startswith("More than"):
        return int(text.split()[-1]) + 1
    return int(text.split("-")[0])

# ============================================================
# PARSING (shared by pipeline and diagnosis)
# ============================================================

def date_format_from_hint(hint):
    hint = hint or ""
    if hint.startswith("%Y-%m-%d %H"):
        return "ISO8601"            # accepts 'T' or space, with or without fractions
    month_first = "(month first)" in hint
    table = [
        ("DD/MM/YYYY HH:MM", "%m/%d/%Y %H:%M" if month_first else "%d/%m/%Y %H:%M"),
        ("DD/MM", "%m/%d/%Y" if month_first else "%d/%m/%Y"),
        ("DD-MM", "%m-%d-%Y" if month_first else "%d-%m-%Y"),
        ("DD.MM", "%d.%m.%Y"),
        ("D Mon", "%d %b %Y"),
        ("Mon D", "%b %d, %Y"),
        ("YYYYMMDD", "%Y%m%d"),
        ("%", hint),
    ]
    for prefix, fmt in table:
        if hint.startswith(prefix):
            return fmt
    return None


def parse_dates(s, hint):
    fmt = date_format_from_hint(hint)
    if fmt:
        parsed = pd.to_datetime(s, format=fmt, errors="coerce")
        leftover = parsed.isna() & s.notna()
        if leftover.any():
            parsed[leftover] = pd.to_datetime(
                s[leftover], errors="coerce", format="mixed",
                dayfirst="month first" not in hint)
        return parsed
    return pd.to_datetime(s, errors="coerce", format="mixed", dayfirst=True)


def parse_number_text(s, european=False):
    """Text -> numbers. Handles '£1,234.50', '(12.00)' (negative),
    '<0.5' / '>1000' (detection limits -> the limit value), '1.2e-05',
    '5.6 mmol/L' (unit dropped), and with european=True '1.234,50 €'."""
    t = s.astype(str).str.strip()
    negative = t.str.match(r"^\(.*\)$")
    if european:
        t = t.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    t = t.str.replace("^(<=|>=|[<>" + chr(0x2264) + chr(0x2265) + "~])\\s*", "", regex=True)
    t = t.str.replace(r"[£$€,%()\s]", "", regex=True)
    t = t.str.extract(r"^([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)", expand=False)
    values = pd.to_numeric(t, errors="coerce")
    return values.where(~negative, -values.abs())


def to_numbers(series, field_type, format_hint=""):
    """Numeric view of a column for rule checks (no data leaves)."""
    if field_type == "Numeric stored as text" and "leading zeros" not in (format_hint or ""):
        return parse_number_text(series, "European" in (format_hint or ""))
    if field_type in ("Integer", "Decimal numeric"):
        return pd.to_numeric(series, errors="coerce")
    return None


def to_dates(series, field_type, format_hint=""):
    if field_type == "Date or datetime":
        return pd.to_datetime(series, errors="coerce")
    if field_type == "Date stored as text":
        return parse_dates(series.astype(object).where(series.notna()), format_hint)
    return None

# ============================================================
# PRIVATE MAPPING (aliases <-> real names)
# ============================================================
# Format (version 2):
# {"tables":  {"table_01": "Orders", ...},
#  "columns": {"column_001": {"table": "table_01", "name": "order_id"}, ...}}

def load_mapping(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "columns" not in data:                     # version 1 (single table)
        data = {"tables": {"table_01": "table_01"},
                "columns": {a: {"table": "table_01", "name": n}
                            for a, n in data.items()}}
    return data


def display_labels(mapping):
    """alias -> readable real label. Adds the table name only when the
    same column name appears in more than one table."""
    names = [c["name"] for c in mapping["columns"].values()]
    labels = {}
    for alias, c in mapping["columns"].items():
        if names.count(c["name"]) > 1 and len(mapping["tables"]) > 1:
            labels[alias] = f"{mapping['tables'][c['table']]}.{c['name']}"
        else:
            labels[alias] = c["name"]
    labels.update({alias: str(name) for alias, name in mapping["tables"].items()})
    return labels


def real_tables_to_aliases(real_tables, mapping):
    """Rename real tables/columns to aliases using the mapping.
    Returns ({table_alias: df}, problems list)."""
    problems = []
    result = {}
    real_table_to_alias = {real: alias for alias, real in mapping["tables"].items()}
    single = len(mapping["tables"]) == 1 and len(real_tables) == 1
    for table_alias, real_table in mapping["tables"].items():
        if single:
            df = next(iter(real_tables.values()))
        elif real_table in real_tables:
            df = real_tables[real_table]
        else:
            problems.append(f"{table_alias}: expected table/sheet not found")
            continue
        columns = {c["name"]: alias for alias, c in mapping["columns"].items()
                   if c["table"] == table_alias}
        missing = [alias for name, alias in columns.items() if name not in df.columns]
        extra = [c for c in df.columns if c not in columns]
        if missing:
            problems.append(f"{table_alias}: {len(missing)} expected column(s) missing "
                            f"({', '.join(missing)})")
        if extra:
            problems.append(f"{table_alias}: {len(extra)} extra column(s) ignored")
        keep = [name for name in columns if name in df.columns]
        result[table_alias] = df[keep].rename(columns=columns)
    extra_tables = [t for t in real_tables if t not in real_table_to_alias and not single]
    if extra_tables:
        problems.append(f"{len(extra_tables)} extra table(s)/sheet(s) ignored")
    return result, problems


def normalise_name(name):
    """'CustomerID', 'Customer ID', 'customer-id' -> 'customer_id'."""
    text = str(name)
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text)
    text = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", text)
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


# ============================================================
# SPECIAL FORMATS (healthcare, bioinformatics, structured codes)
# ============================================================
# (kind, label shown in metadata, regex). Only the LABEL is exported.

SPECIAL_FORMATS = [
    ("nhs", "NHS number (10 digits)", r"^\d{3}[ -]?\d{3}[ -]?\d{4}$"),
    ("icd10", "Clinical/procedure code (ICD-10/OPCS-4 style, e.g. A00.0)",
     r"^[A-Z]\d{2}(\.?\d{1,2})?[A-Z]?$"),
    ("ensembl", "Ensembl ID (e.g. ENSG00000139618)", r"^ENS[A-Z]*[GTPE]\d{11}(\.\d+)?$"),
    ("refseq", "RefSeq accession (e.g. NM_000059)", r"^[NX][MRP]_\d+(\.\d+)?$"),
    ("rsid", "dbSNP rsID (e.g. rs123456)", r"^rs\d+$"),
    ("genomic_position", "Genomic position (e.g. chr1:12345)",
     r"^(chr)?([1-9]|1\d|2[0-2]|X|Y|M|MT):\d+(-\d+)?$"),
    ("dna", "DNA/RNA sequence", r"^[ACGTUN]{8,}$"),
    ("protein", "Protein sequence", r"^[ACDEFGHIKLMNPQRSTVWY]{12,}$"),
    ("uniprot", "UniProt accession (e.g. P38398)",
     r"^([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9][A-Z][A-Z0-9]{2}[0-9])$"),
    ("tcga", "TCGA-style sample barcode", r"^TCGA-[A-Z0-9]{2}-[A-Z0-9]{4}"),
    ("time", "Time of day (HH:MM)", r"^([01]?\d|2[0-3]):[0-5]\d(:[0-5]\d)?$"),
]


def special_kind(format_hint):
    for kind, label, _ in SPECIAL_FORMATS:
        if format_hint and format_hint.startswith(label):
            return kind
    if format_hint and format_hint.startswith("Structured code with pattern"):
        return "mask"
    return None


def nhs_check_digit(first9):
    """NHS number Modulus 11 check digit (None if invalid)."""
    total = sum(int(d) * w for d, w in zip(first9, range(10, 1, -1)))
    check = 11 - total % 11
    if check == 11:
        return 0
    return None if check == 10 else check


def nhs_valid(text):
    digits = re.sub(r"\D", "", str(text))
    return len(digits) == 10 and nhs_check_digit(digits[:9]) == int(digits[9])


def text_mask(value):
    """'ORD-100000' -> 'AAA-999999' (letters -> A/a, digits -> 9)."""
    value = re.sub(r"[A-Z]", "A", str(value))
    value = re.sub(r"[a-z]", "a", value)
    return re.sub(r"\d", "9", value)
