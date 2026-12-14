import pytest

from joinrows.errors import TableReadError
from joinrows.table import infer_column_type, profile_table, read_table


def write_csv(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_read_basic(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id,name\n1,Asha\n2,Ravi\n")
    table = read_table(path)
    assert table.fieldnames == ["id", "name"]
    assert table.rows == [
        {"id": "1", "name": "Asha"},
        {"id": "2", "name": "Ravi"},
    ]


def test_read_missing_file(tmp_path):
    with pytest.raises(TableReadError, match="not found"):
        read_table(tmp_path / "nope.csv")


def test_read_empty_file(tmp_path):
    path = write_csv(tmp_path, "a.csv", "")
    with pytest.raises(TableReadError, match="empty"):
        read_table(path)


def test_header_only_is_a_valid_empty_table(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id,name\n")
    table = read_table(path)
    assert table.rows == []


def test_ragged_row_names_the_line(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id,name\n1,Asha\n2\n")
    with pytest.raises(TableReadError, match="line 3"):
        read_table(path)


def test_pad_ragged(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id,name\n1,Asha\n2\n3,Ravi,extra\n")
    table = read_table(path, pad_ragged=True)
    assert table.rows[1] == {"id": "2", "name": ""}
    assert table.rows[2] == {"id": "3", "name": "Ravi"}


def test_duplicate_header_rejected(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id,id\n1,2\n")
    with pytest.raises(TableReadError, match="duplicate column"):
        read_table(path)


def test_semicolon_delimiter_detected(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id;name\n1;Asha\n")
    table = read_table(path)
    assert table.fieldnames == ["id", "name"]


def test_blank_lines_skipped(tmp_path):
    path = write_csv(tmp_path, "a.csv", "id,name\n1,Asha\n\n2,Ravi\n")
    assert len(read_table(path).rows) == 2


def test_bom_tolerated(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes(b"\xef\xbb\xbfid,name\n1,Asha\n")
    assert read_table(path).fieldnames == ["id", "name"]


@pytest.mark.parametrize(
    "values,expected",
    [
        (["1", "2", "3"], "int"),
        (["1", "2.5"], "float"),
        (["2026-01-01", "2026-02-01"], "date"),
        (["yes", "no"], "bool"),
        (["a", "1"], "string"),
        (["", ""], "empty"),
        (["2026-13-40"], "string"),  # looks like a date, is not one
    ],
)
def test_infer_column_type(values, expected):
    assert infer_column_type(values) == expected


def test_profile(tmp_path):
    path = write_csv(
        tmp_path, "a.csv", "id,city,score\n1,Delhi,10\n2,Delhi,20\n3,,5\n"
    )
    profile = profile_table(read_table(path))
    assert profile.row_count == 3
    by_name = {c.name: c for c in profile.columns}
    assert by_name["id"].inferred_type == "int"
    assert by_name["city"].nulls == 1
    assert by_name["city"].top_values[0] == ("Delhi", 2)
    assert by_name["score"].numeric_min == 5
    assert by_name["score"].numeric_max == 20
    assert "rows: 3" in profile.render()
