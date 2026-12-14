"""Command-line interface: a thin shell over table.py and joiner.py."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .errors import JoinRowsError, OutputError
from .joiner import (
    DUPLICATE_POLICIES,
    HOW_CHOICES,
    JoinResult,
    join_tables,
    pick_columns,
    rename_columns,
)
from .table import profile_table, read_table

EXIT_OK = 0
EXIT_ERROR = 1


def _split_list(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _parse_renames(values: list[str]) -> dict[str, str]:
    renames: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise JoinRowsError(f"--rename expects old=new, got {value!r}")
        old, new = value.split("=", 1)
        old, new = old.strip(), new.strip()
        if not old or not new:
            raise JoinRowsError(f"--rename expects old=new, got {value!r}")
        renames[old] = new
    return renames


def _render_csv(result: JoinResult, delimiter: str) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=result.fieldnames, delimiter=delimiter, lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(result.rows)
    return buffer.getvalue()


def _write_output(text: str, destination: str | None, *, force: bool) -> None:
    """Write to stdout, or atomically to a file that is never clobbered."""
    if destination is None or destination == "-":
        sys.stdout.write(text)
        return
    path = Path(destination)
    if path.exists() and not force:
        raise OutputError(
            f"{path} already exists — pass --force to overwrite it"
        )
    # Temp file in the same directory + rename: a crash mid-write can
    # never leave a half-written CSV where the real one should be.
    try:
        fd, tmp_name = tempfile.mkstemp(
            dir=str(path.parent or "."), prefix=path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError as exc:
        raise OutputError(f"cannot write {path}: {exc.strerror or exc}") from exc


def _add_read_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--delimiter",
        default=None,
        help="field delimiter (default: auto-detect among , \\t ; |)",
    )
    parser.add_argument(
        "--encoding", default="utf-8-sig", help="input encoding (default utf-8-sig)"
    )
    parser.add_argument(
        "--pad-ragged",
        action="store_true",
        help="pad/truncate rows with the wrong number of fields instead of failing",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="joinrows",
        description="Join CSV files the way SQL joins tables — no database needed.",
    )
    parser.add_argument("--version", action="version", version=f"joinrows {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    join = sub.add_parser("join", help="join two CSV files on key columns")
    join.add_argument("left", help="left CSV file")
    join.add_argument("right", help="right CSV file")
    join.add_argument(
        "--on",
        action="append",
        default=[],
        metavar="COL",
        help="key column present in both files (repeat or comma-separate)",
    )
    join.add_argument(
        "--left-on",
        action="append",
        default=[],
        metavar="COL",
        help="key column in the left file (use with --right-on)",
    )
    join.add_argument(
        "--right-on",
        action="append",
        default=[],
        metavar="COL",
        help="key column in the right file (use with --left-on)",
    )
    join.add_argument("--how", choices=HOW_CHOICES, default="inner")
    join.add_argument(
        "--numeric-keys",
        action="store_true",
        help="compare keys numerically so 007 matches 7 (default: exact text)",
    )
    join.add_argument(
        "--ignore-case", action="store_true", help="match keys case-insensitively"
    )
    join.add_argument(
        "--match-empty-keys",
        action="store_true",
        help="let empty keys match each other (default: SQL-style, they never match)",
    )
    join.add_argument(
        "--on-duplicate",
        choices=DUPLICATE_POLICIES,
        default="expand",
        help="many-to-many keys: expand (SQL), first (keep first pair), error",
    )
    join.add_argument(
        "--suffixes",
        default="_left,_right",
        help="suffixes for overlapping non-key columns (default _left,_right)",
    )
    join.add_argument(
        "--columns",
        default=None,
        help="comma-separated output columns to keep, in order",
    )
    join.add_argument(
        "--rename",
        action="append",
        default=[],
        metavar="OLD=NEW",
        help="rename an output column (repeatable)",
    )
    join.add_argument(
        "-o", "--output", default=None, help="output file (default: stdout)"
    )
    join.add_argument(
        "--force", action="store_true", help="overwrite the output file if it exists"
    )
    join.add_argument(
        "--dry-run",
        action="store_true",
        help="print join statistics only; write nothing",
    )
    join.add_argument(
        "--quiet", action="store_true", help="do not print join statistics to stderr"
    )
    _add_read_options(join)

    profile = sub.add_parser("profile", help="profile a CSV: types, nulls, top values")
    profile.add_argument("file", help="CSV file to profile")
    profile.add_argument("--json", action="store_true", help="print the profile as JSON")
    _add_read_options(profile)
    return parser


def _resolve_keys(args: argparse.Namespace) -> tuple[list[str], list[str]]:
    on: list[str] = []
    for value in args.on:
        on.extend(_split_list(value))
    left_on: list[str] = []
    for value in args.left_on:
        left_on.extend(_split_list(value))
    right_on: list[str] = []
    for value in args.right_on:
        right_on.extend(_split_list(value))

    if on and (left_on or right_on):
        raise JoinRowsError("use either --on or --left-on/--right-on, not both")
    if on:
        return on, list(on)
    if bool(left_on) != bool(right_on):
        raise JoinRowsError("--left-on and --right-on must be used together")
    if not left_on:
        raise JoinRowsError(
            "no join keys given — pass --on COL or --left-on/--right-on"
        )
    return left_on, right_on


def _run_join(args: argparse.Namespace) -> int:
    left_keys, right_keys = _resolve_keys(args)
    suffix_parts = _split_list(args.suffixes)
    if len(suffix_parts) != 2:
        raise JoinRowsError("--suffixes expects two values, e.g. _left,_right")

    read_kwargs = {
        "delimiter": args.delimiter,
        "encoding": args.encoding,
        "pad_ragged": args.pad_ragged,
    }
    left = read_table(args.left, **read_kwargs)
    right = read_table(args.right, **read_kwargs)

    result = join_tables(
        left,
        right,
        left_keys=left_keys,
        right_keys=right_keys,
        how=args.how,
        numeric_keys=args.numeric_keys,
        ignore_case=args.ignore_case,
        match_empty_keys=args.match_empty_keys,
        on_duplicate=args.on_duplicate,
        suffixes=(suffix_parts[0], suffix_parts[1]),
    )
    if args.columns:
        result = pick_columns(result, _split_list(args.columns))
    if args.rename:
        result = rename_columns(result, _parse_renames(args.rename))

    if args.dry_run:
        print(result.stats.render())
        print("\ndry run — nothing written")
        return EXIT_OK

    if not args.quiet:
        print(result.stats.render(), file=sys.stderr)
    _write_output(
        _render_csv(result, args.delimiter or ","),
        args.output,
        force=args.force,
    )
    return EXIT_OK


def _run_profile(args: argparse.Namespace) -> int:
    table = read_table(
        args.file,
        delimiter=args.delimiter,
        encoding=args.encoding,
        pad_ragged=args.pad_ragged,
    )
    profile = profile_table(table)
    if args.json:
        print(json.dumps(profile.to_dict(), indent=2))
    else:
        print(profile.render())
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "join":
            return _run_join(args)
        return _run_profile(args)
    except JoinRowsError as exc:
        print(f"joinrows: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except BrokenPipeError:
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
