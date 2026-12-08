# ============================================================
# R HELPERS FOR THE PRIVACY-SAFE ANALYSIS KIT
# ------------------------------------------------------------
# Use these when you build your pipeline in R instead of Python.
# The SAME R code runs on:
#   - the synthetic data (tables table_01..., columns column_001...)
#   - the real data (real names renamed to aliases first)
# Supports single files, multi-sheet Excel workbooks and folders of
# files, and joins linked tables using metadata.json.
#
# Required: jsonlite
# Optional: readxl (Excel files), arrow (Parquet files)
# ============================================================

library(jsonlite)

PLACEHOLDERS <- c("na", "n/a", "n.a.", "null", "none", "nan", "-", "--",
                  "?", "unknown", "missing", "not available", "tbc", "tbd",
                  "0000-00-00", "#n/a", "")

`%||%` <- function(a, b) if (is.null(a)) b else a

# ------------------------------------------------------------
# Loading: returns a named list of data frames (one per table)
# ------------------------------------------------------------

read_csv_any <- function(path, sep = NULL) {
  first_line <- readLines(path, n = 1, warn = FALSE)
  if (is.null(sep)) {
    counts <- sapply(c(",", ";", "\t", "|"), function(s)
      lengths(regmatches(first_line, gregexpr(s, first_line, fixed = TRUE))))
    sep <- names(which.max(counts))
  }
  # UTF-8 if the text is valid UTF-8, otherwise Windows (cp1252).
  sample_lines <- readLines(path, n = 5000, warn = FALSE, encoding = "UTF-8")
  args <- list(path, sep = sep, check.names = FALSE,
               stringsAsFactors = FALSE, na.strings = c("", "NA"))
  if (all(validUTF8(sample_lines))) args$encoding <- "UTF-8"
  else args$fileEncoding <- "windows-1252"
  df <- do.call(read.csv, args)
  names(df)[1] <- sub("^\\ufeff", "", names(df)[1])
  df
}

# Repair title rows above the header (mostly 'Unnamed'/'...' names).
fix_header <- function(df) {
  bad <- grepl("^(\\.\\.\\.|Unnamed|X\\d*$)", names(df)) | names(df) == ""
  if (ncol(df) > 0 && mean(bad) >= 0.5 && nrow(df) > 0) {
    filled <- rowSums(!is.na(df))
    header_row <- which(filled >= max(filled) * 0.8)[1]
    new_names <- trimws(as.character(unlist(df[header_row, ])))
    df <- df[-seq_len(header_row), , drop = FALSE]
    names(df) <- ifelse(is.na(new_names) | new_names == "",
                        paste0("Unnamed_", seq_along(new_names)), new_names)
    df[] <- lapply(df, function(x) type.convert(as.character(x), as.is = TRUE))
  }
  df <- df[, !(grepl("^Unnamed", names(df)) & colSums(!is.na(df)) == 0), drop = FALSE]
  filled_rows <- which(rowSums(!is.na(df)) > 0)
  if (length(filled_rows)) {
    df <- df[min(filled_rows):max(filled_rows), , drop = FALSE]   # trim edges only
  } else {
    df <- df[0, , drop = FALSE]
  }
  rownames(df) <- NULL
  df
}

read_one_file <- function(path) {
  ext <- tolower(tools::file_ext(path))
  stem <- tools::file_path_sans_ext(basename(path))
  if (ext %in% c("csv", "txt")) return(setNames(list(read_csv_any(path)), stem))
  if (ext == "tsv") return(setNames(list(read_csv_any(path, "\t")), stem))
  need <- function(pkg) if (!requireNamespace(pkg, quietly = TRUE))
    stop("Reading ", ext, " files in R needs the R package named ", pkg,
         ". Install it once with install.packages, package name ", pkg)
  if (ext %in% c("xlsx", "xls", "xlsm")) {
    need("readxl")
    sheets <- readxl::excel_sheets(path)
    return(setNames(lapply(sheets, function(s)
      as.data.frame(readxl::read_excel(path, sheet = s, .name_repair = "minimal"))),
      sheets))
  }
  if (ext == "parquet") {
    need("arrow")
    return(setNames(list(as.data.frame(arrow::read_parquet(path))), stem))
  }
  if (ext == "json") {
    df <- tryCatch(jsonlite::fromJSON(path, flatten = TRUE),
                   error = function(e) jsonlite::stream_in(file(path), verbose = FALSE))  # JSON lines
    return(setNames(list(as.data.frame(df)), stem))
  }
  stop("Unsupported file format: ", ext)
}

