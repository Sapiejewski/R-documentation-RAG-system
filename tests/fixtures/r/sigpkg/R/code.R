pad <- function(x, width, side = "left", ...) x
pad_both <- function(x, width) x
print.padded <- function(x, digits = 2, ...) invisible(x)
`label<-` <- function(x, value) x
hidden_helper <- function(x) x
fmt_number <- function(x, digits = 2) x
fmt_date <- function(x) x
not_exported <- function(x) x
# Documentation that differs from the code, on purpose: an argument only in the code, an
# argument only in the documentation, and a function with no documentation at all.
documented_less <- function(x, extra = 1) x
documented_more <- function(x) x
undocumented <- function(x) x
