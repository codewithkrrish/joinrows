import json

from joinrows.cli import main


def make_files(tmp_path):
    left = tmp_path / "users.csv"
    left.write_text("id,name\n1,Asha\n2,Ravi\n3,Meera\n", encoding="utf-8")
    right = tmp_path / "orders.csv"
    right.write_text("id,item\n1,pen\n2,lamp\n", encoding="utf-8")
    return left, right


def test_join_to_stdout(tmp_path, capsys):
    left, right = make_files(tmp_path)
    code = main(["join", str(left), str(right), "--on", "id", "--how", "left"])
    assert code == 0
    out = capsys.readouterr()
    assert "1,Asha,pen" in out.out
    assert "3,Meera," in out.out
    assert "matched left:" in out.err  # stats go to stderr, data to stdout


def test_join_to_file_and_force_protection(tmp_path, capsys):
    left, right = make_files(tmp_path)
    out_file = tmp_path / "joined.csv"
    args = ["join", str(left), str(right), "--on", "id", "-o", str(out_file)]
    assert main(args) == 0
    assert "Asha" in out_file.read_text(encoding="utf-8")
    # Second run without --force must refuse, not clobber.
    assert main(args) == 1
    assert "already exists" in capsys.readouterr().err
    assert main(args + ["--force"]) == 0


def test_dry_run_writes_nothing(tmp_path, capsys):
    left, right = make_files(tmp_path)
    out_file = tmp_path / "joined.csv"
    code = main(
        ["join", str(left), str(right), "--on", "id", "-o", str(out_file), "--dry-run"]
    )
    assert code == 0
    assert not out_file.exists()
    assert "dry run" in capsys.readouterr().out


def test_missing_file_is_a_message_not_a_traceback(tmp_path, capsys):
    code = main(["join", str(tmp_path / "nope.csv"), str(tmp_path / "x.csv"), "--on", "id"])
    assert code == 1
    err = capsys.readouterr().err
    assert "file not found" in err
    assert "Traceback" not in err


def test_no_keys_is_an_error(tmp_path, capsys):
    left, right = make_files(tmp_path)
    assert main(["join", str(left), str(right)]) == 1
    assert "no join keys" in capsys.readouterr().err


def test_columns_and_rename(tmp_path, capsys):
    left, right = make_files(tmp_path)
    code = main(
        [
            "join", str(left), str(right), "--on", "id",
            "--columns", "name,item", "--rename", "item=product", "--quiet",
        ]
    )
    assert code == 0
    assert capsys.readouterr().out.splitlines()[0] == "name,product"


def test_profile_json(tmp_path, capsys):
    left, _ = make_files(tmp_path)
    assert main(["profile", str(left), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["row_count"] == 3
    assert data["columns"][0]["name"] == "id"


def test_bad_rename_format(tmp_path, capsys):
    left, right = make_files(tmp_path)
    code = main(["join", str(left), str(right), "--on", "id", "--rename", "item"])
    assert code == 1
    assert "old=new" in capsys.readouterr().err
