import pytest

from joinrows.errors import DuplicateKeyError, JoinSpecError, TableReadError
from joinrows.joiner import join_tables, pick_columns, rename_columns
from joinrows.table import Table


def table(fieldnames, rows):
    return Table(fieldnames=fieldnames, rows=[dict(zip(fieldnames, r)) for r in rows])


USERS = table(["id", "name"], [["1", "Asha"], ["2", "Ravi"], ["3", "Meera"]])
ORDERS = table(
    ["id", "item"], [["1", "pen"], ["1", "book"], ["2", "lamp"], ["9", "ghost"]]
)


def test_inner_join():
    result = join_tables(USERS, ORDERS, left_keys=["id"], right_keys=["id"])
    assert result.fieldnames == ["id", "name", "item"]
    assert [(r["name"], r["item"]) for r in result.rows] == [
        ("Asha", "pen"),
        ("Asha", "book"),
        ("Ravi", "lamp"),
    ]
    assert result.stats.matched_left == 2
    assert result.stats.unmatched_right == 1


def test_left_join_keeps_unmatched():
    result = join_tables(
        USERS, ORDERS, left_keys=["id"], right_keys=["id"], how="left"
    )
    meera = [r for r in result.rows if r["name"] == "Meera"]
    assert meera == [{"id": "3", "name": "Meera", "item": ""}]


def test_right_join_shows_right_key():
    result = join_tables(
        USERS, ORDERS, left_keys=["id"], right_keys=["id"], how="right"
    )
    ghost = [r for r in result.rows if r["item"] == "ghost"]
    assert ghost == [{"id": "9", "name": "", "item": "ghost"}]


def test_full_join():
    result = join_tables(
        USERS, ORDERS, left_keys=["id"], right_keys=["id"], how="full"
    )
    assert len(result.rows) == 5  # 3 matched + Meera + ghost


def test_different_key_names():
    customers = table(["cust_id", "name"], [["1", "Asha"]])
    result = join_tables(
        customers, ORDERS, left_keys=["cust_id"], right_keys=["id"]
    )
    assert result.fieldnames == ["cust_id", "name", "id", "item"]
    assert len(result.rows) == 2


def test_multi_column_keys():
    left = table(["a", "b", "v"], [["x", "1", "L1"], ["x", "2", "L2"]])
    right = table(["a", "b", "w"], [["x", "2", "R2"], ["y", "1", "R3"]])
    result = join_tables(left, right, left_keys=["a", "b"], right_keys=["a", "b"])
    assert [(r["v"], r["w"]) for r in result.rows] == [("L2", "R2")]


def test_overlapping_columns_get_suffixes():
    left = table(["id", "note"], [["1", "from left"]])
    right = table(["id", "note"], [["1", "from right"]])
    result = join_tables(left, right, left_keys=["id"], right_keys=["id"])
    assert result.fieldnames == ["id", "note_left", "note_right"]
    assert result.rows[0]["note_left"] == "from left"


def test_numeric_keys_opt_in():
    left = table(["id", "name"], [["007", "Bond"]])
    right = table(["id", "item"], [["7", "license"]])
    exact = join_tables(left, right, left_keys=["id"], right_keys=["id"])
    assert exact.rows == []
    numeric = join_tables(
        left, right, left_keys=["id"], right_keys=["id"], numeric_keys=True
    )
    assert len(numeric.rows) == 1


def test_empty_keys_never_match_by_default():
    left = table(["id", "name"], [["", "Nobody"]])
    right = table(["id", "item"], [["", "nothing"]])
    assert join_tables(left, right, left_keys=["id"], right_keys=["id"]).rows == []
    matched = join_tables(
        left, right, left_keys=["id"], right_keys=["id"], match_empty_keys=True
    )
    assert len(matched.rows) == 1


def test_ignore_case():
    left = table(["code", "name"], [["AB1", "x"]])
    right = table(["code", "item"], [["ab1", "y"]])
    result = join_tables(
        left, right, left_keys=["code"], right_keys=["code"], ignore_case=True
    )
    assert len(result.rows) == 1


def test_duplicate_conflict_is_reported_and_expands():
    left = table(["id", "a"], [["1", "L1"], ["1", "L2"]])
    right = table(["id", "b"], [["1", "R1"], ["1", "R2"], ["1", "R3"]])
    result = join_tables(left, right, left_keys=["id"], right_keys=["id"])
    assert len(result.rows) == 6
    assert len(result.stats.conflicts) == 1
    assert result.stats.conflicts[0].produced_rows == 6


def test_duplicate_error_policy():
    left = table(["id", "a"], [["1", "L1"], ["1", "L2"]])
    right = table(["id", "b"], [["1", "R1"], ["1", "R2"]])
    with pytest.raises(DuplicateKeyError):
        join_tables(
            left, right, left_keys=["id"], right_keys=["id"], on_duplicate="error"
        )


def test_duplicate_first_policy():
    left = table(["id", "a"], [["1", "L1"], ["1", "L2"]])
    right = table(["id", "b"], [["1", "R1"], ["1", "R2"]])
    result = join_tables(
        left, right, left_keys=["id"], right_keys=["id"], on_duplicate="first"
    )
    assert [(r["a"], r["b"]) for r in result.rows] == [("L1", "R1")]


def test_missing_key_column_is_a_clear_error():
    with pytest.raises(TableReadError, match="no column"):
        join_tables(USERS, ORDERS, left_keys=["nope"], right_keys=["id"])


def test_bad_how_rejected():
    with pytest.raises(JoinSpecError):
        join_tables(USERS, ORDERS, left_keys=["id"], right_keys=["id"], how="cross")


def test_pick_and_rename_columns():
    result = join_tables(USERS, ORDERS, left_keys=["id"], right_keys=["id"])
    picked = pick_columns(result, ["name", "item"])
    assert picked.fieldnames == ["name", "item"]
    renamed = rename_columns(picked, {"item": "product"})
    assert renamed.fieldnames == ["name", "product"]
    with pytest.raises(JoinSpecError):
        pick_columns(result, ["nope"])
    with pytest.raises(JoinSpecError):
        rename_columns(result, {"name": "item"})  # collides
