# ============================================================
# STEP 3 - REUSABLE ANALYSIS PIPELINE  (Privacy-Safe Analysis Kit v1.0.0)
# ------------------------------------------------------------
# One pipeline, two modes:
#   MODE = "synthetic" -> develop and test on the fake dataset
#   MODE = "real"      -> run the SAME code on the real dataset,
#                         inside the secure environment only
#
# How it stays privacy-safe:
#   - The code only refers to column aliases (column_001 ...),
#     so it can be discussed with an approved AI tool without
#     revealing real column names.
#   - In real mode, real columns are renamed to aliases using
#     PRIVATE_column_mapping.json, the same code runs, and the
#     real names are put back only in the final outputs.
#
# Produces (in outputs_synthetic/ or outputs_real/):
#   analysis_report.xlsx, charts/*.png, presentation.pptx
#
# Errors in real mode are never printed in full: see safe_errors.py
# and docs/SAFE_ERROR_HANDLING.md.
# ============================================================

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from safe_errors import safe_run, register_real_data
from kit_common import (
    PLACEHOLDERS, TRUE_TEXT, FALSE_TEXT, load_tables, load_mapping,
    display_labels, real_tables_to_aliases,
    parse_dates, parse_number_text, band_upper,
)

# ============================================================
# 1. CONFIGURATION
# ============================================================

MODE = "synthetic"          # "synthetic" or "real"

# None = use synthetic_data/synthetic_dataset.xlsx or .csv automatically.
SYNTHETIC_DATA_PATH = None

# Real data: a file, a multi-sheet Excel workbook, or a folder of files.
REAL_DATA_PATH = "example_data/demo_dataset.csv"   # change to your real data
SHEETS = None               # Excel only: None = every sheet

# Several linked tables: which table to analyse (alias, e.g. "table_01").
# None = automatic (the largest table that links to others). Linked
# tables are joined on so their columns (e.g. customer country) can be used.
ANALYSIS_TABLE = None
JOIN_LINKED_TABLES = True

METADATA_PATH = "profiler_output/metadata.json"
MAPPING_PATH = "profiler_output/PRIVATE_column_mapping.json"

REPORT_TITLE = "Data Analysis Report"

# Analysis columns, as aliases. None = chosen automatically.
MEASURE_COLUMN = None       # number to total/average, e.g. sales
GROUP_COLUMN = None         # category to compare, e.g. region
DATE_COLUMN = None          # date for trends

# Optional friendly labels for charts in synthetic mode,
# e.g. {"column_007": "Amount"}. Real mode uses the real names.
DISPLAY_NAMES = {}

# Numeric codes that mean "missing" (e.g. -999, 9999). Codes found by the
# profiler are added automatically; list any others here.
MISSING_VALUE_CODES = []

# Small-number suppression for REAL-mode outputs (health/statistical
# disclosure control): group counts below this are shown as "<N" and
# their totals hidden. 0 = off. NHS/ONS practice often uses 5 or 10 -
# follow your organisation's rule.
SUPPRESS_SMALL_COUNTS = 0

DROP_DUPLICATE_ROWS = True
DROP_EMPTY_COLUMNS = True
TOP_N_GROUPS = 10

# Real cleaned data in the Excel report. Keep False if the
# report will be shared beyond people allowed to see raw data.
EXPORT_CLEAN_DATA = False

# Chart style (single-series blue, recessive grey axes).
COLOUR = "#257de0"
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"

# Columns with these hints are never used as chart groups.
PERSONAL_HINTS = ("sensitive", "credential", "name-like", "email",
                  "telephone", "identifier")
# ============================================================
# 2. LOADING
# ============================================================

