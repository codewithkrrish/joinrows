"""The join itself.

SQL semantics, minus the database: inner/left/right/full joins on one
or more key columns. Two things I wanted that a spreadsheet merge
never gave me:

- duplicate keys are reported, not silently multiplied into a row
  explosion (and --on-duplicate=error refuses the join outright), and
- key matching is explicit: by default "007" and "7" are different
  keys, because in half my files they really are different IDs.
  --numeric-keys opts into numeric comparison.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .errors import DuplicateKeyError, JoinSpecError
from .table import Table

HOW_CHOICES = ("inner", "left", "right", "full")
DUPLICATE_POLICIES = ("expand", "first", "error")
# How many conflicting keys to name in a report before summarising.
CONFLICT_REPORT_LIMIT = 10


@dataclass
class KeyConflict:
    key: tuple[str, ...]
    left_count: int
    right_count: int

    @property
    def produced_rows(self) -> int:
        return self.left_count * self.right_count


@dataclass
class JoinStats:
    left_rows: int
    right_rows: int
    output_rows: int
    matched_left: int
    matched_right: int
    conflicts: list[KeyConflict] = field(default_factory=list)

    @property
    def unmatched_left(self) -> int:
        return self.left_rows - self.matched_left

    @property
    def unmatched_right(self) -> int:
        return self.right_rows - self.matched_right

    @property
    def match_rate_left(self) -> float:
        return self.matched_left / self.left_rows if self.left_rows else 0.0

    def render(self) -> str:
        lines = [
            f"left rows:      {self.left_rows}",
            f"right rows:     {self.right_rows}",
            f"matched left:   {self.matched_left} ({self.match_rate_left:.1%})",
            f"unmatched left: {self.unmatched_left}",
            f"unmatched right:{self.unmatched_right:>4}",
            f"output rows:    {self.output_rows}",
        ]
        if self.conflicts:
            lines.append("")
            lines.append(
                f"duplicate-key conflicts: {len(self.conflicts)} key(s) "
                "appear on both sides more than once"
            )
            for conflict in self.conflicts[:CONFLICT_REPORT_LIMIT]:
                key_text = ", ".join(conflict.key)
                lines.append(
                    f"  key ({key_text}): {conflict.left_count} left x "
                    f"{conflict.right_count} right -> "
                    f"{conflict.produced_rows} rows"
                )
            extra = len(self.conflicts) - CONFLICT_REPORT_LIMIT
            if extra > 0:
                lines.append(f"  ... and {extra} more")
        return "\n".join(lines)


@dataclass
class JoinResult:
    fieldnames: list[str]
    rows: list[dict[str, str]]
    stats: JoinStats


def _normalise_key_part(value: str, *, numeric: bool, ignore_case: bool) -> str:
    text = value.strip()
    if ignore_case:
        text = text.casefold()
    if numeric:
        try:
            number = Decimal(text)
        except InvalidOperation:
            return text
        # Decimal("007") == Decimal("7"); normalise to one spelling.
        return format(number.normalize(), "f") if number != 0 else "0"
    return text


def _row_key(
    row: dict[str, str],
    columns: list[str],
    *,
    numeric: bool,
    ignore_case: bool,
    match_empty: bool,
) -> tuple[str, ...] | None:
    """Return the comparable key for a row, or None if it can never match.

    Like SQL, an empty key part means "unknown", and unknowns do not
    match each other — unless the caller explicitly asks for that.
    """
    parts = []
    for column in columns:
        raw = row[column]
        if raw.strip() == "" and not match_empty:
            return None
        parts.append(
            _normalise_key_part(raw, numeric=numeric, ignore_case=ignore_case)
        )
    return tuple(parts)


def _output_layout(
    left: Table,
    right: Table,
    left_keys: list[str],
    right_keys: list[str],
    suffixes: tuple[str, str],
) -> tuple[list[str], dict[str, str], dict[str, str]]:
    """Decide output column names.

    Returns (fieldnames, left_name_map, right_name_map). Key columns
    shared by both sides appear once (SQL USING style); other columns
    present on both sides get the suffixes.
    """
    shared_keys = set(left_keys) & set(right_keys)
    overlap = (set(left.fieldnames) & set(right.fieldnames)) - shared_keys

    left_map: dict[str, str] = {}
    for name in left.fieldnames:
        left_map[name] = f"{name}{suffixes[0]}" if name in overlap else name

    right_map: dict[str, str] = {}
    for name in right.fieldnames:
        if name in shared_keys:
            continue  # already present via the left side
        right_map[name] = f"{name}{suffixes[1]}" if name in overlap else name

    fieldnames = [left_map[name] for name in left.fieldnames] + [
        right_map[name] for name in right.fieldnames if name in right_map
    ]
    return fieldnames, left_map, right_map


def join_tables(
    left: Table,
    right: Table,
    *,
    left_keys: list[str],
    right_keys: list[str],
    how: str = "inner",
    numeric_keys: bool = False,
    ignore_case: bool = False,
    match_empty_keys: bool = False,
    on_duplicate: str = "expand",
    suffixes: tuple[str, str] = ("_left", "_right"),
) -> JoinResult:
    """Join two tables. See module docstring for the semantics."""
    if how not in HOW_CHOICES:
        raise JoinSpecError(f"--how must be one of {', '.join(HOW_CHOICES)}")
    if on_duplicate not in DUPLICATE_POLICIES:
        raise JoinSpecError(
            f"--on-duplicate must be one of {', '.join(DUPLICATE_POLICIES)}"
        )
    if not left_keys or len(left_keys) != len(right_keys):
        raise JoinSpecError("left and right key lists must be the same length")
    left.require_columns(left_keys, "left")
    right.require_columns(right_keys, "right")

    fieldnames, left_map, right_map = _output_layout(
        left, right, left_keys, right_keys, suffixes
    )
    shared_keys = set(left_keys) & set(right_keys)

    def key_of(row, columns):
        return _row_key(
            row,
            columns,
            numeric=numeric_keys,
            ignore_case=ignore_case,
            match_empty=match_empty_keys,
        )

    right_index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for idx, row in enumerate(right.rows):
        key = key_of(row, right_keys)
        if key is not None:
            right_index[key].append(idx)

    left_counts: dict[tuple[str, ...], int] = defaultdict(int)
    for row in left.rows:
        key = key_of(row, left_keys)
        if key is not None:
            left_counts[key] += 1

    conflicts = [
        KeyConflict(key=key, left_count=count, right_count=len(right_index[key]))
        for key, count in sorted(left_counts.items())
        if count > 1 and len(right_index.get(key, [])) > 1
    ]
    if conflicts and on_duplicate == "error":
        shown = "; ".join(
            f"({', '.join(c.key)}): {c.left_count}x{c.right_count}"
            for c in conflicts[:CONFLICT_REPORT_LIMIT]
        )
        raise DuplicateKeyError(
            f"{len(conflicts)} duplicate-key conflict(s) would multiply rows: "
            f"{shown}. Fix the keys or use --on-duplicate=expand/first."
        )

    def merged(left_row, right_row) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in left.fieldnames:
            out[left_map[name]] = left_row[name] if left_row else ""
        for name in right.fieldnames:
            if name in shared_keys:
                if left_row is None and right_row is not None:
                    # Right/full join: an unmatched right row still
                    # shows its key in the shared key column.
                    out[left_map[name]] = right_row[name]
                continue
            out[right_map[name]] = right_row[name] if right_row else ""
        return out

    rows: list[dict[str, str]] = []
    matched_left = 0
    matched_right_idx: set[int] = set()
    first_only_done: set[tuple[str, ...]] = set()

    for left_row in left.rows:
        key = key_of(left_row, left_keys)
        matches = right_index.get(key, []) if key is not None else []
        if matches:
            matched_left += 1
            chosen = matches
            if on_duplicate == "first" and key in {c.key for c in conflicts}:
                if key in first_only_done:
                    continue
                first_only_done.add(key)
                chosen = matches[:1]
            for right_idx in chosen:
                matched_right_idx.add(right_idx)
                rows.append(merged(left_row, right.rows[right_idx]))
        elif how in ("left", "full"):
            rows.append(merged(left_row, None))

    if how in ("right", "full"):
        for idx, right_row in enumerate(right.rows):
            if idx not in matched_right_idx:
                rows.append(merged(None, right_row))

    stats = JoinStats(
        left_rows=len(left.rows),
        right_rows=len(right.rows),
        output_rows=len(rows),
        matched_left=matched_left,
        matched_right=len(matched_right_idx),
        conflicts=conflicts,
    )
    return JoinResult(fieldnames=fieldnames, rows=rows, stats=stats)


def pick_columns(result: JoinResult, columns: list[str]) -> JoinResult:
    """Keep only *columns*, in the given order."""
    missing = [c for c in columns if c not in result.fieldnames]
    if missing:
        raise JoinSpecError(
            f"--columns names column(s) not in the output: {', '.join(missing)}. "
            f"Output columns: {', '.join(result.fieldnames)}"
        )
    rows = [{c: row[c] for c in columns} for row in result.rows]
    return JoinResult(fieldnames=list(columns), rows=rows, stats=result.stats)


def rename_columns(result: JoinResult, renames: dict[str, str]) -> JoinResult:
    """Rename output columns; unknown or colliding names are errors."""
    for old, new in renames.items():
        if old not in result.fieldnames:
            raise JoinSpecError(
                f"--rename: no output column named {old!r}. "
                f"Output columns: {', '.join(result.fieldnames)}"
            )
        if new in result.fieldnames and new != old:
            raise JoinSpecError(f"--rename: {new!r} already exists in the output")
    fieldnames = [renames.get(name, name) for name in result.fieldnames]
    rows = [
        {renames.get(k, k): v for k, v in row.items()} for row in result.rows
    ]
    return JoinResult(fieldnames=fieldnames, rows=rows, stats=result.stats)
