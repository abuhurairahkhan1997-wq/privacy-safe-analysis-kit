# ============================================================
# STEP 4 - SAFE DIAGNOSIS  (Privacy-Safe Analysis Kit v1.0.0)
# Use when the real data fails but the synthetic data works.
# ------------------------------------------------------------
# Compares the real data with what metadata.json says it should look
# like, and reports ONLY aliases, labels and broad percentage ranges.
# No values and no real table or column names.
#
# Typical causes it finds:
#   - a new extract with different date or number formats
#   - rare odd values ("TBC", "#VALUE!") the profiler sampled past
#   - new placeholder words, new/missing columns, sheets or tables
#   - more orphan keys between tables, rules broken more often
#
# Output: outputs_real/SAFE_diagnosis.txt
# Run it inside the secure environment, read it yourself first, and
# share it only with an approved AI tool.
# ============================================================

import json
import re
from pathlib import Path

import pandas as pd

from kit_common import (
    PLACEHOLDERS, TRUE_TEXT, FALSE_TEXT, BAND_ORDER, percentage_band,
    load_tables, load_mapping, real_tables_to_aliases,
    date_format_from_hint, parse_number_text, to_numbers, to_dates,
)

# ============================================================
# 1. CONFIGURATION
# ============================================================

REAL_DATA_PATH = "example_data/demo_dataset.csv"   # change to your real data
SHEETS = None                                      # Excel only
METADATA_PATH = "profiler_output/metadata.json"
MAPPING_PATH = "profiler_output/PRIVATE_column_mapping.json"
OUTPUT_PATH = "outputs_real/SAFE_diagnosis.txt"

# ============================================================
# 2. HELPERS
# ============================================================

def band(share):
    return percentage_band(share * 100)


def text_values(series):
    s = series.dropna().astype(str).str.strip()
    return s[(s != "") & ~s.str.lower().isin(PLACEHOLDERS)]


def worse(now, then, steps=2):
    return (now in BAND_ORDER and then in BAND_ORDER
            and BAND_ORDER.index(now) - BAND_ORDER.index(then) >= steps)

# ============================================================
# 3. LOAD
# ============================================================

meta = json.loads(Path(METADATA_PATH).read_text(encoding="utf-8"))
if "tables" not in meta:
    meta = {"tables": [dict(meta, table="table_01")], "relationships": []}
mapping = load_mapping(MAPPING_PATH)
real_tables = load_tables(REAL_DATA_PATH, SHEETS)
tables, problems = real_tables_to_aliases(real_tables, mapping)

findings = []          # (where, problem, suggestion)
for problem in problems:
    findings.append(("dataset", problem,
                     "The layout changed. Re-run steps 1 and 2 on this data."))

# ============================================================
# 4. COLUMN CHECKS
# ============================================================