def load_for_mode():
    """Return ({table_alias: DataFrame}, labels). Columns always use
    aliases, so the same code runs on synthetic and real data."""
    if MODE == "synthetic":
        path = SYNTHETIC_DATA_PATH
        if path is None:
            book = Path("synthetic_data/synthetic_dataset.xlsx")
            path = book if book.exists() else Path("synthetic_data/synthetic_dataset.csv")
        tables = load_tables(path)
        if len(tables) == 1:
            tables = {"table_01": next(iter(tables.values()))}
        labels = {c: DISPLAY_NAMES.get(c, c)
                  for df in tables.values() for c in df.columns}
        return tables, labels

    if MODE != "real":
        raise ValueError('MODE must be "synthetic" or "real"')

    mapping = load_mapping(MAPPING_PATH)
    real_tables = load_tables(REAL_DATA_PATH, SHEETS)
    tables, problems = real_tables_to_aliases(real_tables, mapping)
    serious = [p for p in problems if "missing" in p or "not found" in p]
    for problem in problems:
        print("Note:", problem)            # aliases only, safe to show
    if serious:
        raise ValueError("The real data does not match the profile. "
                         "Re-run step 1 on this data, then step 2.")
    return tables, display_labels(mapping)

# ============================================================
# 3. DATA QUALITY ASSESSMENT
# ============================================================

def quality_table(df, labels, table="table_01"):
    rows = []
    for c in df.columns:
        s = df[c]
        text = s.dropna().astype(str).str.strip().str.lower()
        rows.append({
            "table": table,
            "column": labels.get(c, c),
            "alias": c,
            "dtype": str(s.dtype),
            "missing_%": round(s.isna().mean() * 100, 2) if len(s) else 0,
            "placeholder_text_count": int(text.isin(PLACEHOLDERS).sum()),
            "distinct_values": int(s.nunique(dropna=True)),
        })
    return pd.DataFrame(rows)

# ============================================================
# 4. CLEANING (driven by metadata.json)
# ============================================================

def unify_case(s):
    """Map 'north', 'NORTH ', 'North' to the most common spelling."""
    key = s.str.lower()
    if key.dropna().empty:
        return s
    canonical = s.dropna().groupby(key.dropna()).agg(
        lambda x: x.value_counts().index[0])
    return key.map(canonical)


