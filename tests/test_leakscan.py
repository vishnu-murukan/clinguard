"""Plant fake leaks and prove that the scan catches them, without repeating them."""
import json
import shutil

import duckdb
import pytest

from clinguard import ingest
from clinguard.leakscan import LeakScanner
from conftest import PATIENT, SECRET, Run, write_folder

PERSON = PATIENT | {"SSN": "999-11-2222", "DRIVERS": "S99900011", "PASSPORT": "X9990001X",
                    "FIRST": "Zelda123", "LAST": "White456", "ADDRESS": "77 Invented Lane"}
RECORDS = {"patients": [PERSON], "conditions": [{"ENCOUNTER": "visit-number-one"}],
           "medications": [{"PAYER": "payer-number-one"}], "observations": [{}, {"PATIENT": "unknown-person"}]}
LEAKS = [PERSON["Id"], "visit-number-one", "payer-number-one", "unknown-person", PERSON["SSN"], PERSON["DRIVERS"],
         PERSON["PASSPORT"], PERSON["ADDRESS"], "Zelda123 White456", "zelda white", "White, Zelda", SECRET.hex()]


@pytest.fixture(scope="module")
def finished_run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("leaks")
    result = Run(write_folder(folder / "data", **RECORDS), folder / "out")
    assert result.report["leak_scan"]["leaks"] == {}
    return result


@pytest.fixture
def out(finished_run, tmp_path):
    """A fresh copy of clean output files, so each test plants its leak in its own copy."""
    return shutil.copytree(finished_run.out, tmp_path / "out")


@pytest.fixture
def scan(finished_run, out):
    return lambda: LeakScanner(finished_run.con, SECRET).scan(out)["leaks"]


@pytest.mark.parametrize("value", LEAKS)
def test_leak_in_a_report_is_caught(out, scan, value):
    path = out / "run_report.json"
    path.write_text(json.dumps({"note": f"seen {value} today"}), encoding="utf-8")
    assert scan() == {"run_report.json": 1}


@pytest.mark.parametrize("value", LEAKS)
def test_leak_in_a_log_is_caught(out, scan, value):
    with open(out / "reject_log.csv", "a", encoding="utf-8") as file:
        file.write(f'observations,9,rule,"about {value}",reject\n')
    assert scan() == {"reject_log.csv.reason": 1}


@pytest.mark.parametrize("value", LEAKS)
def test_leak_in_the_private_store_is_caught(out, scan, value):
    con = duckdb.connect(str(out / "private.duckdb"))
    con.execute("UPDATE conditions SET description = 'x' || ? || 'x'", [value])
    con.execute("UPDATE medications SET patient_id = ?", [value])
    con.close()
    assert scan() == {
        "private.duckdb conditions.description": 1, "private.duckdb medications.patient_id": 1}


def test_leak_in_an_unquoted_or_extra_csv_field_is_caught(out, scan):
    with open(out / "reject_log.csv", "a", encoding="utf-8") as file:
        file.write(f"observations,9,rule,reason,reject,{PERSON['SSN']}\n")
    assert scan() == {"reject_log.csv.extra": 1}


def test_leak_in_the_source_text_stops_the_run_and_writes_nothing(tmp_path):
    """A real way to leak: someone typed a patient's name into a diagnosis."""
    out = tmp_path / "out"
    folder = write_folder(tmp_path / "data", **RECORDS | {
        "conditions": [{"DESCRIPTION": "Diabetes, see Zelda123 White456"}]})
    with pytest.raises(ingest.DataError, match="conditions.description") as error:
        Run(folder, out)
    assert "Zelda" not in str(error.value)
    assert list(out.iterdir()) == []


def test_name_that_is_also_a_word_is_reported_but_does_not_fail(tmp_path):
    result = Run(write_folder(tmp_path / "data", **RECORDS | {
        "observations": [{"DESCRIPTION": "White oak IgE"}]}), tmp_path / "out")
    scan = result.report["leak_scan"]
    assert scan["leaks"] == {}
    assert scan["possible_name_words"] == {"private.duckdb observations.description": 1}
