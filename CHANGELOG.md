# Changelog

All notable changes to this project are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-06

First public release.

### Added
- **Step 1 – profiler:** records structure only.
  - Inputs: single files, multi-sheet Excel workbooks and folders of files.
  - Recorded per column: types, format labels, missing/uniqueness bands and data-quality notes.
  - Detects links between tables, rules (multiplication, addition, date order, one value per group), correlation bands, numeric missing-value codes, zero share, decimal places, and rounded typical values and ranges.
  - Recognises special formats: NHS number, ICD-10/OPCS-style codes, Ensembl/RefSeq/UniProt IDs, rsIDs, genomic positions, DNA/protein sequences, TCGA-style barcodes, times and structured ID shapes.
  - Runs a leak check, and writes a private mapping and a private data dictionary.
- **Step 2 – generator:** builds fictional data offline.
  - Tables are built parents first, with linked keys and orphans.
  - Copies rules, correlations, formats, quality problems, missing codes and duplicates.
  - NHS numbers come only from the 999 test range.
  - Adds optional edge cases and produces a validation summary.
- **Step 3 – pipeline:** synthetic and real modes.
  - Metadata-driven cleaning and safe left joins.
  - Analysis tables and columns are chosen from the metadata, so both modes agree.
  - Produces KPIs, charts, an Excel report and a PowerPoint, with optional small-number suppression.
- **Step 4 – safe diagnosis:** compares real data with the metadata, including link and rule checks, and reports aliases and ranges only.
- **`safe_errors.py`:** private full error logs and sanitised, leak-checked error reports, for scripts and Jupyter.
- **R helpers and example R pipeline:** multi-table loading, aliases, cleaning, joins and safe errors.
- **Fictional demo data,** with a script that recreates it exactly.
- **Automated tests:** 11 pytest tests, and a GitHub Actions workflow.
- **Documentation:** README, safe error handling guide, validation record.