def clean(df, columns, log, table="table_01"):
    df = df.copy()
    columns_meta = {c["column"]: c for c in columns}

    # Remove fully empty rows.
    before = len(df)
    df = df.dropna(how="all")
    log.append((table, "Remove fully empty rows", "all", before - len(df)))

    for c in df.columns:
        info = columns_meta.get(c, {})
        ftype = info.get("field_type", "")
        hint = info.get("format_hint") or ""
        s = df[c]

        # Text tidy-up: trim spaces, placeholders -> missing.
        if not pd.api.types.is_numeric_dtype(s) and \
                not pd.api.types.is_bool_dtype(s) and \
                not pd.api.types.is_datetime64_any_dtype(s):
            s = s.astype(object)
            text = s.where(s.isna(), s.astype(str).str.strip())
            changed = int(((text != s) & s.notna()).sum())
            placeholder = text.notna() & text.astype(str).str.lower().isin(PLACEHOLDERS)
            text[placeholder] = np.nan
            if changed:
                log.append((table, "Trim leading/trailing spaces", c, changed))
            if placeholder.sum():
                log.append((table, "Placeholder text -> missing", c, int(placeholder.sum())))
            s = text

        if ftype in ("Date stored as text", "Date or datetime"):
            before_missing = s.isna().sum()
            s = parse_dates(s, hint)
            failed = int(s.isna().sum() - before_missing)
            log.append((table, "Convert to date", c, int(s.notna().sum())))
            if failed:
                log.append((table, "Dates that could not be read -> missing", c, failed))

        elif ftype == "Numeric stored as text" and "leading zeros" not in hint:
            before_missing = s.isna().sum()
            qualifiers = int(s.astype(str).str.strip().str.match(r"^(<=|>=|[<>~])").sum())
            s = parse_number_text(s, "European" in hint)
            if qualifiers:
                log.append((table, "Values with < or > qualifier (kept as the limit value)",
                            c, qualifiers))
            failed = int(s.isna().sum() - before_missing)
            log.append((table, "Convert text to number", c, int(s.notna().sum())))
            if failed:
                log.append((table, "Numbers that could not be read -> missing", c, failed))

        elif ftype in ("Integer", "Decimal numeric"):
            s = pd.to_numeric(s, errors="coerce")

        codes = list(info.get("missing_value_codes", [])) + list(MISSING_VALUE_CODES)
        if codes and pd.api.types.is_numeric_dtype(s):
            is_code = s.isin(codes)
            if is_code.any():
                s = s.mask(is_code)
                log.append((table, "Numeric missing-value codes -> missing", c,
                            int(is_code.sum())))

        elif ftype == "Boolean stored as text":
            lower = s.astype(str).str.lower()
            s = pd.Series(
                np.where(lower.isin(TRUE_TEXT), True,
                         np.where(lower.isin(FALSE_TEXT), False, None)),
                index=s.index, dtype="object").astype("boolean")
            unknown = int((s.isna() & lower.ne("nan") & df[c].notna()).sum())
            log.append((table, "Convert Yes/No text to True/False", c, int(s.notna().sum())))
            if unknown:
                log.append((table, "Unrecognised Yes/No values -> missing", c, unknown))

        elif ftype == "Categorical text":
            before_distinct = s.nunique()
            s = unify_case(s)
            merged = before_distinct - s.nunique()
            if merged:
                log.append((table, "Merge capitalisation variants", c, int(merged)))

        df[c] = s

    if DROP_EMPTY_COLUMNS:
        empty = [c for c in df.columns if df[c].isna().all()]
        df = df.drop(columns=empty)
        for c in empty:
            log.append((table, "Drop completely empty column", c, 0))

    if DROP_DUPLICATE_ROWS:
        before = len(df)
        df = df.drop_duplicates()
        log.append((table, "Remove duplicate rows", "all", before - len(df)))

    return df

# ============================================================
# 5. COMBINE LINKED TABLES, THEN CHOOSE ANALYSIS COLUMNS
# ============================================================

def _key(series):
    """Comparable key text (1.0 -> '1', trims spaces)."""
    s = series.copy()
    if pd.api.types.is_float_dtype(s):
        whole = s.notna() & (s % 1 == 0)
        s = s.astype(object)
        s[whole] = s[whole].astype(float).astype("int64")
    return s.astype(str).str.strip().where(series.notna())


def default_analysis_table(meta, tables):
    """Chosen from metadata only, so synthetic and real runs agree:
    prefer tables that point to others but nothing points to (e.g. lab
    results -> admissions -> patients), then the largest row range."""
    rels = meta.get("relationships", [])
    children = {r["child_table"] for r in rels}
    parents = {r["parent_table"] for r in rels}

    def size(t):
        rows = t.get("number_of_rows")
        return rows if isinstance(rows, int) else band_upper(rows)

    ranked = sorted(
        (t for t in meta["tables"] if t["table"] in tables),
        key=lambda t: (t["table"] not in children, t["table"] in parents, -size(t), t["table"]))
    return ranked[0]["table"]


