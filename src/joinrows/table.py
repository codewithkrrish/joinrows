"""Reading CSV files into a small in-memory table, plus profiling.

I kept this deliberately boring: the standard csv module does the
parsing, this module adds the checks I kept wishing existed (ragged
rows named by line number, duplicate headers, empty files) and the
profile/stats view.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .errors import TableReadError

# How many top values a profile shows per column.
TOP_VALUES_LIMIT = 5
# Sniffer sample size; enough to see a few rows without reading huge files.
SNIFF_SAMPLE_BYTES = 8192

_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BOOL_VALUES = {"true", "false", "yes", "no"}


@dataclass
class Table:
    """A CSV file in memory: ordered columns plus rows as dicts."""

    fieldnames: list[str]
    rows: list[dict[str, str]]
    source: str = "<memory>"

    def require_columns(self, columns: list[str], side: str) -> None:
        """Raise a readable error when a requested column is absent."""
        missing = [c for c in columns if c not in self.fieldnames]
        if missing:
            available = ", ".join(self.fieldnames) or "(no columns)"
            raise TableReadError(
                f"{side} table ({self.source}) has no column(s): "
                f"{', '.join(missing)}. Available: {available}"
            )


def _detect_delimiter(handle, explicit: str | None) -> str:
    if explicit:
        return explicit
    sample = handle.read(SNIFF_SAMPLE_BYTES)
    handle.seek(0)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        return dialect.delimiter
    except csv.Error:
        return ","


def read_table(
    path: str | Path,
    *,
    delimiter: str | None = None,
    encoding: str = "utf-8-sig",
    pad_ragged: bool = False,
) -> Table:
    """Read *path* as a CSV table.

    Ragged rows (wrong number of fields) are an error naming the line,
    unless ``pad_ragged`` is set, in which case short rows are padded
    with empty strings and long rows truncated.
    """
    path = Path(path)
    if not path.exists():
        raise TableReadError(f"file not found: {path}")
    if not path.is_file():
        raise TableReadError(f"not a file: {path}")

    try:
        handle = path.open("r", newline="", encoding=encoding)
    except OSError as exc:
        raise TableReadError(f"cannot open {path}: {exc.strerror or exc}") from exc

    with handle:
        delim = _detect_delimiter(handle, delimiter)
        reader = csv.reader(handle, delimiter=delim)
        try:
            raw_rows = list(reader)
        except (csv.Error, UnicodeDecodeError) as exc:
            raise TableReadError(f"cannot parse {path}: {exc}") from exc

    if not raw_rows:
        raise TableReadError(f"{path} is empty — no header row found")

    header = [name.strip() for name in raw_rows[0]]
    if not header or all(name == "" for name in header):
        raise TableReadError(f"{path} has an empty header row")
    if any(name == "" for name in header):
        raise TableReadError(f"{path} has a blank column name in its header")
    duplicates = [name for name, count in Counter(header).items() if count > 1]
    if duplicates:
        raise TableReadError(
            f"{path} has duplicate column name(s): {', '.join(sorted(duplicates))}"
        )

    rows: list[dict[str, str]] = []
    width = len(header)
    for line_no, raw in enumerate(raw_rows[1:], start=2):
        if not raw or all(cell.strip() == "" for cell in raw):
            continue  # blank lines in exports are noise, not data
        if len(raw) != width:
            if not pad_ragged:
                raise TableReadError(
                    f"{path} line {line_no}: expected {width} fields, "
                    f"found {len(raw)} (use --pad-ragged to tolerate this)"
                )
            raw = (raw + [""] * width)[:width]
        rows.append(dict(zip(header, raw)))

    return Table(fieldnames=header, rows=rows, source=str(path))


def infer_value_type(value: str) -> str:
    """Best-guess type for one cell: empty, int, float, date, bool, string."""
    text = value.strip()
    if text == "":
        return "empty"
    if _INT_RE.match(text):
        return "int"
    if _FLOAT_RE.match(text) and any(ch in text for ch in ".eE"):
        return "float"
    if _DATE_RE.match(text):
        try:
            date.fromisoformat(text)
            return "date"
        except ValueError:
            return "string"
    if text.lower() in _BOOL_VALUES:
        return "bool"
    return "string"


def infer_column_type(values: list[str]) -> str:
    """Infer a column type from its non-empty values.

    Mixed int/float reads as float; anything else mixed reads as string.
    """
    kinds = {infer_value_type(v) for v in values if v.strip() != ""}
    if not kinds:
        return "empty"
    if kinds == {"int"}:
        return "int"
    if kinds <= {"int", "float"}:
        return "float"
    if len(kinds) == 1:
        return kinds.pop()
    return "string"


@dataclass
class ColumnProfile:
    name: str
    inferred_type: str
    nulls: int
    distinct: int
    top_values: list[tuple[str, int]] = field(default_factory=list)
    numeric_min: float | None = None
    numeric_max: float | None = None


@dataclass
class TableProfile:
    source: str
    row_count: int
    columns: list[ColumnProfile]

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "row_count": self.row_count,
            "columns": [
                {
                    "name": c.name,
                    "type": c.inferred_type,
                    "nulls": c.nulls,
                    "distinct": c.distinct,
                    "top_values": [
                        {"value": v, "count": n} for v, n in c.top_values
                    ],
                    "min": c.numeric_min,
                    "max": c.numeric_max,
                }
                for c in self.columns
            ],
        }

    def render(self) -> str:
        lines = [
            f"{self.source}",
            f"rows: {self.row_count}   columns: {len(self.columns)}",
            "",
        ]
        for col in self.columns:
            lines.append(
                f"{col.name}  [{col.inferred_type}]  "
                f"nulls: {col.nulls}  distinct: {col.distinct}"
            )
            if col.numeric_min is not None:
                lines.append(f"  range: {col.numeric_min:g} .. {col.numeric_max:g}")
            if col.top_values:
                shown = ", ".join(f"{v!r} x{n}" for v, n in col.top_values)
                lines.append(f"  top: {shown}")
        return "\n".join(lines)


def profile_table(table: Table) -> TableProfile:
    """Build a quick profile: types, nulls, distinct counts, top values."""
    columns: list[ColumnProfile] = []
    for name in table.fieldnames:
        values = [row[name] for row in table.rows]
        non_empty = [v for v in values if v.strip() != ""]
        col_type = infer_column_type(values)
        profile = ColumnProfile(
            name=name,
            inferred_type=col_type,
            nulls=len(values) - len(non_empty),
            distinct=len(set(values)),
            top_values=Counter(non_empty).most_common(TOP_VALUES_LIMIT),
        )
        if col_type in {"int", "float"} and non_empty:
            numbers = [float(v) for v in non_empty]
            profile.numeric_min = min(numbers)
            profile.numeric_max = max(numbers)
        columns.append(profile)
    return TableProfile(
        source=table.source, row_count=len(table.rows), columns=columns
    )
