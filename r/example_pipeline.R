# ============================================================
# EXAMPLE R PIPELINE (same idea as step3_analysis_pipeline.py)
# ------------------------------------------------------------
# Run from the project folder:  Rscript r/example_pipeline.R
# Develop with MODE <- "synthetic"; switch to "real" only inside
# the secure environment. Works with one table or several linked
# tables (multi-sheet Excel or a folder of files).
# ============================================================

source("r/privacy_helpers.R")

MODE <- "synthetic"                               # "synthetic" or "real"
REAL_PATH <- "example_data/demo_dataset.csv"      # file, workbook or folder

# Analysis choices as aliases (see metadata.json). NULL = automatic.
ANALYSIS_TABLE <- NULL   # e.g. "table_01"
MEASURE <- NULL          # e.g. "column_008"
GROUP <- NULL            # e.g. "column_009"
DATE <- NULL             # e.g. "column_004"

run_pipeline <- function() {
  meta <- load_metadata()
  tables <- load_for_mode(MODE, REAL_PATH)
  rows_in <- sapply(tables, nrow)

  # Clean every table using its own metadata.
  for (t in meta$tables) {
    if (!is.null(tables[[t$table]])) {
      tables[[t$table]] <- clean_with_metadata(tables[[t$table]], t$columns)
    }
  }

  # Join linked tables (e.g. orders + customers + products).
  combined <- join_linked_tables(tables, meta, ANALYSIS_TABLE)
  df <- combined$data

  # Automatic choices from metadata only, so synthetic and real runs
  # always pick the SAME columns.
  # The analysis table's own columns come first, then linked tables.
  ordered <- meta$tables[order(sapply(meta$tables, function(t) t$table != combined$base))]
  cols <- Filter(function(m) m$column %in% names(df),
                 do.call(c, lapply(ordered, `[[`, "columns")))
  get <- function(m, key, default = "") if (is.null(m[[key]])) default else m[[key]]
  # Sensitive columns (e.g. date of birth) are never chosen automatically.
  cols <- Filter(function(m) !grepl("sensitive|credential", get(m, "name_based_hint"),
                                    ignore.case = TRUE), cols)
  base_cols <- sapply(ordered[[1]]$columns, `[[`, "column")
  if (is.null(DATE)) {
    dates <- Filter(function(m) m$field_type %in% c("Date stored as text",
                                                    "Date or datetime"), cols)
    DATE <- if (length(dates)) dates[[1]]$column else NA
  }
  if (is.null(MEASURE)) {
    nums <- Filter(function(m) m$field_type %in% c("Integer", "Decimal numeric",
                                                   "Numeric stored as text") &&
                     !grepl("Identifier", get(m, "name_based_hint")) &&
                     !(isTRUE(m$all_non_null_values_unique) && isTRUE(m$whole_numbers_only)) &&
                     !(get(m, "distinct_value_band") %in% c("1", "2-10")), cols)
    key <- sapply(nums, function(m) (!(m$column %in% base_cols)) * 1e6 +
                    (!grepl("Monetary", get(m, "name_based_hint"))) * 1000 +
                    as.numeric(get(m, "size_rank_among_numeric_columns", 99)))
    MEASURE <- if (length(nums)) nums[[order(key)[1]]]$column else NA
  }
  if (is.null(GROUP)) {
    personal <- "Sensitive|credential|Name-like|Email|Telephone|Identifier"
    cats <- Filter(function(m) m$field_type == "Categorical text" &&
                     get(m, "distinct_value_band") %in% c("2-10", "11-50") &&
                     !grepl(personal, get(m, "name_based_hint")), cols)
    rank <- sapply(cats, function(m) (!(m$column %in% base_cols)) * 10 +
                     if (m$distinct_value_band == "2-10") 0 else 1)
    GROUP <- if (length(cats)) cats[[order(rank)[1]]]$column else NA
  }
  has <- function(x) !is.null(x) && !is.na(x) && x %in% names(df)

  labels <- if (MODE == "real") real_labels(load_mapping()) else NULL
  label <- function(alias) if (is.null(labels) || !(alias %in% names(labels))) alias
                           else unname(labels[alias])

  out_dir <- paste0("outputs_", MODE, "_r")
  dir.create(out_dir, showWarnings = FALSE)

  kpis <- data.frame(
    KPI = c("Rows received (analysis table)", "Rows after cleaning", "Tables combined"),
    Value = c(format(rows_in[[combined$base]], big.mark = ","),
              format(nrow(df), big.mark = ","),
              paste(length(combined$joined), "of", length(tables))))
  if (has(MEASURE)) {
    kpis <- rbind(kpis, data.frame(
      KPI = c(paste("Total", label(MEASURE)), paste("Average", label(MEASURE))),
      Value = c(format(round(sum(df[[MEASURE]], na.rm = TRUE), 2), big.mark = ",", nsmall = 2),
                format(round(mean(df[[MEASURE]], na.rm = TRUE), 2), big.mark = ",", nsmall = 2))))
  }
  write.csv(kpis, file.path(out_dir, "kpis.csv"), row.names = FALSE)

  if (has(GROUP)) {
    value <- if (has(MEASURE)) df[[MEASURE]] else rep(1, nrow(df))
    by_group <- aggregate(value, by = list(group = df[[GROUP]]),
                          FUN = function(v) sum(v, na.rm = TRUE))
    names(by_group) <- c(label(GROUP), if (has(MEASURE)) paste("Total", label(MEASURE)) else "Rows")
    by_group <- by_group[order(-by_group[[2]]), ]
    write.csv(by_group, file.path(out_dir, "by_group.csv"), row.names = FALSE)
  }
  if (!is.null(combined$checks)) {
    checks <- combined$checks
    if (!is.null(labels)) {
      checks$from <- sapply(strsplit(checks$from, ".", fixed = TRUE), function(p) label(p[2]))
      checks$to <- sapply(strsplit(checks$to, ".", fixed = TRUE), function(p) label(p[2]))
    }
    write.csv(checks, file.path(out_dir, "link_checks.csv"), row.names = FALSE)
  }

  if (requireNamespace("ggplot2", quietly = TRUE) && has(DATE) && has(MEASURE) &&
      inherits(df[[DATE]], c("Date", "POSIXct"))) {
    library(ggplot2)
    monthly <- aggregate(df[[MEASURE]],
                         by = list(month = format(df[[DATE]], "%Y-%m")),
                         FUN = function(v) sum(v, na.rm = TRUE))
    chart <- ggplot(monthly, aes(month, x, group = 1)) +
      geom_line(colour = "#257de0", linewidth = 1) +
      labs(title = paste("Total", label(MEASURE), "per month"), x = NULL, y = NULL) +
      theme_minimal(base_size = 11) +
      theme(axis.text.x = element_text(angle = 45, hjust = 1),
            panel.grid.minor = element_blank())
    ggsave(file.path(out_dir, "monthly_trend.png"), chart, width = 10, height = 5, dpi = 150)
  }

  cat("Pipeline finished (", MODE, " mode). Outputs in ", out_dir, "\n", sep = "")
  print(kpis, row.names = FALSE)
  if (MODE == "real") cat("REAL DATA OUTPUTS: keep inside the secure environment.\n")
}

# Real mode: errors are shown as a SAFE report only.
run_safely(run_pipeline(), MODE)