def build_analysis_table(tables, meta, log):
    """Start from one table and LEFT-join the tables it links to
    (and their links), using the relationships in metadata.json.
    Rows never multiply: duplicate parent keys are removed first."""
    rels = meta.get("relationships", [])
    if ANALYSIS_TABLE:
        base = ANALYSIS_TABLE
    else:
        base = default_analysis_table(meta, tables)
    df = tables[base].copy()
    joined, frontier, links = {base}, [base], []
    while JOIN_LINKED_TABLES and frontier:
        current = frontier.pop(0)
        for r in rels:
            parent_alias = r["parent_table"]
            if r["child_table"] != current or parent_alias in joined \
                    or parent_alias not in tables or r["child_column"] not in df.columns:
                continue
            parent = tables[parent_alias]
            key = r["parent_column"]
            dupes = int(parent[key].duplicated().sum())
            if dupes:
                parent = parent.drop_duplicates(subset=[key])
                log.append((parent_alias, "Duplicate keys removed before join", key, dupes))
            df["_child_key"] = _key(df[r["child_column"]])
            parent = parent.assign(_parent_key=_key(parent[key]))
            before = len(df)
            df = df.merge(parent, how="left", left_on="_child_key",
                          right_on="_parent_key").drop(columns=["_child_key", "_parent_key"])
            assert len(df) == before, "join changed the row count"
            unmatched = int((df[key].isna() & df[r["child_column"]].notna()).sum())
            log.append((base, "Rows with no matching record in linked table",
                        r["child_column"], unmatched))
            links.append({"from_table": current, "from_column": r["child_column"],
                          "to_table": parent_alias, "to_column": key,
                          "rows_without_match": unmatched})
            joined.add(parent_alias)
            frontier.append(parent_alias)
    return base, df, joined, links


def choose_columns(df, meta, base=None):
    """Pick columns from metadata.json only, so synthetic and real
    runs always choose the SAME columns. Set MEASURE_COLUMN,
    GROUP_COLUMN and DATE_COLUMN above to override."""
    # The analysis table's own columns come first, then linked tables.
    ordered = sorted(meta["tables"], key=lambda t: t["table"] != base)
    info = [c for t in ordered for c in t["columns"] if c["column"] in df.columns]

    def hint(c):
        return (c.get("name_based_hint") or "").lower()

    base_cols = {c["column"] for t in meta["tables"] if t["table"] == base
                 for c in t["columns"]}
    # Sensitive columns (e.g. date of birth) are never chosen automatically.
    info = [c for c in info if "sensitive" not in hint(c) and "credential" not in hint(c)]
    date_col = DATE_COLUMN or next(
        (c["column"] for c in info
         if c.get("field_type") in ("Date or datetime", "Date stored as text")),
        None)

    numeric = [c for c in info
               if c.get("field_type") in ("Integer", "Decimal numeric",
                                          "Numeric stored as text")
               and "identifier" not in hint(c)
               and not (c.get("all_non_null_values_unique") and c.get("whole_numbers_only"))
               and c.get("distinct_value_band") not in ("1", "2-10")]
    # Money columns first, then the largest typical size (a total
    # rather than a unit price).
    numeric.sort(key=lambda c: (c["column"] not in base_cols, "monetary" not in hint(c),
                                c.get("size_rank_among_numeric_columns", 99)))
    measure_col = MEASURE_COLUMN or (numeric[0]["column"] if numeric else None)

    band_order = {"2-10": 0, "11-50": 1}
    groups = [c for c in info
              if c.get("field_type") == "Categorical text"
              and c.get("distinct_value_band") in band_order
              and not any(word in hint(c) for word in PERSONAL_HINTS)]
    groups.sort(key=lambda c: (c["column"] not in base_cols, band_order[c["distinct_value_band"]]))
    group_col = GROUP_COLUMN or (groups[0]["column"] if groups else None)
    return measure_col, group_col, date_col

# ============================================================
# 6. ANALYSIS
# ============================================================

