# Privacy-Safe Analysis Kit

![tests](https://github.com/Abu1997-Pathan/privacy-safe-analysis-kit/actions/workflows/tests.yml/badge.svg)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![licence](https://img.shields.io/badge/licence-MIT-green)

**Build data analysis pipelines with AI help, without sharing confidential data.**

Many organisations do not allow staff to paste company, patient or research data into external AI tools. This kit lets an analyst:

1. **profile** the real data *locally*, recording only its structure (never its values);
2. **generate** a fictional dataset with the same structure and logic;
3. **develop** a cleaning, analysis and reporting pipeline on the fictional data, with AI help if the organisation allows it;
4. **run the same pipeline** on the real data inside the secure environment;
5. **diagnose** any real-data error safely, without exposing real names or values.

Version 1.0.0 · Python (main) with R helpers · MIT licence

---

## Contents

- [Objectives and applications](#objectives-and-applications)
- [Key features](#key-features)
- [Technologies](#technologies)
- [Methodology](#methodology)
- [Repository structure](#repository-structure)
- [Installation](#installation)
- [Usage](#usage)
- [Example data and provenance](#example-data-and-provenance)
- [Results on the demo data](#results-on-the-demo-data)
- [Privacy rules](#privacy-rules)
- [Healthcare and bioinformatics use](#healthcare-and-bioinformatics-use)
- [Limitations](#limitations)
- [Reproducibility and testing](#reproducibility-and-testing)
- [Author](#author)
- [References](#references)
- [Disclaimer](#disclaimer)
- [Licence](#licence)

---

## Objectives and applications

**Objective:** close the gap between *"I can't share this data"* and *"I need help building the pipeline"*. The synthetic data is designed to behave like the real data, so that a pipeline built on it runs with few or no changes on the real data.

**Typical applications**

- Data analysts in companies that restrict external AI tools
- NHS and healthcare analysts working with patient-level extracts
- Bioinformaticians and researchers with sample-, gene- or variant-level tables
- Teaching, training and portfolio work where real data cannot be shown

---

## Key features

| If your real data has… | The synthetic data has… |
|---|---|
| One CSV/sheet, several sheets, or a folder of files | The same tables |
| Keys linking tables (e.g. `Orders.customer_id` → `Customers.customer_id`) | Child keys drawn from the parent table, with a similar share of unmatched keys, so joins behave the same |
| `total = quantity × price`, `a + b = c`, a date always on/after another, one value per group (product → category) | The same rules, broken only as often as in the real data |
| Formats such as `DD/MM/YYYY`, `£1,234.50`, `1.234,50 €`, `5.6 mmol/L`, `<0.5`, `1.2e-05`, `08:30` | The same formats (when detected) |
| Spaces, mixed capitals, `N/A`/`unknown`, `-999` codes, duplicates, empty rows, rare odd values | The same problems at similar rates |
| IDs shaped like `ORD-100000` | IDs with the same shape (`QZK-482913`), never the real letters |
| Correlated columns, sparse counts, typical ranges | Similar direction/strength, zero share and range (rounded) |
| NHS numbers, ICD-10/OPCS codes, Ensembl/RefSeq IDs, rsIDs, genomic positions, sequences | The same formats with invented values (NHS numbers from the reserved 999 test range) |

**Only what is detected is copied. Nothing is forced:** a single CSV stays a single table, and links and rules appear only if they exist. The one deliberate addition is a small share (`EDGE_CASE_RATE`, default 0.5%) of common problems, such as impossible dates, `#VALUE!` or accented names, to make the pipeline robust. These are never added to key or rule columns.

**Safety features**

- **Leak check:** scans the shareable outputs (metadata, prompt, safe error reports, safe diagnosis) for real names or text values. Real-mode reports in `outputs_real/` contain real data by design and stay private.
- **Safe error reports:** real-mode errors show aliases (`column_004`) and placeholders (`<TEXT>`, `<NUM>`) only. The full error goes to a private log.
- **Safe diagnosis:** step 4 explains how the real data differs from the synthetic data, using aliases and ranges only.
- **Small-number suppression:** real-mode reports can show small counts as `<5`.
- **Git protection:** `.gitignore` blocks data files and outputs from being committed with Git. Note: GitHub's drag-and-drop web upload does **not** apply `.gitignore`, so upload only from a clean copy of the repository.

---

## Technologies

- **Python 3.10+:** pandas, NumPy, Matplotlib, openpyxl, python-pptx, Pillow; xlrd and pyarrow for `.xls` and Parquet; Faker optional
- **R 4.3+ (optional):** jsonlite; readxl, arrow and ggplot2 optional
- **Testing and CI:** pytest, GitHub Actions
- **Outputs:** CSV, Excel workbook, PNG charts, PowerPoint

---

## Methodology

```
Real data (stays in the secure environment)
        │
        ▼
step1_profiler.py ──► metadata.json        structure, links, rules (no values)
        │             PRIVATE_column_mapping.json, PRIVATE_data_dictionary.csv (never share)
        ▼
step2_generate_synthetic.py ──► synthetic_data/   100% fictional
        │
        ▼
Develop the pipeline on synthetic data (aliases only; AI help subject to policy)
        │
        ▼
step3_analysis_pipeline.py  MODE = "real"   (secure environment)
        │                    ──► Excel report, charts, PowerPoint
        └─ error? ─► SAFE report + step4_diagnose_real_data.py ─► re-run steps 1-2
```

1. **Profiling.** Each column gets a type, a format label, missing/uniqueness bands and data-quality notes. Numeric columns also get shape hints such as skew, zero share, decimal places, missing-value codes, and a typical value and range rounded to one significant figure. Links between tables are found by key matching, with name checks for numeric keys. Rules are tested on the real data and kept only if they hold for at least 90–95% of rows. Correlations are Spearman (rank) correlations, exported only as bands.
2. **Generation.** Tables are built parents first. Values are generated per column type and format. Then rules and correlations are applied (correlations through a shared hidden factor per group of related columns), followed by quality problems, missing values and duplicates.
3. **Pipeline.** Data is cleaned using the metadata: placeholders and codes become missing, text numbers and dates are converted, capitalisation variants are merged, and duplicates are removed. Linked tables are left-joined, never multiplying rows. Analysis columns are chosen from the metadata only, so synthetic and real runs pick the same ones. The pipeline then produces KPIs, groups, a monthly trend, charts, an Excel report and a PowerPoint.

---

## Repository structure

```
privacy-safe-analysis-kit/
├── step1_profiler.py             # 1. profile real data locally (structure only)
├── step2_generate_synthetic.py   # 2. build fictional data from metadata.json
├── step3_analysis_pipeline.py    # 3. cleaning, joins, analysis, report, slides
├── step4_diagnose_real_data.py   # 4. safe diagnosis when real data fails
├── kit_common.py                 # shared loading, parsing, formats, mapping
├── safe_errors.py                # hides real data in error messages
├── r/
│   ├── privacy_helpers.R         # R: loading, aliases, cleaning, joins, safe errors
│   └── example_pipeline.R        # R version of the example pipeline
├── example_data/                 # FICTIONAL demo data + the script that makes it
│   ├── make_demo_data.py
│   ├── demo_dataset.csv
│   ├── demo_multi_table.xlsx
│   └── demo_healthcare.xlsx
├── docs/
│   ├── SAFE_ERROR_HANDLING.md    # what to do when the real data fails
│   └── VALIDATION.md             # what was tested, where, and what was not
├── tests/test_kit.py             # automated tests (pytest)
├── .github/workflows/tests.yml   # runs the tests on GitHub
├── requirements.txt
├── .gitignore                    # keeps data and outputs out of Git
├── CHANGELOG.md
├── LICENSE
└── README.md
```

The step scripts are kept in the top folder on purpose. Each is run directly (`python step1_profiler.py`) and its settings are edited at the top of the file, which is the simplest workflow for analysts.

Generated folders (`profiler_output/`, `synthetic_data/`, `outputs_*/`) are created when you run the kit and are excluded from Git.

---

## Installation

```bash
git clone https://github.com/Abu1997-Pathan/privacy-safe-analysis-kit.git
cd privacy-safe-analysis-kit
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

**Windows tip:** if PowerShell blocks `.venv\Scripts\activate`, skip activation and run every command through the environment's Python instead, e.g. `.venv\Scripts\python -m pip install -r requirements.txt` and `.venv\Scripts\python step1_profiler.py`.

Optional:
- `pip install faker` for more realistic fake names
- `pip install pytest` to run the tests
- **R users:** `install.packages(c("jsonlite", "readxl", "ggplot2"))`, plus `"arrow"` for Parquet files

---

## Usage

### Quick start with the demo data (about 5 minutes)

```bash
python step1_profiler.py                 # profiles example_data/demo_dataset.csv
python step2_generate_synthetic.py       # writes synthetic_data/
python step3_analysis_pipeline.py        # pipeline on the synthetic data
```

Then set `MODE = "real"` at the top of `step3_analysis_pipeline.py` and run it again, to see the same pipeline run on the "real" (demo) file. Optionally, run `python step4_diagnose_real_data.py` as well.

To try the other demos, set `DATA_PATH` (step 1) and `REAL_DATA_PATH` (steps 3 and 4) to `example_data/demo_multi_table.xlsx` or `example_data/demo_healthcare.xlsx`.

### With your own data (inside your secure environment)

1. **Step 1:** set `DATA_PATH` in `step1_profiler.py` to your file, workbook or folder. Run it, then **read the links, rules and special formats it prints**.
2. **Step 2:** run `step2_generate_synthetic.py`. Its summary shows whether the links, rules and correlations were copied.
3. **Develop:** build your pipeline with `MODE = "synthetic"`, using aliases only (`table_01`, `column_004`).
4. **Pre-flight check:** run `step4_diagnose_real_data.py`. "No differences found" means the real run is very likely to work.
5. **Real run:** set `MODE = "real"` and `REAL_DATA_PATH`, then run step 3.
6. **If it fails:** follow [docs/SAFE_ERROR_HANDLING.md](docs/SAFE_ERROR_HANDLING.md). Never paste a raw real-data error into an AI tool.

**R:** run steps 1–2 in Python, then `Rscript r/example_pipeline.R` (set `MODE` and `REAL_PATH` at the top).

### Main settings

| File | Setting | Default | Meaning |
|---|---|---|---|
| step 1 | `DATA_PATH` | demo CSV | A file, a multi-sheet workbook, or a folder |
| step 1 | `SHEETS` | `None` | Excel: every sheet, or a list of sheet names |
| step 1 | `SHARE_COLUMN_NAMES` | `False` | Use aliases instead of real names |
| step 1 | `SHARE_EXACT_ROW_COUNT` | `False` | Ranges instead of exact counts |
| step 1 | `SHARE_SHAPE_HINTS` | `True` | Skew, zeros, negatives, outliers, date span, size order |
| step 1 | `SHARE_NUMERIC_MAGNITUDE` | `True` | Typical value/range rounded to one significant figure. `False` = strictest mode, less realistic numbers |
| step 1 | `DETECT_RELATIONSHIPS` / `DETECT_RULES` | `True` | Find links / rules and correlations |
| step 1 | `MANUAL_RELATIONSHIPS` | `[]` | Add missed links: `("Orders", "cust_ref", "Customers", "id")` |
| step 2 | `ROWS_PER_TABLE`, `RANDOM_SEED`, `EDGE_CASE_RATE` | auto, 42, 0.005 | Size, reproducibility, robustness extras |
| step 3 | `MODE` | `"synthetic"` | `"real"` only inside the secure environment |
| step 3 | `ANALYSIS_TABLE`, `MEASURE_COLUMN`, `GROUP_COLUMN`, `DATE_COLUMN` | auto | Override automatic choices (aliases) |
| step 3 | `MISSING_VALUE_CODES` | `[]` | Extra "missing" codes (detected ones are automatic) |
| step 3 | `SUPPRESS_SMALL_COUNTS` | `0` (off) | Show counts below N as `<N` in real outputs (e.g. 5 for health data) |
| step 3 | `EXPORT_CLEAN_DATA` | `False` | Include cleaned rows in the Excel report |

---

## Example data and provenance

All files in `example_data/` are **entirely fictional**. They are generated by `example_data/make_demo_data.py` from fixed random seeds, and running the script recreates them exactly. No real person, customer, patient or company record is involved:

- emails use the reserved `example.com` domain
- NHS numbers come only from the 999 range, which is reserved for testing and never issued to patients (see [References](#references))

| File | Content |
|---|---|
| `demo_dataset.csv` | 1,525 rows of sales orders (1,500 orders + 25 duplicate rows) in one table, with typical data-quality problems |
| `demo_multi_table.xlsx` | Orders → Customers, Products (3 sheets, title row above the header, 2% orphan orders) |
| `demo_healthcare.xlsx` | Patients → Admissions → Labs (NHS test-range numbers, ICD-10-style codes, lab results with units and `<` limits, `-999` codes) |

No external datasets are bundled or needed.

---

## Results on the demo data

These are actual outputs from version 1.0.0 (Python 3.13, pandas 3.0.5). They show that the kit preserves structure; they are not findings about any real population.

| Demo | Detected by step 1 | Copied by step 2 | Step 3 (synthetic vs real) | Step 4 |
|---|---|---|---|---|
| Single table | 1 table, 10 columns; no links or rules (none exist) | – | Same columns chosen in both modes | No differences |
| Multi-table | 3 tables, 2 links, 2 rules (`total = qty × price`, ship date ≥ order date) | Links 97% / 100% matched (target orphans 1–5% / 0%); rules hold for 99% / 100% of rows | Same columns; real run reports 47 orders with no matching customer | No differences |
| Healthcare | 3 tables, 2 links, 1 date rule, 1 correlation (age ~ blood pressure), 4 special formats (NHS number, ICD-10 code, time, lab result with unit) | Links 100% matched; correlation "very strong positive" → 0.80 achieved | Same columns (lab result by test over admission date) | No differences |

The leak check passed on all three, checking 2,062, 2,905 and 4,707 distinct text values respectively.

---

## Privacy rules

**Never share:** the real data; `PRIVATE_column_mapping.json` and `PRIVATE_data_dictionary.csv`; anything in `outputs_real/` or `outputs_real_r/`; raw errors, screenshots or notebook outputs from real-data runs.

**Share with an external AI only with your organisation's approval:** `metadata.json`, `synthetic_dataset_prompt.txt`, the synthetic data. These contain no real values, but they describe the structure of your data.

**Always safe:** general questions ("How do I parse £ amounts in pandas?"), and this kit's code.

Example of a safe question:

```
I have two pandas DataFrames, table_01 (orders) and table_02 (customers).
table_01.column_002 links to table_02.column_010. column_004 holds dates
as DD/MM/YYYY text and column_008 holds amounts like "£1,234.50".
Write a function that ...
```

---

## Healthcare and bioinformatics use

- **Healthcare:** NHS numbers are checked with the Modulus 11 check digit. Columns whose names indicate sensitive data (e.g. date of birth, sex, ethnicity) are flagged and never auto-selected for analysis. The kit also handles ICD-10/OPCS-4 style codes, admission times, lab results with units and detection limits, `-999` codes, and patient → admission → lab links.
- **Bioinformatics:** the kit handles Ensembl/RefSeq/UniProt IDs, rsIDs, genomic positions, DNA/protein sequences, TCGA-style barcodes, sparse count matrices with correlated samples, and scientific-notation p-values.

Good practice:

- **Get approval first.** Pseudonymised data is still personal data under UK GDPR. Get approval from your information governance or data protection team, and follow your organisation's framework (e.g. the Five Safes, Caldicott principles, DSPT). Approval should cover sharing synthetic data or metadata too.
- **Suppress small counts.** Set `SUPPRESS_SMALL_COUNTS` before any real output leaves the secure environment.
- **Keep identifiers inside.** Never put NHS numbers, sample IDs or real sequences in AI prompts.

---

## Limitations

| Situation | Status |
|---|---|
| CSV (any separator/encoding), Excel (multi-sheet, title rows, empty sheets, duplicate headers), folders, Parquet, JSON/JSON-lines | Covered |
| UK/US/European/ISO dates and timestamps; £/€; European decimals; units; `<`/`>` limits; scientific notation | Covered |
| Placeholders, `-999`-style codes, spaces, mixed capitals, mixed types, duplicates | Covered |
| Links, orphan keys, one-to-one tables, products/sums, date order, one-value-per-group | Covered |
| Correlations, sparse counts, realistic ranges | Covered as rounded bands |
| Data larger than memory | **Not covered.** Profile a representative extract |
| Several tables on one sheet; nested JSON | **Not covered.** Split first |
| Other business/clinical logic (discounts, tax, scores, derived ages) | **Not covered.** Test on real data |
| Seasonality, category-specific patterns, survival/longitudinal structure | **Partly.** Structure copied, patterns not |
| Images, FASTQ/BAM/VCF files, free-text notes | **Not covered.** Tabular data only |
| Country-specific IDs other than NHS numbers | Shape copied, not specially validated |

Other things to know:

- **Detection is heuristic.** Always read what step 1 prints, and check `PRIVATE_data_dictionary.csv`.
- **Synthetic data has no real-world meaning.** Draw conclusions only from the real-data run.
- **Testing scope:** all 11 tests pass on Linux (Python 3.10, 3.12, 3.13) and on Windows 11 (Python 3.11.9). macOS has not been tested. See [docs/VALIDATION.md](docs/VALIDATION.md).

---

## Reproducibility and testing

- **Deterministic:** the same metadata with the same `RANDOM_SEED` produces the same synthetic data.
- **Recreatable demo data:** `python example_data/make_demo_data.py`.
- **Version-stamped:** `metadata.json` records the kit version.
- **Tests:**

```bash
pip install pytest
pytest -q
```

The 11 tests cover:
- number parsing, NHS check digits, ID shapes, error sanitising, header repair and exact recreation of the demo data
- full runs of all steps on the three demos, checking for no errors, no leaks, copied links, consistent column choices, valid test-range NHS numbers and small-number suppression

See [docs/VALIDATION.md](docs/VALIDATION.md) for the environments tested and what was not tested.

---

## Author

**Pathan Abu Hurairah Rahman**: MSc Bioinformatics (University of Liverpool), MSc Medical Biotechnology. Data analyst with a life sciences background in healthcare, bioinformatics and data analytics.

- GitHub: [Abu1997-Pathan](https://github.com/Abu1997-Pathan)
- LinkedIn: [pathan-abuhurairah-rahman-1997-khan](https://www.linkedin.com/in/pathan-abuhurairah-rahman-1997-khan)

Issues and pull requests are welcome.

**Acknowledgements:** developed with the help of an AI assistant (Claude, Anthropic) for code generation, review and testing. The design decisions, requirements and testing goals came from the author.

---

## References

1. NHS Data Dictionary, *NHS NUMBER* (10 digits, Modulus 11 check digit). Archived release, May 2024: https://archive.datadictionary.nhs.uk/DD%20Release%20May%202024/attributes/nhs_number.html
2. NHS England Digital, *Synthetic data in live environments* (test NHS numbers starting 999): https://digital.nhs.uk/services/e-referral-service/document-library/synthetic-data-in-live-environments
3. Information Commissioner's Office, *Anonymisation and pseudonymisation guidance* (March 2025): https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/data-sharing/anonymisation/about-this-guidance/
4. UK Government, *The Five Safes Framework*: https://www.gov.uk/data-ethics-guidance/the-five-safes-framework

---

## Disclaimer

This kit reduces privacy risk but does not replace your organisation's data protection policy, approval processes or legal advice. You are responsible for making sure your use of data, and of any AI tool, is authorised and complies with applicable law (for example UK GDPR, EU GDPR or HIPAA).

## Licence

MIT © 2026 Pathan Abu Hurairah Rahman. See [LICENSE](LICENSE).