for table in meta["tables"]:
    t = table["table"]
    if t not in tables:
        continue
    df = tables[t]
    if isinstance(table.get("number_of_rows"), int) and len(df) != table["number_of_rows"]:
        findings.append((t, "Row count differs from the profiled data",
                         "You may be using a newer extract. Re-run steps 1 and 2."))

    for col in table["columns"]:
        alias = col["column"]
        if alias not in df.columns:
            continue
        s = df[alias]
        ftype = col.get("field_type", "")
        hint = col.get("format_hint") or ""

        expected_numeric = col.get("storage_dtype", "").startswith(("int", "float", "Int"))
        now_numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        if expected_numeric and not now_numeric:
            bad = pd.to_numeric(text_values(s), errors="coerce").isna().mean()
            findings.append((alias, f"Expected numbers but now read as text; about "
                             f"{band(bad)} of values are not numeric",
                             "Add handling for non-numeric entries, or check the export."))

        now_missing = band(s.isna().mean()) if len(s) else "0%"
        then_missing = col.get("missing_percentage_band", "0%")
        if worse(now_missing, then_missing) or worse(then_missing, now_missing):
            findings.append((alias, f"Missing values changed from {then_missing} "
                             f"to {now_missing}",
                             "Check missing-value handling for this column."))

        values = text_values(s)
        if len(values) == 0:
            continue

        raw_lower = s.dropna().astype(str).str.strip().str.lower()
        if raw_lower.isin(PLACEHOLDERS).any() and \
                "placeholders" not in " ".join(col.get("data_quality_notes", [])):
            findings.append((alias, "Contains placeholder text (e.g. 'N/A', "
                             "'unknown') not seen when profiled",
                             "Re-run steps 1 and 2 so synthetic data includes them."))

        if ftype == "Date stored as text":
            fmt = date_format_from_hint(hint)
            parsed = pd.to_datetime(values, format=fmt, errors="coerce") if fmt else \
                pd.to_datetime(values, errors="coerce", format="mixed", dayfirst=True)
            bad = parsed.isna().mean()
            if bad > 0:
                detail = []
                for label, pattern in (("ISO dates (YYYY-MM-DD)", r"^\d{4}-\d{2}-\d{2}"),
                                       ("2-digit years", r"^\d{1,2}/\d{1,2}/\d{2}$"),
                                       ("text such as 'TBC'", r"^[A-Za-z]")):
                    share = values.str.match(pattern).mean()
                    if share:
                        detail.append(f"{label} {band(share)}")
                findings.append((alias, f"{band(bad)} of dates do not match {hint}"
                                 + (f" ({'; '.join(detail)})" if detail else ""),
                                 "Handle a second date format or invalid dates "
                                 "(errors='coerce'), then re-run steps 1-2 to test."))

        elif ftype == "Numeric stored as text":
            bad = parse_number_text(values, "European" in hint).isna().mean()
            if bad > 0:
                detail = []
                for label, test in (("Excel errors like '#VALUE!'", values.str.startswith("#")),
                                    ("European style 1.234,50",
                                     values.str.match(r"^\d{1,3}(\.\d{3})+,\d+$")),
                                    ("numbers mixed with words",
                                     values.str.contains(r"[A-Za-z]"))):
                    if test.mean():
                        detail.append(f"{label} {band(test.mean())}")
                findings.append((alias, f"{band(bad)} of values cannot be read as numbers"
                                 + (f" ({'; '.join(detail)})" if detail else ""),
                                 "Add cleaning for these patterns; re-run steps 1-2."))

        elif ftype == "Boolean stored as text":
            unknown = ~values.str.lower().isin(TRUE_TEXT | FALSE_TEXT)
            if unknown.any():
                findings.append((alias, f"{band(unknown.mean())} of values are not "
                                 "recognised Yes/No values",
                                 "Decide how to treat them (missing or a third group)."))

        elif ftype == "Categorical text":
            then_band = col.get("distinct_value_band", "")
            digits = re.sub(r"[^\d]", "", then_band.split("-")[-1])
            if digits and not then_band.startswith("More") and values.nunique() > int(digits):
                findings.append((alias, "More distinct categories than when profiled "
                                 f"(was {then_band})",
                                 "New categories appeared; avoid hard-coding category lists."))
            if values.str.contains(r"[^\x00-\x7F]").any():
                findings.append((alias, "Contains accented or special characters",
                                 "Use UTF-8 when reading/writing; avoid ASCII-only rules."))

        if values.str.len().max() > 255:
            findings.append((alias, "Some text values are longer than 255 characters",
                             "Check Excel exports and database column limits."))

    # ========================================================
    # 5. RULE CHECKS (e.g. total = quantity x price)
    # ========================================================
    info = {c["column"]: c for c in table["columns"]}
    for rule in table.get("rules", []):
        cols = rule.get("inputs", []) + [rule.get(k) for k in ("result", "earlier",
                                                                 "later", "from", "to")]
        if any(c and c not in df.columns for c in cols):
            continue
        if rule["type"] in ("multiplication", "addition"):
            nums = [to_numbers(df[c], info[c]["field_type"], info[c].get("format_hint"))
                    for c in rule["inputs"] + [rule["result"]]]
            if any(n is None for n in nums):
                continue
            calc = nums[0] * nums[1] if rule["type"] == "multiplication" else nums[0] + nums[1]
            both = nums[0].notna() & nums[1].notna() & nums[2].notna()
            broken = 1 - ((calc - nums[2]).abs()[both] <=
                          0.01 * nums[2].abs()[both] + 0.011).mean()
            then = rule.get("rows_breaking_rule_band", "0%")
        elif rule["type"] == "date_order":
            e = to_dates(df[rule["earlier"]], info[rule["earlier"]]["field_type"],
                         info[rule["earlier"]].get("format_hint"))
            l = to_dates(df[rule["later"]], info[rule["later"]]["field_type"],
                         info[rule["later"]].get("format_hint"))
            both = e.notna() & l.notna()
            broken = (l[both] < e[both]).mean()
            then = rule.get("rows_breaking_rule_band", "0%")
        else:
            pair = df[[rule["from"], rule["to"]]].dropna().astype(str)
            broken = (pair.groupby(rule["from"])[rule["to"]].nunique() > 1).mean()
            then = rule.get("groups_breaking_rule_band", "0%")
        if worse(band(broken), then, steps=1):
            findings.append((t, f"Rule broken more often than profiled: {rule['rule']} "
                             f"(was {then}, now {band(broken)})",
                             "Check the calculation/column meaning; flag or fix "
                             "rule-breaking rows in the pipeline."))