# A file, a multi-sheet workbook, or a folder of data files.
read_tables <- function(path) {
  if (!file.exists(path)) stop("Not found: ", path)
  files <- if (dir.exists(path)) {
    list.files(path, pattern = "\\.(csv|txt|tsv|xlsx|xls|xlsm|parquet|json)$",
               full.names = TRUE, ignore.case = TRUE)
  } else path
  tables <- do.call(c, lapply(files, read_one_file))
  tables <- lapply(tables, fix_header)
  tables[sapply(tables, function(d) nrow(d) > 0 && ncol(d) > 0)]
}

# Kept for older scripts: first table only.
read_any <- function(path) read_tables(path)[[1]]

load_metadata <- function(path = "profiler_output/metadata.json") {
  meta <- jsonlite::fromJSON(path, simplifyVector = FALSE)
  if (is.null(meta$tables)) {                 # older single-table metadata
    meta$table <- "table_01"
    meta <- list(tables = list(meta), relationships = list())
  }
  meta
}

# Returns list(tables = c(table_01 = "Orders"), columns = data.frame(alias, table, name))
load_mapping <- function(path = "profiler_output/PRIVATE_column_mapping.json") {
  m <- jsonlite::fromJSON(path, simplifyVector = FALSE)
  if (is.null(m$columns)) {                   # older flat format
    m <- list(tables = list(table_01 = "table_01"),
              columns = lapply(m, function(n) list(table = "table_01", name = n)))
  }
  list(tables = unlist(m$tables),
       columns = data.frame(alias = names(m$columns),
                            table = sapply(m$columns, `[[`, "table"),
                            name = sapply(m$columns, `[[`, "name"),
                            stringsAsFactors = FALSE))
}

# Rename real tables/columns to aliases. Stops (safely) if columns are missing.
to_aliases <- function(real_tables, mapping) {
  out <- list()
  single <- length(mapping$tables) == 1 && length(real_tables) == 1
  for (t in names(mapping$tables)) {
    df <- if (single) real_tables[[1]] else real_tables[[mapping$tables[[t]]]]
    if (is.null(df)) stop(t, ": expected table/sheet not found. Re-run step 1.")
    cols <- mapping$columns[mapping$columns$table == t, ]
    missing <- cols$alias[!(cols$name %in% names(df))]
    if (length(missing)) {
      stop(t, ": expected column(s) missing (", paste(missing, collapse = ", "),
           "). Re-run step 1 on this data.")
    }
    df <- df[, cols$name, drop = FALSE]
    names(df) <- cols$alias
    out[[t]] <- df
  }
  out
}

# alias -> readable real label (table.column only when names repeat).
real_labels <- function(mapping) {
  cols <- mapping$columns
  dup <- duplicated(cols$name) | duplicated(cols$name, fromLast = TRUE)
  labels <- ifelse(dup & length(mapping$tables) > 1,
                   paste0(mapping$tables[cols$table], ".", cols$name), cols$name)
  c(setNames(labels, cols$alias), mapping$tables)
}

# Load data for either mode: a named list of tables with alias columns.
load_for_mode <- function(mode, real_path,
                          mapping_path = "profiler_output/PRIVATE_column_mapping.json") {
  if (mode == "synthetic") {
    book <- "synthetic_data/synthetic_dataset.xlsx"
    tables <- if (file.exists(book)) read_tables(book)
              else list(table_01 = read_any("synthetic_data/synthetic_dataset.csv"))
    return(tables)
  }
  if (mode == "real") return(to_aliases(read_tables(real_path), load_mapping(mapping_path)))
  stop('mode must be "synthetic" or "real"')
}

