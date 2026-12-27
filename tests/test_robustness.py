"""The bad input and metamorphic commands on made-up data, and proof that they can fail."""
import tempfile

import pytest

from clinguard import __main__ as cli
from clinguard import badinputs, config, metamorphic
from conftest import write_folder


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    """60 patients. The first 30 match the default question, and every highest value is different."""
    people = [f"test-patient-{n:02}" for n in range(60)]
    return write_folder(
        tmp_path_factory.mktemp("robust") / "data",
        patients=[{"Id": p, "SSN": f"999-00-{n:04}"} for n, p in enumerate(people)],
        conditions=[{"PATIENT": p} for p in people[:30]],
        medications=[{"PATIENT": p} for p in people[:30]],
        observations=[{"PATIENT": p, "DATE": f"2016-01-{day}T10:00:00Z", "VALUE": f"{6 + n / 20 + day / 1000:.2f}"}
                      for n, p in enumerate(people) for day in (10, 20)])


@pytest.fixture(autouse=True)
def own_folders(tmp_path, monkeypatch):
    """Temporary folders go here, and any use of the real key or history would fail loudly."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    for name in ("SECRET_FILE", "HISTORY_FILE", "DEMO_SECRET_FILE", "DEMO_HISTORY_FILE"):
        monkeypatch.setattr(config, name, tmp_path / "must-not-exist" / name)
    yield
    assert list(temp.iterdir()) == [], "a temporary sample was left behind"
    assert not (tmp_path / "must-not-exist").exists(), "the main key or history was used"


def test_all_bad_inputs_pass_and_print_no_ids(data, capsys):
    assert cli_run("badinputs", data) == 0
    shown = capsys.readouterr().out
    assert shown.count("PASS") == 8 and "FAIL" not in shown
    assert "test-patient" not in shown and "PAT-" not in shown and "999-00" not in shown


def test_badinputs_exits_with_an_error_when_a_case_fails(data, capsys, monkeypatch):
    monkeypatch.setattr(config, "UNIT_RULES", [r for r in config.UNIT_RULES if r.written != "mmol/mol"])
    assert cli_run("badinputs", data) == 1
    assert capsys.readouterr().out.count("FAIL") == 1


def test_bad_query_cases_fail_without_the_guard(data, capsys, monkeypatch):
    monkeypatch.setattr(config, "MIN_COUNT", 1)
    monkeypatch.setattr(badinputs, "_row_cases", with_normal_guard(badinputs._row_cases, monkeypatch))
    assert cli_run("badinputs", data) == 1


def with_normal_guard(cases, monkeypatch):
    """Rows are not what this test is about; build the store with the usual limit."""
    def wrapped(*args):
        monkeypatch.setattr(config, "MIN_COUNT", 10)
        results = cases(*args)
        monkeypatch.setattr(config, "MIN_COUNT", 1)
        return results
    return wrapped


def test_metamorphic_changes_all_pass(data, capsys):
    assert cli_run("metamorphic", data) == 0
    shown = capsys.readouterr().out
    assert shown.count("PASS") == 5 and "FAIL" not in shown
    assert "test-patient" not in shown and "PAT-" not in shown


def test_metamorphic_exits_with_an_error_when_the_answer_changes(data, capsys, monkeypatch):
    """Swap one matching patient's results for another's: the set changes."""
    def lose_a_patient(tables):
        lost = tables["conditions"][0]["PATIENT"]
        return tables | {"observations": [r for r in tables["observations"] if r["PATIENT"] != lost]}

    monkeypatch.setattr(metamorphic, "_shuffle", lose_a_patient)
    assert cli_run("metamorphic", data) == 1
    assert "FAIL same set of patients" in capsys.readouterr().out


def test_sample_is_deleted_when_the_run_breaks(data, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("stop")
    monkeypatch.setattr(badinputs.pipeline, "run", broken)
    with pytest.raises(RuntimeError):
        badinputs.run(str(data))  # own_folders checks that nothing is left


def cli_run(command, data):
    return {"badinputs": badinputs, "metamorphic": metamorphic}[command].main(str(data))


def test_commands_are_wired_up():
    parser = cli.build_parser()
    for command in ("badinputs", "metamorphic"):
        assert parser.parse_args([command, "--data", "x"]).data == "x"
