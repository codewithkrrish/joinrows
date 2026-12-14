"""Error types for joinrows.

Everything a user can plausibly do wrong (missing file, ragged CSV,
unknown column, duplicate-key conflict) raises one of these. The CLI
catches them and prints a plain message instead of a traceback.
"""


class JoinRowsError(Exception):
    """Base class for errors that should reach the user as a message."""


class TableReadError(JoinRowsError):
    """A CSV file could not be read as a table."""


class JoinSpecError(JoinRowsError):
    """The requested join does not make sense for these tables."""


class DuplicateKeyError(JoinSpecError):
    """A many-to-many key conflict was found and --on-duplicate=error."""


class OutputError(JoinRowsError):
    """The output could not be written safely."""