def analyse(df, measure, group, date, labels):
    results = {}
    kpis = [("Rows analysed", f"{len(df):,}"),
            ("Columns analysed", f"{df.shape[1]}")]

    if measure:
        m = df[measure]
        kpis += [
            (f"Total {labels[measure]}", f"{m.sum():,.2f}"),
            (f"Average {labels[measure]}", f"{m.mean():,.2f}"),
            (f"Median {labels[measure]}", f"{m.median():,.2f}"),
        ]
        q1, q3 = m.quantile([0.25, 0.75])
        iqr = q3 - q1
        outliers = ((m < q1 - 1.5 * iqr) | (m > q3 + 1.5 * iqr)) if iqr > 0 \
            else pd.Series(False, index=m.index)
        df[f"{measure}_is_outlier"] = outliers
        kpis.append((f"Outliers in {labels[measure]} (flagged, not removed)",
                     f"{int(outliers.sum()):,}"))

    if group:
        kpis.append((f"Distinct {labels[group]}", f"{df[group].nunique():,}"))
        agg = {"rows": (group, "size")}
        if measure:
            agg.update(total=(measure, "sum"), average=(measure, "mean"))
        by_group = (df.groupby(group, dropna=False).agg(**agg)
                    .sort_values("total" if measure else "rows", ascending=False))
        by_group["share_%"] = (by_group["total" if measure else "rows"] /
                               by_group["total" if measure else "rows"].sum() * 100).round(1)
        by_group.index = by_group.index.fillna("(missing)")
        by_group.index.name = labels[group]
        by_group = by_group.round(2)
        small = by_group["rows"] < max(SUPPRESS_SMALL_COUNTS, 5)
        if MODE == "real" and SUPPRESS_SMALL_COUNTS > 0 and small.any():
            by_group = by_group.astype(object)
            by_group.loc[small, :] = "suppressed"
            by_group.loc[small, "rows"] = f"<{SUPPRESS_SMALL_COUNTS}"
            kpis.append(("Groups with small counts suppressed", f"{int(small.sum())}"))
        elif MODE == "real" and small.any():
            print(f"Note: {int(small.sum())} group(s) have fewer than 5 rows. For health or "
                  "personal data, set SUPPRESS_SMALL_COUNTS (e.g. 5) before sharing outputs.")
        results["by_group"] = by_group

    if date:
        d = df[date]
        kpis.append(("Date range", f"{d.min():%d %b %Y} to {d.max():%d %b %Y}"))
        monthly = df.dropna(subset=[date]).set_index(date)
        agg = {"rows": (monthly.columns[0], "size")}
        if measure:
            agg["total"] = (measure, "sum")
        by_month = monthly.groupby(pd.Grouper(freq="MS")).agg(**agg)
        by_month.index = by_month.index.strftime("%Y-%m")
        by_month.index.name = "month"
        results["by_month"] = by_month.round(2)

    numeric_cols = [c for c in df.columns
                    if pd.api.types.is_numeric_dtype(df[c])
                    and not pd.api.types.is_bool_dtype(df[c])]
    if numeric_cols:
        summary = df[numeric_cols].describe().T.round(2)
        summary.index = [labels.get(c, c) for c in summary.index]
        results["numeric_summary"] = summary

    results["kpis"] = pd.DataFrame(kpis, columns=["KPI", "Value"])
    return results

# ============================================================
# 7. CHARTS
# ============================================================

def style(ax, title):
    ax.set_title(title, loc="left", color=TEXT, fontsize=13, pad=12)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.set_axisbelow(True)