# Kept for older scripts.
to_real_names <- function(x, mapping) {
  labels <- if (is.list(mapping) && !is.null(mapping$columns)) real_labels(mapping) else mapping
  swap <- function(v) ifelse(v %in% names(labels), labels[v], v)
  if (is.data.frame(x)) { names(x) <- swap(names(x)); return(x) }
  unname(swap(x))
}

# ------------------------------------------------------------
# Join linked tables (LEFT join; rows never multiply)
# ------------------------------------------------------------

key_text <- function(x) {
  if (is.numeric(x) && all(x[!is.na(x)] %% 1 == 0)) x <- format(x, scientific = FALSE, trim = TRUE)
  out <- trimws(as.character(x)); out[is.na(x)] <- NA; out
}

join_linked_tables <- function(tables, meta, base = NULL) {
  rels <- meta$relationships %||% list()
  if (is.null(base)) {
    # Chosen from metadata only, so synthetic and real runs agree.
    children <- unlist(lapply(rels, `[[`, "child_table"))
    parents <- unlist(lapply(rels, `[[`, "parent_table"))
    band_up <- function(b) if (is.numeric(b)) b else
      if (grepl("More", b)) 2e6 else as.numeric(gsub(",", "", sub(".*-", "", b)))
    info <- Filter(function(t) t$table %in% names(tables), meta$tables)
    key <- sapply(info, function(t) (!(t$table %in% children)) * 1e12 +
                    (t$table %in% parents) * 1e11 - band_up(t$number_of_rows))
    base <- info[[order(key, sapply(info, `[[`, "table"))[1]]]$table
  }
  df <- tables[[base]]; joined <- base; frontier <- base; checks <- list()
  while (length(frontier)) {
    current <- frontier[1]; frontier <- frontier[-1]
    for (r in rels) {
      if (r$child_table != current || r$parent_table %in% joined ||
          is.null(tables[[r$parent_table]]) || !(r$child_column %in% names(df))) next
      parent <- tables[[r$parent_table]]
      parent <- parent[!duplicated(parent[[r$parent_column]]), , drop = FALSE]
      df$.key <- key_text(df[[r$child_column]])
      parent$.key <- key_text(parent[[r$parent_column]])
      n_before <- nrow(df)
      df <- merge(df, parent, by = ".key", all.x = TRUE, sort = FALSE)
      df$.key <- NULL
      stopifnot(nrow(df) == n_before)
      unmatched <- sum(is.na(df[[r$parent_column]]) & !is.na(df[[r$child_column]]))
      checks[[length(checks) + 1]] <- data.frame(
        from = paste0(current, ".", r$child_column),
        to = paste0(r$parent_table, ".", r$parent_column),
        rows_without_match = unmatched)
      joined <- c(joined, r$parent_table); frontier <- c(frontier, r$parent_table)
    }
  }
  list(data = df, base = base, joined = joined,
       checks = if (length(checks)) do.call(rbind, checks) else NULL)
}

# ------------------------------------------------------------
# Cleaning helpers driven by metadata.json
# ------------------------------------------------------------

date_format_from_hint <- function(hint) {
  if (is.null(hint)) return(NULL)
  month_first <- grepl("(month first)", hint, fixed = TRUE)
  if (startsWith(hint, "DD/MM/YYYY HH:MM"))
    return(if (month_first) "%m/%d/%Y %H:%M" else "%d/%m/%Y %H:%M")
  if (startsWith(hint, "DD/MM")) return(if (month_first) "%m/%d/%Y" else "%d/%m/%Y")
  if (startsWith(hint, "DD-MM")) return(if (month_first) "%m-%d-%Y" else "%d-%m-%Y")
  if (startsWith(hint, "DD.MM")) return("%d.%m.%Y")
  if (startsWith(hint, "D Mon")) return("%d %b %Y")
  if (startsWith(hint, "Mon D")) return("%b %d, %Y")
  if (startsWith(hint, "YYYYMMDD")) return("%Y%m%d")
  if (startsWith(hint, "%Y-%m-%d")) return("%Y-%m-%d")   # ISO, time part ignored
  if (startsWith(hint, "%")) return(hint)
  NULL
}

