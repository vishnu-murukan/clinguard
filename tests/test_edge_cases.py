"""Unusual folders and data, through the real command line. Each must work or say clearly what is wrong."""
import csv
import json
import sys

import duckdb
import pytest

from clinguard import __main__ as cli
from clinguard import config, guard, pipeline
from conftest import write_folder
from test_api import dataset


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    for name in ("SECRET_FILE", "HISTORY_FILE", "DEMO_SECRET_FILE", "DEMO_HISTORY_FILE"):
        monkeypatch.setattr(config, name, tmp_path / "state" / name)


@pytest.fixture
def clinguard(monkeypatch, capsys):
    """Runs a command as a user would: (exit code, output, error text)."""
    def _clinguard(*args):
        monkeypatch.setattr(sys, "argv", ["clinguard", *map(str, args)])
        code = cli.main()
        shown = capsys.readouterr()
        return code, shown.out, shown.err
    return _clinguard


def stopped(result, *words):
    code, _, error = result
    return code == 1 and error.startswith("Error: ") and error.count("\n") == 1 and all(w in error for w in words)


def test_paths_with_spaces_quotes_and_accents(tmp_path, clinguard):
    data = write_folder(tmp_path / "Ana's café data (copy)", **dataset())
    out = tmp_path / "out folder d'été"
    assert clinguard("run", "--data", data, "--out", out)[0] == 0
    code, shown, _ = clinguard("verify", "--data", data, "--out", out)
    assert code == 0 and "yes" in shown
    assert clinguard("history", "--out", out)[0] == 0


def test_columns_in_another_order(tmp_path, clinguard):
    data = write_folder(tmp_path / "data", **dataset())
    for name in config.REQUIRED_COLUMNS:
        with open(data / f"{name}.csv", encoding="utf-8", newline="") as file:
            rows = [row[::-1] for row in csv.reader(file)]
        with open(data / f"{name}.csv", "w", encoding="utf-8", newline="") as file:
            csv.writer(file).writerows(rows)
    code, shown, _ = clinguard("run", "--data", data, "--out", tmp_path / "out")
    assert code == 0
    assert "- Answer: 20\n" in shown and "same patients: yes" in shown


def test_missing_file_column_or_folder(tmp_path, clinguard):
    out = tmp_path / "out"
    assert stopped(clinguard("run", "--data", tmp_path / "nowhere", "--out", out), "folder does not exist")
    data = write_folder(tmp_path / "data")
    (data / "observations.csv").write_text("DATE,PATIENT\n", encoding="utf-8")
    for command in ("run", "badinputs", "metamorphic", "attack"):
        extra = ["--out", out] if command in ("run", "attack") else []
        assert stopped(clinguard(command, "--data", data, *extra), "observations.csv", "UNITS")
    (data / "medications.csv").unlink()
    assert stopped(clinguard("run", "--data", data, "--out", out), "medications.csv")
    (data / "medications.csv").touch()
    assert stopped(clinguard("run", "--data", data, "--out", out), "medications.csv", "START")
    assert not out.exists() or list(out.iterdir()) == []


def test_unseen_drug_codes_are_named_and_listed(tmp_path, clinguard):
    tables = dataset()
    tables["medications"] = [row | {"CODE": "9999999", "DESCRIPTION": "metformin 850 MG / newdrug 5 MG Oral Tablet"}
                             for row in tables["medications"][:30]]
    code, shown, _ = clinguard("run", "--data", write_folder(tmp_path / "data", **tables), "--out", tmp_path / "out")
    assert code == 0
    assert "named by the text rule: 9999999" in shown
    assert "- Answer: 20\n" in shown and "same patients: yes" in shown


def test_no_metformin_patients(tmp_path, clinguard):
    tables = dataset() | {"medications": []}
    data, out = write_folder(tmp_path / "data", **tables), tmp_path / "out"
    code, shown, _ = clinguard("run", "--data", data, "--out", out)
    assert code == 0 and f"- Answer: {guard.REFUSAL}" in shown and "same patients: yes" in shown
    assert clinguard("verify", "--data", data, "--out", out)[0] == 0
    assert stopped(clinguard("metamorphic", "--data", data), "nothing to compare")


def test_an_answer_under_10_is_never_shown(tmp_path, clinguard):
    tables = dataset()
    tables["observations"] = tables["observations"][:7]
    data, out = write_folder(tmp_path / "data", **tables), tmp_path / "out"
    shown = [clinguard("run", "--data", data, "--out", out), clinguard("verify", "--data", data, "--out", out),
             clinguard("question", "--file", "questions/default.json", "--out", out)]
    assert all(code == 0 and guard.REFUSAL in text for code, text, _ in shown)
    report = json.loads((out / "run_report.json").read_text(encoding="utf-8"))
    assert report["research_question"]["funnel"][-1]["count"] is None


def test_files_with_no_rows(tmp_path, clinguard):
    data = write_folder(tmp_path / "data", patients=[])
    code, shown, _ = clinguard("run", "--data", data, "--out", tmp_path / "out")
    assert code == 0 and guard.REFUSAL in shown
    assert stopped(clinguard("badinputs", "--data", data), "no patient")


def test_commands_before_the_first_run(tmp_path, clinguard):
    empty = tmp_path / "empty"
    empty.mkdir()
    for args in (["question", "--file", "questions/default.json"], ["history"], ["serve"]):
        assert stopped(clinguard(*args, "--out", empty), "run the pipeline first")


def test_output_path_that_is_a_file(tmp_path, clinguard):
    (tmp_path / "out").write_text("mine", encoding="utf-8")
    data = write_folder(tmp_path / "data")
    assert stopped(clinguard("run", "--data", data, "--out", tmp_path / "out"))
    assert (tmp_path / "out").read_text(encoding="utf-8") == "mine"


def test_a_database_error_shows_its_kind_but_not_its_message(monkeypatch, clinguard):
    def broken(*_):
        raise duckdb.ConversionException("could not read PRIVATE-VALUE")
    monkeypatch.setattr(pipeline, "run", broken)
    result = clinguard("run", "--data", "x")
    assert stopped(result, "ConversionException") and "PRIVATE-VALUE" not in result[2]