def make_charts(df, results, measure, group, date, labels, quality_before, out):
    out.mkdir(parents=True, exist_ok=True)
    charts = []

    if "by_group" in results:
        data = results["by_group"]
        data = data[pd.to_numeric(data["rows"], errors="coerce").notna()]   # skip suppressed
        data = data.head(TOP_N_GROUPS).iloc[::-1].copy()
        value = "total" if measure else "rows"
        fig, ax = plt.subplots(figsize=(10, 5.5))
        ax.barh(data.index.astype(str), pd.to_numeric(data[value]), color=COLOUR, height=0.6)
        ax.xaxis.grid(True, color=GRID)
        what = f"Total {labels[measure]}" if measure else "Rows"
        style(ax, f"{what} by {labels[group]} (top {TOP_N_GROUPS})")
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda x, _: f"{x:,.0f}"))
        fig.tight_layout()
        path = out / "by_group.png"
        fig.savefig(path, dpi=150)
        plt.close(fig)
        charts.append((f"{what} by {labels[group]}", path))

    if "by_month" in results and len(results["by_month"]) > 1:
        data = results["by_month"]
        value = "total" if measure else "rows"
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.plot(range(len(data)), data[value], color=COLOUR, linewidth=2)
        step = max(1, len(data) // 12)
        ax.set_xticks(range(0, len(data), step))
        ax.set_xticklabels(data.index[::step], rotation=45, ha="right")
        ax.yaxis.grid(True, color=GRID)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda x, _: f"{x:,.0f}"))
        what = f"Total {labels[measure]}" if measure else "Rows"
        last = df[date].max()
        partial = last < last + pd.offsets.MonthEnd(0) - pd.Timedelta(days=1)
        style(ax, f"{what} per month"
              + (" (last month incomplete)" if partial else ""))
        fig.tight_layout()
        path = out / "monthly_trend.png"
        fig.savefig(path, dpi=150)
        plt.close(fig)
        charts.append((f"{what} per month", path))

    if measure:
        values = df[measure].dropna()
        fig, ax = plt.subplots(figsize=(10, 5))
        upper = values.quantile(0.99)
        ax.hist(values[values <= upper], bins=40, color=COLOUR,
                edgecolor="white", linewidth=1)
        ax.yaxis.grid(True, color=GRID)
        style(ax, f"Distribution of {labels[measure]} (top 1% hidden)")
        ax.set_ylabel("Rows", color=MUTED)
        fig.tight_layout()
        path = out / "distribution.png"
        fig.savefig(path, dpi=150)
        plt.close(fig)
        charts.append((f"Distribution of {labels[measure]}", path))

    missing = quality_before.set_index("column")["missing_%"]
    missing = missing[missing > 0].sort_values().tail(15)
    if len(missing):
        fig, ax = plt.subplots(figsize=(10, max(3, 0.4 * len(missing) + 1.5)))
        ax.barh(missing.index.astype(str), missing.values, color=COLOUR, height=0.6)
        ax.xaxis.grid(True, color=GRID)
        ax.set_xlabel("% missing", color=MUTED)
        style(ax, "Missing values before cleaning")
        fig.tight_layout()
        path = out / "missing_values.png"
        fig.savefig(path, dpi=150)
        plt.close(fig)
        charts.append(("Missing values before cleaning", path))

    return charts

# ============================================================
# 8. EXCEL REPORT AND POWERPOINT
# ============================================================

def write_excel(path, results, log_df, quality_before, quality_after, clean_df,
                labels, overview=None, links=None):
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        results["kpis"].to_excel(writer, sheet_name="KPIs", index=False)
        if overview is not None:
            overview.to_excel(writer, sheet_name="Tables", index=False)
        if links:
            pd.DataFrame(links).to_excel(writer, sheet_name="Link_Checks", index=False)
        log_df.to_excel(writer, sheet_name="Cleaning_Log", index=False)
        quality_before.to_excel(writer, sheet_name="Quality_Before", index=False)
        quality_after.to_excel(writer, sheet_name="Quality_After", index=False)
        for key, sheet in (("by_group", "By_Group"), ("by_month", "By_Month"),
                           ("numeric_summary", "Numeric_Summary")):
            if key in results:
                results[key].to_excel(writer, sheet_name=sheet)
        if EXPORT_CLEAN_DATA:
            clean_df.rename(columns=labels).to_excel(
                writer, sheet_name="Clean_Data", index=False)
        for sheet in writer.sheets.values():
            for column in sheet.columns:
                width = max(len(str(cell.value or "")) for cell in column)
                sheet.column_dimensions[column[0].column_letter].width = \
                    min(max(width + 2, 10), 60)


