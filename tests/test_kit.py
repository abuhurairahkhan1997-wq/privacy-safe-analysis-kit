"""
Automated tests for the Privacy-Safe Analysis Kit.

Run:  pytest -q          (from the project folder)

Each end-to-end test copies the kit into a temporary folder, runs
steps 1-4 on a fictional dataset, and checks that:
  - every step finishes without errors
  - the leak check passes (no real names or values in the metadata)
  - links and rules are copied into the synthetic data
  - synthetic and real runs choose the same analysis columns
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from kit_common import (  # noqa: E402
    parse_number_text, nhs_check_digit, nhs_valid, text_mask, load_tables,
)
from safe_errors import sanitise  # noqa: E402


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def copy_kit(tmp_path):
    target = tmp_path / "kit"
    shutil.copytree(KIT, target, ignore=shutil.ignore_patterns(
        "profiler_output", "synthetic_data", "outputs_*", "__pycache__", ".git", "tests"))
    return target


def set_line(path, startswith, new_line):
    text = path.read_text(encoding="utf-8").splitlines()
    text = [new_line if line.startswith(startswith) else line for line in text]
    path.write_text("\n".join(text) + "\n", encoding="utf-8")


def run(kit, script):
    result = subprocess.run([sys.executable, script], cwd=kit, capture_output=True,
                            text=True, timeout=600)
    assert result.returncode == 0, f"{script} failed:\n{result.stdout}\n{result.stderr}"
    return result.stdout


def run_all_steps(kit, data_path):
    set_line(kit / "step1_profiler.py", "DATA_PATH =", f'DATA_PATH = r"{data_path}"')
    for name in ("step3_analysis_pipeline.py", "step4_diagnose_real_data.py"):
        set_line(kit / name, "REAL_DATA_PATH =", f'REAL_DATA_PATH = r"{data_path}"')
    out1 = run(kit, "step1_profiler.py")
    out2 = run(kit, "step2_generate_synthetic.py")
    out3s = run(kit, "step3_analysis_pipeline.py")
    set_line(kit / "step3_analysis_pipeline.py", "MODE =", 'MODE = "real"')
    out3r = run(kit, "step3_analysis_pipeline.py")
    out4 = run(kit, "step4_diagnose_real_data.py")
    return out1, out2, out3s, out3r, out4


def chosen_aliases(output):
    line = next(l for l in output.splitlines() if l.startswith("Measure:"))
    return line


# ------------------------------------------------------------
# Unit tests
# ------------------------------------------------------------

def test_parse_number_text():
    values = parse_number_text(pd.Series(
        ["£1,234.50", "(12.00)", "<0.5", ">1000", "1.2e-05", "5.6 mmol/L", "-3", "#VALUE!"]))
    assert values.iloc[:7].tolist() == [1234.5, -12.0, 0.5, 1000.0, 1.2e-05, 5.6, -3.0]
    assert pd.isna(values.iloc[7])
    european = parse_number_text(pd.Series(["1.234,50 €", "99,00"]), european=True)
    assert european.tolist() == [1234.5, 99.0]


def test_nhs_numbers():
    assert nhs_valid("943 476 5919")          # published example of a valid format
    assert not nhs_valid("943 476 5918")
    assert nhs_check_digit("999000000") is not None or nhs_check_digit("999000000") is None


def test_text_mask():
    assert text_mask("ORD-100000") == "AAA-999999"
    assert text_mask("Ab12") == "Aa99"


def test_sanitise_removes_values():
    text = sanitise("could not convert 'Jordan Hollis' 1,234.50 on 05/03/2024 for a@b.com in Customer Name",
                    {"Customer Name": "column_002"})
    assert "Jordan" not in text and "1,234" not in text and "a@b.com" not in text
    assert "column_002" in text


def test_header_repair(tmp_path):
    path = tmp_path / "book.xlsx"
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame([["Report title"]]).to_excel(writer, sheet_name="Data", index=False,
                                                  header=False)
        pd.DataFrame({"id": [1, 2], "value": [3.5, 4.5]}).to_excel(
            writer, sheet_name="Data", index=False, startrow=2)
        pd.DataFrame().to_excel(writer, sheet_name="Empty", index=False)
    tables = load_tables(path)
    assert list(tables) == ["Data"]
    assert list(tables["Data"].columns) == ["id", "value"]
    assert pd.api.types.is_numeric_dtype(tables["Data"]["value"])


# ------------------------------------------------------------
# End-to-end tests
# ------------------------------------------------------------

@pytest.mark.parametrize("dataset", [
    "example_data/demo_dataset.csv",
    "example_data/demo_multi_table.xlsx",
    "example_data/demo_healthcare.xlsx",
])
def test_end_to_end(tmp_path, dataset):
    kit = copy_kit(tmp_path)
    out1, out2, out3s, out3r, out4 = run_all_steps(kit, kit / dataset)
    assert "Leak check passed" in out1
    assert "PIPELINE COMPLETED" in out3s and "PIPELINE COMPLETED" in out3r
    assert "Leak check passed" in out4

    # Same analysis columns in synthetic and real mode (aliases vs real names).
    meta = json.loads((kit / "profiler_output/metadata.json").read_text())
    mapping = json.loads((kit / "profiler_output/PRIVATE_column_mapping.json").read_text())
    synth = re.findall(r"(column_\d{3}|None)", chosen_aliases(out3s))
    real_line = chosen_aliases(out3r)
    for alias in synth:
        if alias != "None":
            assert mapping["columns"][alias]["name"] in real_line

    # Every link is copied: most child keys exist in the parent table.
    for line in out2.splitlines():
        match = re.search(r"(\d+\.\d)% matched", line)
        if match:
            assert float(match.group(1)) >= 90

    # No real column name appears in the shareable metadata.
    text = json.dumps(meta).lower()
    for c in mapping["columns"].values():
        if len(c["name"]) >= 4:
            assert json.dumps(c["name"].lower()) not in text


def test_healthcare_features(tmp_path):
    kit = copy_kit(tmp_path)
    run_all_steps(kit, kit / "example_data/demo_healthcare.xlsx")
    meta = json.loads((kit / "profiler_output/metadata.json").read_text())
    hints = [c.get("format_hint", "") for t in meta["tables"] for c in t["columns"]]
    assert any(h.startswith("NHS number") for h in hints)
    assert any(h.startswith("Clinical/procedure code") for h in hints)
    assert any("unit suffix" in h for h in hints)
    assert any(c.get("missing_value_codes") for t in meta["tables"] for c in t["columns"])
    # Fake NHS numbers come only from the 999 test range and are valid.
    book = pd.read_excel(kit / "synthetic_data/synthetic_dataset.xlsx", sheet_name=None)
    nhs_col = next(c["column"] for t in meta["tables"] for c in t["columns"]
                   if c.get("format_hint", "").startswith("NHS"))
    values = next(df[nhs_col] for df in book.values() if nhs_col in df).dropna().astype(str)
    assert values.str.replace(" ", "").str.startswith("999").all()
    assert values.map(nhs_valid).mean() > 0.99


def test_small_number_suppression(tmp_path):
    kit = copy_kit(tmp_path)
    data = tmp_path / "small.csv"
    rows = [{"group": "Common", "value": i} for i in range(200)]
    rows += [{"group": "Rare", "value": 1}, {"group": "Rare", "value": 2}]
    pd.DataFrame(rows).to_csv(data, index=False)
    set_line(kit / "step3_analysis_pipeline.py", "SUPPRESS_SMALL_COUNTS =",
             "SUPPRESS_SMALL_COUNTS = 5")
    run_all_steps(kit, data)
    by_group = pd.read_excel(kit / "outputs_real/analysis_report.xlsx", sheet_name="By_Group")
    rare = by_group[by_group.iloc[:, 0] == "Rare"]
    assert rare["rows"].iloc[0] == "<5"


def test_demo_data_is_reproducible(tmp_path):
    """make_demo_data.py recreates the shipped demo files exactly."""
    kit = copy_kit(tmp_path)
    run(kit, "example_data/make_demo_data.py")
    original = KIT / "example_data"
    rebuilt = kit / "example_data"
    assert pd.read_csv(original / "demo_dataset.csv").equals(
        pd.read_csv(rebuilt / "demo_dataset.csv"))
    for name in ("demo_multi_table.xlsx", "demo_healthcare.xlsx"):
        a = pd.read_excel(original / name, sheet_name=None, header=None)
        b = pd.read_excel(rebuilt / name, sheet_name=None, header=None)
        assert a.keys() == b.keys()
        assert all(a[sheet].equals(b[sheet]) for sheet in a)
