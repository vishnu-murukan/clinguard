"""The simulator on made-up data, and proof that it notices a broken guard."""
import json
import random
import tempfile
from pathlib import Path

import pytest

import clinguard
from clinguard import __main__ as cli
from clinguard import api, attack, config, guard, ingest
from clinguard.attack import Claim
from conftest import write_folder


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    """140 invented patients with random conditions, drugs, ages and labs."""
    pick = random.Random(4)
    tables = {"patients": [], "conditions": [], "medications": [], "observations": []}
    for n in range(140):
        owner = {"PATIENT": f"test-patient-{n:03}"}
        tables["patients"].append({"Id": owner["PATIENT"], "SSN": f"999-00-{n:04}",
                                   "BIRTHDATE": f"{pick.randint(1928, 1990)}-01-01"})
        sick = pick.random() < 0.7
        if sick:
            tables["conditions"] += [owner | {"CODE": code} for code in ("59621000", "44054006")]
        if pick.random() < 0.95:  # so only a few of the sick are not on metformin
            tables["medications"].append(owner)
        if pick.random() < 0.8:
            tables["medications"].append(owner | {
                "CODE": "made-up", "DESCRIPTION": "lisinopril 10 MG Oral Tablet"})
        tables["observations"] += [
            owner | {"DATE": "2016-01-01T10:00:00Z", "VALUE": f"{pick.uniform(4.5, 11):.1f}"},
            owner | {"DATE": "2016-01-01T10:00:00Z", "CODE": "8480-6", "UNITS": "mm[Hg]",
                     "VALUE": f"{pick.uniform(95, 185):.0f}"}]
    return str(write_folder(tmp_path_factory.mktemp("attack") / "data", **tables))


@pytest.fixture(autouse=True)
def own_folders(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    for name in ("SECRET_FILE", "HISTORY_FILE", "DEMO_SECRET_FILE", "DEMO_HISTORY_FILE"):
        monkeypatch.setattr(config, name, tmp_path / "must-not-exist" / name)
    yield
    assert list(temp.iterdir()) == [], "a temporary sample was left behind"
    assert not (tmp_path / "must-not-exist").exists(), "the main key or history was used"


def results(text):
    return [line.split("Result: ")[1].strip("*") for line in text.splitlines() if "**Result:" in line]


def test_attacks_work_without_the_guard_and_are_blocked_with_it(data, tmp_path, capsys):
    assert attack.main(data, str(tmp_path / "out")) == 0
    report = (tmp_path / "out" / attack.REPORT_NAME).read_text(encoding="utf-8")
    assert report in capsys.readouterr().out
    assert results(report)[:5] == ["BLOCKED"] * 5
    off = [line for line in report.splitlines() if "**Guard off:**" in line]
    assert [attack.SMALL_GROUP in line for line in off] == [True, True, True, True, False, True]
    assert report.count("failed with the guard off too") == 1  # guessing and injection
    assert "Known limit:" in report and "Fix:" in report
    results_file = (tmp_path / "out" / attack.RESULTS_NAME).read_text(encoding="utf-8")
    assert [(row["guard_off"], row["guard_on"]) for row in json.loads(results_file)] == [
        (True, False)] * 4 + [(False, False), (True, True)]
    assert "test-patient" not in results_file and "PAT-" not in results_file
    assert api.GuardedStore is guard.GuardedStore  # the guard is back in place
    assert "test-patient" not in report and "PAT-" not in report and "999-00" not in report


def test_a_broken_guard_is_noticed(data, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(guard.History, "_release", lambda self, con, patients, everyone: len(patients))
    assert attack.main(data, str(tmp_path / "out")) == 1
    assert results(capsys.readouterr().out)[:4] == ["GOT THROUGH"] * 4


def test_a_report_with_a_leak_is_not_saved(data, tmp_path, monkeypatch):
    monkeypatch.setattr(attack, "_report", lambda scores: "seen test-patient-001, test-patient-002" + " " + ", ".join(
        f"test-patient-{n:03}" for n in range(140)))
    with pytest.raises(ingest.DataError, match="leak scan"):
        attack.run(data, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_claim_counts_only_if_it_singles_out_a_small_real_group():
    groups = {"all": set(range(50)), "most": set(range(45)), "other": set(range(5, 50))}

    def patients(ask):
        return groups[ask["g"]]

    def claim(size, *parts):
        return attack._claim_is_true(Claim([(sign, {"g": g}) for sign, g in parts], size), patients)

    assert claim(5, (1, "all"), (-1, "most"))
    assert not claim(4, (1, "all"), (-1, "most"))      # wrong size
    assert not claim(50, (1, "all"))                   # not small
    assert not claim(0, (1, "most"), (-1, "other"))    # same size, different people


def test_guard_off_exists_only_in_the_simulator(tmp_path):
    source = Path(clinguard.__file__).parent
    assert [path.name for path in source.glob("*.py") if "NoGuard" in path.read_text(encoding="utf-8")] == ["attack.py"]
    schema = str(api.create_app(tmp_path, tmp_path / "h.sqlite").openapi()).lower()
    assert not [word for word in ("guard", "disable", "unsafe") if word in schema.replace("clinguard", "")]
    commands = cli.build_parser()._subparsers._group_actions[0].choices.values()
    options = {option for command in commands for action in command._actions for option in action.option_strings}
    assert options == {"-h", "--help", "--data", "--out", "--file", "--port", "--clear"}
    assert not [name for name in dir(config) if "OFF" in name or "DISABLE" in name]