parse_number_text <- function(x, european = FALSE) {
  # '1,234.50', '(12.00)', '<0.5', '1.2e-05', '5.6 mmol/L' and, with
  # european = TRUE, '1.234,50'. Non-ASCII currency signs are ignored.
  x <- trimws(as.character(x))
  negative <- grepl("^\\(.*\\)$", x)
  if (european) x <- gsub(",", ".", gsub(".", "", x, fixed = TRUE), fixed = TRUE)
  x <- sub("^(<=|>=|<|>|~)\\s*", "", x)
  x <- gsub("[,()% ]", "", x)
  x <- gsub("^[^0-9.+-]+", "", x)                       # leading currency signs
  pattern <- "^[-+]?[0-9]*\\.?[0-9]+([eE][-+]?[0-9]+)?"
  value <- rep(NA_real_, length(x))
  has <- !is.na(x) & regexpr(pattern, x) > 0
  value[has] <- suppressWarnings(as.numeric(regmatches(x[has], regexpr(pattern, x[has]))))
  ifelse(negative, -abs(value), value)
}

# columns = the metadata column list for this table (table$columns)
clean_with_metadata <- function(df, columns) {
  info <- setNames(columns, sapply(columns, `[[`, "column"))
  df <- df[rowSums(!is.na(df)) > 0, , drop = FALSE]   # drop fully empty rows

  for (col in names(df)) {
    m <- info[[col]]
    if (is.null(m)) next
    ftype <- m$field_type
    hint <- m$format_hint
    x <- df[[col]]

    if (is.character(x)) {
      x <- trimws(x)
      x[tolower(x) %in% PLACEHOLDERS] <- NA
    }

    if (ftype %in% c("Date stored as text", "Date or datetime")) {
      fmt <- date_format_from_hint(hint)
      x <- if (is.null(fmt)) as.Date(x, tryFormats = c("%Y-%m-%d", "%d/%m/%Y"),
                                     optional = TRUE)
           else as.Date(as.character(x), format = fmt)
    } else if (ftype == "Numeric stored as text" &&
               !grepl("leading zeros", hint %||% "")) {
      x <- parse_number_text(x, grepl("European", hint %||% ""))
    } else if (ftype %in% c("Integer", "Decimal numeric")) {
      x <- suppressWarnings(as.numeric(x))
      codes <- unlist(m$missing_value_codes)               # e.g. -999
      if (length(codes)) x[x %in% codes] <- NA
    } else if (ftype == "Boolean stored as text") {
      low <- tolower(x)
      x <- ifelse(low %in% c("y", "yes", "true", "t", "1", "on"), TRUE,
                  ifelse(low %in% c("n", "no", "false", "f", "0", "off"), FALSE, NA))
    } else if (ftype == "Categorical text") {
      # Merge 'north', 'NORTH', 'North' into the most common spelling.
      key <- tolower(x)
      best <- tapply(x, key, function(v) names(sort(table(v), decreasing = TRUE))[1])
      x <- as.character(best[key])
    }
    df[[col]] <- x
  }

  df <- df[, colSums(!is.na(df)) > 0, drop = FALSE]   # drop empty columns
  df[!duplicated(df), , drop = FALSE]                  # drop duplicate rows
}


# ------------------------------------------------------------
# Safe error handling (see docs/SAFE_ERROR_HANDLING.md)
# ------------------------------------------------------------
# In real mode, R error messages can contain real column names or
# values. run_safely() saves the full error to a PRIVATE log and
# shows only a sanitised SAFE report.