def write_pptx(path, results, charts, log_df, quality_before, n_rows_raw):
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor
    except ImportError:
        print("python-pptx not installed - PowerPoint skipped "
              "(pip install python-pptx).")
        return False

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    dark, muted = RGBColor(0x19, 0x19, 0x19), RGBColor(0x66, 0x66, 0x66)

    def add_text(slide, text, left, top, width, height, size, colour, bold=False):
        box = slide.shapes.add_textbox(Inches(left), Inches(top),
                                       Inches(width), Inches(height))
        frame = box.text_frame
        frame.word_wrap = True
        lines = text if isinstance(text, list) else [text]
        for i, line in enumerate(lines):
            para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            para.text = line
            para.font.size = Pt(size)
            para.font.bold = bold
            para.font.color.rgb = colour
            para.space_after = Pt(8)

    # Title slide.
    slide = prs.slides.add_slide(blank)
    add_text(slide, REPORT_TITLE, 0.8, 2.6, 11.5, 1.2, 40, dark, bold=True)
    add_text(slide, f"Prepared {datetime.now():%d %B %Y}"
             + ("  |  SYNTHETIC TEST DATA" if MODE == "synthetic" else ""),
             0.8, 3.8, 11.5, 0.6, 16, muted)

    # KPI slide.
    slide = prs.slides.add_slide(blank)
    add_text(slide, "Key figures", 0.8, 0.5, 11.5, 0.8, 28, dark, bold=True)
    kpis = results["kpis"]
    table = slide.shapes.add_table(len(kpis) + 1, 2, Inches(0.8), Inches(1.5),
                                   Inches(11.5), Inches(0.4 * (len(kpis) + 1))).table
    table.columns[0].width, table.columns[1].width = Inches(7.5), Inches(4)
    for j, head in enumerate(["KPI", "Value"]):
        table.cell(0, j).text = head
    for i, (k, v) in enumerate(kpis.itertuples(index=False), start=1):
        table.cell(i, 0).text, table.cell(i, 1).text = str(k), str(v)
    for row in table.rows:
        for cell in row.cells:
            cell.text_frame.paragraphs[0].font.size = Pt(14)

    # Data quality slide.
    slide = prs.slides.add_slide(blank)
    add_text(slide, "Data quality and cleaning", 0.8, 0.5, 11.5, 0.8, 28, dark, bold=True)
    summary = (log_df.groupby("step")["rows_or_values_affected"].sum()
               .sort_values(ascending=False))
    lines = [f"Rows received: {n_rows_raw:,}"] + [
        f"{step}: {int(n):,}" for step, n in summary.items() if n > 0][:9]
    add_text(slide, lines, 0.8, 1.5, 11.5, 5.5, 18, dark)

    # Chart slides.
    for title, image in charts:
        slide = prs.slides.add_slide(blank)
        add_text(slide, title, 0.8, 0.4, 11.5, 0.8, 26, dark, bold=True)
        # Fit the chart inside a 11.9 x 5.8 inch area.
        from PIL import Image
        with Image.open(image) as im:
            ratio = im.width / im.height
        width, height = (11.9, 11.9 / ratio) if ratio > 11.9 / 5.8 \
            else (5.8 * ratio, 5.8)
        slide.shapes.add_picture(str(image), Inches((13.333 - width) / 2),
                                 Inches(1.3), Inches(width), Inches(height))

    # Closing slide.
    slide = prs.slides.add_slide(blank)
    add_text(slide, "Next steps", 0.8, 0.5, 11.5, 0.8, 28, dark, bold=True)
    add_text(slide, ["Add your findings and recommendations here."],
             0.8, 1.5, 11.5, 2, 18, muted)
    prs.save(path)
    return True

# ============================================================
# 9. RUN
# ============================================================