# ============================================================
# 6. LINK CHECKS BETWEEN TABLES
# ============================================================

def key_text(series):
    s = series.dropna()
    if pd.api.types.is_float_dtype(s) and (s % 1 == 0).all():
        s = s.astype("int64")
    return s.astype(str).str.strip()


for rel in meta.get("relationships", []):
    c_t, c_c = rel["child_table"], rel["child_column"]
    p_t, p_c = rel["parent_table"], rel["parent_column"]
    if c_t not in tables or p_t not in tables or \
            c_c not in tables[c_t] or p_c not in tables[p_t]:
        continue
    child = key_text(tables[c_t][c_c])
    parent = key_text(tables[p_t][p_c])
    orphans = band(1 - child.isin(set(parent)).mean()) if len(child) else "0%"
    then = rel.get("orphan_percentage_band", "0%")
    if worse(orphans, then, steps=1):
        findings.append((f"{c_t}.{c_c}", f"More keys with no match in {p_t} than "
                         f"profiled (was {then}, now {orphans})",
                         "Check for new or deleted records; the join keeps these "
                         "rows with empty linked columns."))
    if parent.duplicated().any():
        findings.append((f"{p_t}.{p_c}", "Key column now has duplicate values",
                         "Remove duplicate keys before joining (the pipeline does this)."))
    if pd.api.types.is_numeric_dtype(tables[c_t][c_c]) != \
            pd.api.types.is_numeric_dtype(tables[p_t][p_c]):
        findings.append((f"{c_t}.{c_c}", f"Key type differs from {p_t}.{p_c} "
                         "(number vs text)",
                         "Convert both keys to text before joining (the pipeline does this)."))

# ============================================================
# 7. WRITE THE SAFE REPORT
# ============================================================

n_columns = sum(len(t["columns"]) for t in meta["tables"])
lines = ["SAFE DIAGNOSIS (aliases and ranges only - no real values or names)",
         f"Tables checked: {len(meta['tables'])} | Columns checked: {n_columns}", ""]
if findings:
    for i, (where, problem, fix) in enumerate(findings, start=1):
        lines += [f"{i}. [{where}] {problem}", f"   Suggestion: {fix}", ""]
else:
    lines += ["No differences found between the real data and the metadata.",
              "The error is probably in the pipeline logic. Reproduce it on",
              "the synthetic data, or describe it in your own words.", ""]
report = "\n".join(lines)

# Leak check on the parts that vary (locations and problems); the
# suggestions are fixed text written in this script.
report_lower = "\n".join(f"{w} {p}" for w, p, _ in findings).lower()
COMMON_WORDS = {"data", "real", "table", "sheet", "sheet1", "dataset", "report"}


def appears(name):
    name = str(name).strip().lower()
    return (len(name) >= 3 and name not in COMMON_WORDS and
            re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", report_lower))


leaks = [c["name"] for c in mapping["columns"].values() if appears(c["name"])]
leaks += [t for t in mapping["tables"].values() if appears(t)]
for df in tables.values():
    for column in df.columns:
        for value in text_values(df[column]).str.lower().unique()[:2000]:
            if re.fullmatch(r"#[a-z/0!?]+", value):     # generic Excel errors
                continue
            if len(value) >= 4 and re.search(
                    rf"(?<![a-z0-9]){re.escape(value)}(?![a-z0-9])", report_lower):
                leaks.append("value")
                break

Path(OUTPUT_PATH).parent.mkdir(parents=True, exist_ok=True)
Path(OUTPUT_PATH).write_text(report, encoding="utf-8")

print(report)
print("-" * 60)
print(f"Saved: {Path(OUTPUT_PATH).resolve()}")
if leaks:
    print("WARNING: possible real data in the report. Do NOT share it.")
else:
    print("Leak check passed. Read it yourself before sharing, and only "
          "with an approved AI tool.")
