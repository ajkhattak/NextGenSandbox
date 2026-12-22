# Helpers for tables of divide attributes. Rows are always matched by
# divide_id, never by position: zonal::execute_zonal() returns its rows sorted
# by ID, which is usually not the order of a geopackage's layers.

# Stop unless both tables have the same divide IDs, once each.
check_same_divides <- function(ids, other_ids, label, other_label) {
  list_ids <- function(x) {
    shown <- paste(utils::head(x, 5), collapse = ", ")
    if (length(x) > 5) paste0(shown, ", ... (", length(x), " in all)") else shown
  }

  for (table in list(list(ids, label), list(other_ids, other_label))) {
    repeated <- unique(table[[1]][duplicated(table[[1]])])
    if (length(repeated) > 0) {
      stop(sprintf("%s has repeated divide IDs: %s", table[[2]], list_ids(repeated)), call. = FALSE)
    }
  }

  missing <- setdiff(ids, other_ids)
  extra <- setdiff(other_ids, ids)
  if (length(missing) > 0 || length(extra) > 0) {
    stop(sprintf(
      "%s and %s have different divides. Only in %s: %s. Only in %s: %s.",
      label, other_label,
      label, if (length(missing) > 0) list_ids(missing) else "none",
      other_label, if (length(extra) > 0) list_ids(extra) else "none"
    ), call. = FALSE)
  }
}

# Add the columns of `computed` to `attributes`, matched by divide_id. Columns
# that exist in both take the computed values. Row order is that of `attributes`.
join_divide_attributes <- function(attributes, computed) {
  check_same_divides(
    attributes$divide_id, computed$divide_id,
    "the divide attributes", "the computed attributes"
  )

  rows <- match(attributes$divide_id, computed$divide_id)
  for (column in setdiff(names(computed), "divide_id")) {
    attributes[[column]] <- computed[[column]][rows]
  }
  attributes
}
