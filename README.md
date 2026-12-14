# joinrows

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-42%20passing-brightgreen)](tests/)

Join two CSV files the way SQL joins tables — inner, left, right and full
joins on one or more key columns — without setting up a database or
opening a spreadsheet.

I kept needing this. Two exports, one shared id column, and all I wanted
was the merged file. Spreadsheets would do it with a lookup formula, but
they quietly did things I did not ask for: `007` turning into `7`,
duplicate keys silently multiplying rows, unmatched rows vanishing
without a word. So joinrows makes those choices explicit and reports
what actually happened.

## See it work

```bash
joinrows join examples/users.csv examples/orders.csv --on id --how left --dry-run
```

```
left rows:      4
right rows:     4
matched left:   2 (50.0%)
unmatched left: 2
unmatched right:   1
output rows:    5

dry run — nothing written
```

Drop the `--dry-run` and you get the joined CSV on stdout (the stats go
to stderr, so piping stays clean):

```csv
id,name,city,item,amount
1,Asha,Delhi,pen,20
1,Asha,Delhi,notebook,150
2,Ravi,Pune,lamp,899
3,Meera,Jaipur,,
4,Dev,Delhi,,
```

## Install

```bash
pip install git+https://github.com/codewithkrrish/joinrows.git
```

Zero dependencies, Python 3.10+. Or clone the repo and run it straight
from source — there is nothing to build.

## Usage

```bash
# basic inner join on a shared id column
joinrows join users.csv orders.csv --on id

# keep every user, matched or not; write to a file
joinrows join users.csv orders.csv --on id --how left -o merged.csv

# keys with different names on each side
joinrows join users.csv orders.csv --left-on user_id --right-on customer_id

# join on two columns at once
joinrows join a.csv b.csv --on region --on year

# treat 007 and 7 as the same key (opt-in, see below)
joinrows join a.csv b.csv --on id --numeric-keys

# pick and rename output columns
joinrows join a.csv b.csv --on id --columns name,item --rename item=product

# refuse the join if duplicate keys would multiply rows
joinrows join a.csv b.csv --on id --on-duplicate error

# profile a file before joining it: types, nulls, top values
joinrows profile orders.csv
joinrows profile orders.csv --json
```

Run `joinrows join --help` for the full list.

## The choices that matter

**Keys match as exact text by default.** `007` and `7` are different
keys. In my files they usually *are* different IDs, and a tool guessing
otherwise corrupts data quietly. If your keys are really numbers, pass
`--numeric-keys` and say so out loud. `--ignore-case` exists for the
same reason.

**Empty keys never match each other** (SQL behaviour). Two rows with a
blank id are not "the same person". `--match-empty-keys` overrides it.

**Duplicate keys are reported, not hidden.** When a key appears more
than once on *both* sides, the join multiplies rows — sometimes that is
correct, often it means a bad export. joinrows lists those conflicts in
its stats, and `--on-duplicate error` refuses the join, while
`--on-duplicate first` keeps only the first pair per conflicted key.

**Nothing is overwritten quietly.** Writing to an existing file needs
`--force`, writes go through a temp file plus rename so a crash cannot
leave a half-written CSV, and `--dry-run` shows match-rate stats before
you commit to anything.

**Ragged CSVs fail loudly.** A row with the wrong number of fields is
an error naming the exact line. `--pad-ragged` tolerates it when you
know the file is messy. Delimiters (`,`, tab, `;`, `|`) are
auto-detected, UTF-8 BOMs are handled, and duplicate header names are
rejected instead of silently shadowing each other.

## Profile mode

`joinrows profile file.csv` gives a quick read on a file you have not
seen before: row count, inferred type per column (int, float, date,
bool, string), null counts, distinct counts, numeric ranges and the
top values. `--json` makes it scriptable.

## Limitations

- Everything is loaded into memory. Fine for the export-sized files
  this was built for; a multi-gigabyte join wants a real database or
  DuckDB, and I would rather say that plainly than pretend otherwise.
- Two files per join. Chain runs with pipes or temp files for more —
  `joinrows join a.csv b.csv --on id | ...` works since stdout is clean.
- Type inference in profile mode is a heuristic. A column of `2026-13-40`
  correctly reads as string, but borderline columns can still surprise
  you; it is a first look, not a schema.

## Project structure

```
src/joinrows/
  cli.py      argument parsing and output handling (thin)
  joiner.py   the join itself: matching, conflicts, column shaping
  table.py    CSV reading with checks, plus profiling
  errors.py   error types that become plain messages, not tracebacks
tests/        42 tests: joins, ragged files, CLI behaviour, edge cases
examples/     the users/orders files used above
```

## Development

```bash
pip install pytest
PYTHONPATH=src pytest -q
```

## License

MIT — see [LICENSE](LICENSE).

Built by [Krrish](https://github.com/codewithkrrish). If joinrows saved
you a spreadsheet lookup formula, a star helps other people find it.