sanitise_text <- function(text, mapping = NULL) {
  if (!is.null(mapping)) {
    reals <- unname(mapping)
    order_idx <- order(-nchar(reals))
    for (i in order_idx) {
      if (nchar(reals[i]) >= 2) {
        pattern <- gsub("([][{}()+*^$|\\\\?.])", "\\\\\\1", reals[i])
        text <- gsub(pattern, names(mapping)[i], text, ignore.case = TRUE)
      }
    }
  }
  # Protect aliases and line numbers, using digit-free tokens.
  keep <- character(0)
  protect <- function(txt, pattern) {
    found <- unique(unlist(regmatches(txt, gregexpr(pattern, txt))))
    for (f in found) {
      token <- paste0("@@K", paste(LETTERS[as.integer(strsplit(
        as.character(length(keep) + 1), "")[[1]]) + 1], collapse = ""), "@@")
      keep[token] <<- f
      txt <- gsub(f, token, txt, fixed = TRUE)
    }
    txt
  }
  text <- protect(text, "(column_[0-9]{3}|table_[0-9]{2})")
  text <- gsub("[[:alnum:]._+-]+@[[:alnum:]-]+\\.[[:alnum:].]+", "<EMAIL>", text)
  text <- gsub("[0-9]{1,4}[/.-][0-9]{1,2}[/.-][0-9]{1,4}", "<DATE>", text)
  text <- gsub("'[^'@]*'", "'<TEXT>'", text)
  text <- gsub("\"[^\"@]*\"", "\"<TEXT>\"", text)
  text <- gsub("`[^`@]*`", "`<TEXT>`", text)
  text <- gsub("-?[0-9][0-9,]*\\.?[0-9]*%?", "<NUM>", text)
  for (token in names(keep)) text <- gsub(token, keep[[token]], text, fixed = TRUE)
  text
}

run_safely <- function(expr, mode,
                       mapping_path = "profiler_output/PRIVATE_column_mapping.json",
                       log_dir = "outputs_real_r") {
  if (mode != "real") return(invisible(force(expr)))
  tryCatch(force(expr), error = function(e) {
    dir.create(log_dir, showWarnings = FALSE)
    stamp <- format(Sys.time(), "%Y%m%d_%H%M%S")
    private_log <- file.path(log_dir, paste0("PRIVATE_error_log_", stamp, ".txt"))
    safe_file <- file.path(log_dir, paste0("SAFE_error_report_", stamp, ".txt"))
    call_text <- paste(deparse(conditionCall(e)), collapse = " ")
    writeLines(c(conditionMessage(e), call_text), private_log)

    mapping <- tryCatch({
      m <- load_mapping(mapping_path)
      c(setNames(m$columns$name, m$columns$alias), m$tables[m$tables != names(m$tables)])
    }, error = function(x) NULL)
    report <- c("SAFE ERROR REPORT (real names and values removed)",
                paste("Message :", sanitise_text(conditionMessage(e), mapping)),
                paste("In call :", sanitise_text(call_text, mapping)),
                paste(R.version.string))
    leaks <- if (is.null(mapping)) character(0) else
      unname(mapping)[sapply(unname(mapping), function(r)
        nchar(r) >= 3 && grepl(tolower(r), tolower(paste(report, collapse = " ")),
                               fixed = TRUE))]
    writeLines(report, safe_file)
    cat(strrep("=", 60), "\nERROR DURING REAL-DATA RUN\n", strrep("=", 60), "\n", sep = "")
    cat(report, sep = "\n")
    cat("Full details (PRIVATE, never share):", private_log, "\n")
    cat("Safe report:", safe_file, "\n")
    if (length(leaks)) cat("WARNING: may still contain real data. Do NOT share it.\n")
    cat("Next: see docs/SAFE_ERROR_HANDLING.md\n")
    stop("Real-data error hidden. See the safe report above.", call. = FALSE)
  })
}