def main():
    meta = json.loads(Path(METADATA_PATH).read_text(encoding="utf-8"))
    if "tables" not in meta:                       # older single-table metadata
        meta = {"tables": [dict(meta, table="table_01")], "relationships": []}
    out = Path(f"outputs_{MODE}")
    out.mkdir(exist_ok=True)

    tables_raw, labels = load_for_mode()
    if MODE == "real":
        for df in tables_raw.values():
            register_real_data(df)   # lets the error leak check find real values
    for alias, df in tables_raw.items():
        print(f"Loaded {MODE} {alias}: {df.shape[0]:,} rows x {df.shape[1]} columns")

    columns_of = {t["table"]: t["columns"] for t in meta["tables"]}
    log, tables_clean = [], {}
    quality_before = pd.concat([quality_table(df, labels, alias)
                                for alias, df in tables_raw.items()], ignore_index=True)
    for alias, df in tables_raw.items():
        tables_clean[alias] = clean(df, columns_of.get(alias, []), log, alias)
    quality_after = pd.concat([quality_table(df, labels, alias)
                               for alias, df in tables_clean.items()], ignore_index=True)

    base, df, joined, links = build_analysis_table(tables_clean, meta, log)
    log_df = pd.DataFrame(log, columns=["table", "step", "column",
                                        "rows_or_values_affected"])
    log_df["column"] = log_df["column"].map(lambda c: labels.get(c, c))
    overview = pd.DataFrame([{
        "table": alias,
        "rows_received": len(tables_raw[alias]),
        "rows_after_cleaning": len(tables_clean[alias]),
        "columns": tables_raw[alias].shape[1],
        "used_in_analysis": alias in joined,
    } for alias in tables_raw])
    if len(tables_raw) > 1:
        print(f"Analysis table: {base} joined with {sorted(joined - {base}) or 'none'}")

    measure, group, date = choose_columns(df, meta, base)
    print(f"Measure: {labels.get(measure)} | Group: {labels.get(group)} | "
          f"Date: {labels.get(date)}")

    results = analyse(df, measure, group, date, labels)
    if len(tables_raw) > 1:
        extra = pd.DataFrame([("Tables combined", f"{len(joined)} of {len(tables_raw)}")]
                             + [(f"Rows with no match in {labels.get(l['to_table'], l['to_table'])}",
                                 f"{l['rows_without_match']:,}") for l in links],
                             columns=["KPI", "Value"])
        results["kpis"] = pd.concat([results["kpis"], extra], ignore_index=True)
    charts = make_charts(df, results, measure, group, date, labels,
                         quality_before, out / "charts")

    excel_path = out / "analysis_report.xlsx"
    log_df["table"] = log_df["table"].map(lambda t: labels.get(t, t))
    quality_before["table"] = quality_before["table"].map(lambda t: labels.get(t, t))
    quality_after["table"] = quality_after["table"].map(lambda t: labels.get(t, t))
    overview["table"] = overview["table"].map(lambda t: labels.get(t, t))
    link_rows = [{k: labels.get(v, v) if isinstance(v, str) else v for k, v in l.items()}
                 for l in links]
    write_excel(excel_path, results, log_df, quality_before, quality_after, df,
                labels, overview, link_rows)
    pptx_done = write_pptx(out / "presentation.pptx", results, charts, log_df,
                           quality_before, len(tables_raw[base]))

    print("=" * 60)
    print("PIPELINE COMPLETED")
    print("=" * 60)
    print(results["kpis"].to_string(index=False))
    print("-" * 60)
    print(f"Excel report : {excel_path.resolve()}")
    print(f"Charts       : {(out / 'charts').resolve()}")
    if pptx_done:
        print(f"PowerPoint   : {(out / 'presentation.pptx').resolve()}")
    if MODE == "real":
        print("-" * 60)
        print("REAL DATA OUTPUTS: keep these inside the secure environment.")
        print("Do not paste them into external AI tools.")
    print("=" * 60)


if __name__ == "__main__":
    # In real mode, errors are shown as a SAFE report only.
    # See docs/SAFE_ERROR_HANDLING.md.
    safe_run(main, mode=MODE)
