# Validation record – version 1.0.0

This page records what was tested before release, where it was tested, and what was **not** tested. All results below come from actual runs. Nothing is estimated.

## 1. Automated tests (`pytest -q`)

11 tests: 5 unit tests, 5 end-to-end tests and 1 reproducibility test.

| Test | What it checks |
|---|---|
| `test_parse_number_text` | `£1,234.50`, `(12.00)`, `<0.5`, `>1000`, `1.2e-05`, `5.6 mmol/L`, `#VALUE!`, European `1.234,50 €` |
| `test_nhs_numbers` | Modulus 11 check digit accepts a valid example and rejects an invalid one |
| `test_text_mask` | ID shapes (`ORD-100000` → `AAA-999999`) |
| `test_sanitise_removes_values` | Error text loses names, amounts, dates and emails, and keeps aliases |
| `test_header_repair` | Title row above the header and empty sheet in Excel |
| `test_end_to_end` ×3 | All steps on each demo: no errors, leak checks pass, links ≥90% matched, same columns chosen in synthetic and real mode, no real column name in the metadata |
| `test_healthcare_features` | NHS number, ICD-10-style code, unit suffix and `-999` codes are detected. Fake NHS numbers all start 999 and are valid |
| `test_small_number_suppression` | A group of 2 rows is reported as `<5` in real mode |
| `test_demo_data_is_reproducible` | `make_demo_data.py` recreates all three demo files exactly |

### Environments where all 11 tests passed

| Python | pandas | NumPy | Other |
|---|---|---|---|
| 3.10.20 | 2.3.3 | 2.2.6 | matplotlib 3.10.9, pyarrow 25.0.1, Pillow 12.3.0 |
| 3.12.3 | 3.1.2 | 2.5.5 | matplotlib 3.11.2, pyarrow 26.0.1, Faker 40.69.0 (optional path) |
| 3.13.18 | 2.2.3 | 2.2.6 | matplotlib 3.9.4, pyarrow 26.0.1 |
| 3.13.18 | 3.0.5 | 2.5.3 | matplotlib 3.11.2, pyarrow 26.0.1 |

All on Linux (x86-64). python-pptx 1.0.2 and openpyxl 3.1.5 throughout.

**Issue found and fixed during validation:** with pandas 2.x, `Series.corr(method="spearman")` needs SciPy, which is not a dependency. Spearman correlation is now calculated as Pearson correlation on ranks, so no SciPy is needed.

## 2. Additional manual test runs (not part of the automated suite)

These were run end to end (steps 1–4 in Python, plus the R example pipeline in both modes) during development, on generated test files that are not included in the repository:

- **Business:** a folder of 3 linked CSV files; two 25,000-row sales datasets supplied by the author; a "new month" workbook with renamed columns, a second date format, broken totals and extra orphan keys (step 4 reported each of these).
- **Healthcare:** a larger fictional hospital workbook (800 patients, 3,000 admissions, 6,000 labs).
- **Bioinformatics:** a 2,000-gene × 40-sample count matrix with a gene annotation table, and a 3,000-row variant table with rsIDs, positions, scientific-notation p-values and sequences.
- **Formats and sizes:**
  - semicolon-separated Windows-1252 CSV with European numbers
  - 3-row CSV
  - 120-column Parquet file
  - JSON-lines file
  - Excel file with duplicate headers and an empty column
  - 300,000-row CSV (13–16 seconds for all steps)

Python and R produced identical totals in the cases compared.

## 3. Windows check

Run by the author on Windows 11 (PowerShell, Python 3.11.9, pandas 3.1.2, NumPy 2.4.6). The dependencies installed from `requirements.txt`, and steps 1–3 completed on the demo data: the leak check passed, the synthetic data was created, and the pipeline completed with an Excel report, charts and PowerPoint. The full automated test suite then passed on Windows as well: **11 passed** (pytest 9.2.0, about 4 minutes).

## 4. Not tested

- **Operating systems:** macOS was not tested.
- **GitHub Actions:** the workflow (`.github/workflows/tests.yml`) was written but not run here. It runs on GitHub after upload.
- **R versions:** R was tested on 4.3.3 only. Parquet in R needs the `arrow` package, which was not installed in testing, so that path reports a clear "install arrow" message instead.
- **Old package versions:** Python versions below 3.10 and pandas versions below 2.2 were not tested.
- **Real company or patient data:** never used. The kit has only been run on fictional or author-supplied practice data.
- **Formal privacy assurance:** the leak check is a safeguard, not a formal guarantee of anonymisation. Metadata may still need approval before it is shared.
