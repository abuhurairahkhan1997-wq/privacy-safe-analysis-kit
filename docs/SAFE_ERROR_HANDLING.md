# What to do when the real data fails

The pipeline works on the synthetic data but fails, or gives odd results, on the real data. This guide shows you how to fix it **without exposing confidential data to an AI tool**.

## Why this matters

Error messages often contain real data. For example:

```
ValueError: could not convert string to float: 'Jordan Hollis'
KeyError: 'Customer Monthly Revenue'
```

If you paste that into an external AI tool, a customer's name or an internal column name has left the company. The same applies to screenshots, notebook outputs such as `df.head()`, variable explorers and log files.

## The golden rule

> **Never copy anything from a real-data run into an AI tool.** That means no raw errors, screenshots, notebook outputs or data samples. Share only the kit's SAFE files, and only with an approved AI tool after reading them yourself.

## Built-in protection

| Situation | What the kit does |
|---|---|
| `step3_analysis_pipeline.py` fails in real mode | Saves the full error to `outputs_real/PRIVATE_error_log_*.txt` and shows only a **SAFE report**, with real column names turned into aliases and values replaced by `<TEXT>`, `<NUM>`, `<DATE>` and `<EMAIL>` |
| Your own Python scripts | `from safe_errors import safe_run` then `safe_run(main, mode=MODE)` |
| Jupyter notebooks | `from safe_errors import guard` then wrap real-data cells in `with guard(mode="real"):` |
| R scripts | `run_safely(your_code(), MODE)` from `r/privacy_helpers.R` |
| Synthetic mode | Normal full errors are shown, because the data is fake |

Each SAFE report runs a **leak check** against the real column names and real text values. If it prints a WARNING, do not share the report.

## Step-by-step: real run fails

### Step 1: Stop and don't copy anything (1 min)
Close the temptation to paste. Read the error on screen only if it is a SAFE report.

### Step 2: Read the private log yourself (5 min)
Open `PRIVATE_error_log_*.txt`. Often the cause is obvious, such as a typo, a missing column or an unexpected value. Fix it yourself if you can.

### Step 3: Run the safe diagnosis (2 min)
```
python step4_diagnose_real_data.py
```
It compares the real data with `metadata.json` and reports only aliases and percentage ranges, for example:
```
1. [column_004] 1-5% of dates do not match DD/MM/YYYY (ISO dates (YYYY-MM-DD) 1-5%)
2. [column_008] 1-5% of values cannot be read as numbers (Excel errors like '#VALUE!' 1-5%)
```
For multi-table data it also checks links (for example, more orders with no matching customer than before) and rules (for example, totals that no longer equal quantity × price).

This tells you **why the synthetic data didn't catch the problem.**

### Step 4: Make the synthetic data catch it (5 min)
Re-run `step1_profiler.py` on the real file, then `step2_generate_synthetic.py`. The new synthetic data now includes the odd values (the `off_format_value_percentage_band` setting). Run the pipeline in synthetic mode. **The same error should now appear on fake data.**

### Step 5: Get help using fake data only (time varies)
Now you can share with AI:
- the error from the **synthetic** run (it is safe), or
- the SAFE report or SAFE diagnosis (approved AI tools only, after reading it), or
- a description in your own words with aliases:
  *"column_004 holds DD/MM/YYYY dates but about 3% are YYYY-MM-DD. How do I parse both in pandas?"*

### Step 6: Fix, test, then run on real data (time varies)
Fix the pipeline, confirm it works on the synthetic data, then run real mode again.

## If you still can't reproduce it

- Write a **tiny fake example** by hand that shows the same problem, using made-up values.
- Ask a colleague who is allowed to see the real data.
- Use your organisation's **approved internal AI tool**, if it has one.
- Describe the *pattern*, never the values: "some amounts contain text", not "the amount says 'refund for J. Smith'".

## Everyday precautions

- Clear notebook outputs before sharing any notebook (*Kernel → Restart & Clear Output*).
- Never commit `outputs_real/`, `profiler_output/` or data files. The `.gitignore` blocks them, but check `git status` before every push.
- Write pipeline code with **aliases only** (`column_004`), never real column names, so the code itself is always shareable.
- Avoid printing real data (`print(df.head())`) in code you might later share.
- Warnings can contain values too. Treat any real-mode output as private.

## If something was shared by mistake

1. Stop. Don't share anything further.
2. Delete the conversation or message if the tool allows it.
3. **Tell your manager or data protection lead straight away.** Organisations may have legal duties to assess and report data incidents quickly, for example within 72 hours under UK GDPR for reportable personal data breaches. Reporting early is always the right thing to do.

## Why the synthetic data may still differ

The synthetic data copies structure, not every individual quirk. The kit narrows the gap in four ways:

1. **Off-format values:** the profiler measures the share of values that break the usual format across the *whole* column, and step 2 copies that share.
2. **Edge cases:** step 2 adds a small share (`EDGE_CASE_RATE`, default 0.5%) of common problems, such as impossible dates, `#VALUE!`, accented text, very long text, extreme numbers and new categories, so your pipeline is robust *before* it sees the real data.
3. **Defensive cleaning:** step 3 converts with `errors="coerce"` and logs every value it could not read, rather than crashing.

4. **Same structure and logic:** step 2 copies links between tables (so joins behave the same) and the rules the profiler detected (totals, date order, one-to-one mappings).

Some differences, such as a new monthly file with a changed layout, can only be found on the real data. That is what step 4 is for.
