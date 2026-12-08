# ============================================================
# SAFE ERROR HANDLING FOR REAL-DATA RUNS
# ------------------------------------------------------------
# Problem: a normal Python error message can contain real data -
# a column name, a customer name, an amount - so pasting it into
# an AI tool could leak confidential information.
#
# What this module does when an error happens in real mode:
#   1. Saves the FULL error to a PRIVATE log file (never share).
#   2. Builds a SAFE report: real column names -> aliases, and any
#      quoted text, numbers, dates and emails -> placeholders.
#   3. Checks the safe report against the real data's own values
#      and column names, and warns if anything slipped through.
#   4. Prints only the safe report on screen.
# In synthetic mode the normal full error is shown (it is fake data).
#
# Use in a script:
#     from safe_errors import safe_run, register_real_data
#     safe_run(main, mode=MODE)
#
# Use in Jupyter (wrap each real-data cell):
#     from safe_errors import guard
#     with guard(mode="real"):
#         ...your code...
# ============================================================

import json
import platform
import re
import sys
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DEFAULT_MAPPING_PATH = "profiler_output/PRIVATE_column_mapping.json"
DEFAULT_LOG_DIR = "outputs_real"

_known_values = set()


def register_real_data(df, max_values=200_000):
    """Remember the real data's text values so the leak check can
    look for them. Call once after loading real data. Stays in memory
    only; nothing is written."""
    for column in df.columns:
        series = df[column].dropna()
        for value in series.astype(str).str.strip().unique():
            # Text values only: numbers are redacted by sanitise() anyway.
            if len(value) >= 3 and re.search(r"[A-Za-z]", value):
                _known_values.add(value.lower())
            if len(_known_values) >= max_values:
                return


def _load_real_names(mapping_path):
    """real column/table name -> alias (supports both mapping formats)."""
    try:
        mapping = json.loads(Path(mapping_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if "columns" in mapping:
        names = {c["name"]: alias for alias, c in mapping["columns"].items()}
        names.update({str(real): alias for alias, real in mapping["tables"].items()
                      if str(real) != alias})
        return names
    return {real: alias for alias, real in mapping.items()}


def sanitise(text, real_to_alias):
    """Remove anything that could be real data from an error text."""
    # 1. Real column names -> aliases (longest first).
    for real in sorted(real_to_alias, key=len, reverse=True):
        if len(real) >= 2:
            text = re.sub(re.escape(real), real_to_alias[real], text,
                          flags=re.IGNORECASE)

    # 2. Protect harmless parts we want to keep.
    keep = {}

    def protect(match):
        key = f"\x00{chr(0xE000 + len(keep))}\x00"   # no digits inside
        keep[key] = match.group(0)
        return key

    text = re.sub(r"(column_\d{3}|table_\d{2})", protect, text)
    text = re.sub(r"[Ll]ine \d+", protect, text)
    text = re.sub(r"[A-Za-z_]\w*\.py", protect, text)
    text = re.sub(r"(%[a-zA-Z][ /:.\-T,]*)+", protect, text)   # date formats

    # 3. Redact data-like content.
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<EMAIL>", text)
    text = re.sub(r"\d{1,4}[/\-.]\d{1,2}[/\-.]\d{1,4}", "<DATE>", text)
    def redact_quoted(match):
        inner = match.group(0)[1:-1]
        quote = match.group(0)[0]
        if re.fullmatch(r"(\x00[\ue000-\uf8ff]\x00)+", inner):
            return match.group(0)          # an alias such as 'column_004'
        return f"{quote}<TEXT>{quote}"

    text = re.sub(r"'[^'\n]*'", redact_quoted, text)
    text = re.sub(r'"[^"\n]*"', redact_quoted, text)
    text = re.sub(r"[£$€]?-?\d[\d,]*\.?\d*%?", "<NUM>", text)

    for key, original in keep.items():
        text = text.replace(key, original)
    return text


def build_safe_report(error, mapping_path=DEFAULT_MAPPING_PATH):
    real_to_alias = _load_real_names(mapping_path)
    frames = traceback.extract_tb(error.__traceback__)

    lines = [
        "SAFE ERROR REPORT (real names and values removed)",
        f"Error type : {type(error).__name__}",
        f"Message    : {sanitise(str(error), real_to_alias)}",
        "",
        "Where it happened (most recent last):",
    ]
    for frame in frames:
        file_name = Path(frame.filename).name
        path = frame.filename.replace("\\", "/").lower()
        own_code = (file_name.endswith(".py") or "ipython" in path
                    or "ipykernel" in path)
        library = "site-packages" in path or "/lib/python" in path
        # Keep only the user's own code (not libraries or this module).
        if not own_code or library or file_name == "safe_errors.py":
            continue
        code = sanitise((frame.line or "").strip(), real_to_alias)
        lines.append(f"  {file_name}, line {frame.lineno}, in {frame.name}")
        if code:
            lines.append(f"      {code}")
    lines += [
        "",
        f"Python {platform.python_version()}",
    ]
    try:
        import pandas
        lines.append(f"pandas {pandas.__version__}")
    except ImportError:
        pass
    report = "\n".join(lines)

    # Leak check against real names and real values (body only).
    report_lower = "\n".join(lines[:-2]).lower()
    leaks = [real for real in real_to_alias
             if len(real) >= 3 and real.lower() in report_lower]
    leaks += [v for v in _known_values
              if re.search(rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])", report_lower)]
    return report, leaks


def _handle(error, mode, mapping_path, log_dir):
    if mode != "real":
        return False                      # synthetic: show normal error

    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    private_log = log_dir / f"PRIVATE_error_log_{stamp}.txt"
    private_log.write_text("".join(traceback.format_exception(
        type(error), error, error.__traceback__)), encoding="utf-8")

    report, leaks = build_safe_report(error, mapping_path)
    safe_path = log_dir / f"SAFE_error_report_{stamp}.txt"
    safe_path.write_text(report, encoding="utf-8")

    print("=" * 60)
    print("ERROR DURING REAL-DATA RUN")
    print("=" * 60)
    print(report)
    print("-" * 60)
    print(f"Full details (PRIVATE, never share): {private_log.resolve()}")
    print(f"Safe report                        : {safe_path.resolve()}")
    if leaks:
        print("WARNING: the safe report may still contain real data. "
              "Do NOT share it. Describe the problem in your own words.")
    else:
        print("Leak check passed. Read the safe report yourself before "
              "sharing it, and only with an approved AI tool.")
    print("Next: see docs/SAFE_ERROR_HANDLING.md "
          "(try step4_diagnose_real_data.py first).")
    print("=" * 60)
    return True


def safe_run(func, mode, mapping_path=DEFAULT_MAPPING_PATH,
             log_dir=DEFAULT_LOG_DIR):
    """Run func(); in real mode, never print a raw error."""
    try:
        return func()
    except Exception as error:            # noqa: BLE001
        if _handle(error, mode, mapping_path, log_dir):
            sys.exit(1)
        raise


class SafeError(Exception):
    """Raised in notebooks instead of the original error."""


@contextmanager
def guard(mode="real", mapping_path=DEFAULT_MAPPING_PATH,
          log_dir=DEFAULT_LOG_DIR):
    """Jupyter-friendly version of safe_run."""
    try:
        yield
    except Exception as error:            # noqa: BLE001
        if _handle(error, mode, mapping_path, log_dir):
            raise SafeError("Real-data error hidden. See the safe report "
                            "above.") from None
        raise
