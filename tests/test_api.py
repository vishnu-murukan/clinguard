"""The API, the question command and the report, all on one small made-up dataset."""
import json
import re
import sys

import pytest
from fastapi.testclient import TestClient

from clinguard import __main__ as cli
from clinguard import config, guard, question
from clinguard.api import create_app, hide_small_rows
from conftest import Run, write_folder

PEOPLE = 60
LAB = {"lab_code": "4548-4", "lab_unit": "%", "lab_above": 5.7}
METFORMIN = {"diagnosis_code": "44054006", "drug": "metformin", "min_age": 18}


def dataset():
    """Who has what. Only the sizes and overlaps matter."""
    def who(numbers):
        return [f"test-patient-{n:02}" for n in numbers]

    def takes(drug, numbers):
        return [{"PATIENT": p, "CODE": f"made-up-{drug}", "DESCRIPTION": f"{drug} 5 MG Oral Tablet"}
                for p in who(numbers)]

    return {
        "patients": [{"Id": p} for p in who(range(PEOPLE))],
        "conditions": [{"PATIENT": p} for p in who(range(40))],
        "medications": [{"PATIENT": p} for p in who(range(30))]
                       + takes("ninepill", range(50, 59)) + takes("tenpill", range(50, 60))
                       + takes("fiftyfivepill", range(55)) + takes("fiftypill", range(50))
                       + takes("fortythreepill", range(43)) + takes("shiftedpill", range(5, 45)),
        # 20 patients are high after metformin (2015), and 3 more were high only before it.
        "observations": [{"PATIENT": p, "DATE": "2016-01-01T10:00:00Z"} for p in who(range(20))]
                        + [{"PATIENT": p, "DATE": "2014-01-01T10:00:00Z"} for p in who(range(20, 23))],
    }


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    folder = tmp_path_factory.mktemp("api")
    return Run(write_folder(folder / "data", **dataset()), folder / "out")


@pytest.fixture
def start(finished, tmp_path):
    """Start the API. Every start in one test shares a history file, like a restart."""
    return lambda: TestClient(create_app(finished.out, tmp_path / "history.sqlite"))


def refused(response):
    return response.status_code == 403 and response.json() == {"refused": guard.REFUSAL}


# --- Small counts ----------------------------------------------------------

def test_9_refused_and_10_allowed(start):
    api = start()
    assert refused(api.post("/count", json={"drug": "ninepill"}))
    assert api.post("/count", json={"drug": "tenpill"}).json() == {"count": 10}


def test_every_refusal_looks_the_same(start):
    api = start()
    nobody = api.post("/count", json={"drug": "no such drug"})
    nine = api.post("/count", json={"drug": "ninepill"})
    five_left_out = api.post("/count", json={"drug": "fiftyfivepill"})
    three_different = api.post("/count", json=METFORMIN | LAB | {"lab_timing": "any_time"})
    assert all(refused(r) for r in (nobody, nine, five_left_out, three_different))
    assert len({(r.status_code, r.content) for r in (nobody, nine, five_left_out, three_different)}) == 1


def test_10_left_out_is_allowed(start):
    assert start().post("/count", json={"drug": "fiftypill"}).json() == {"count": 50}


# --- History ---------------------------------------------------------------

def test_lab_after_the_drug_then_on_any_date_is_refused(start):
    api = start()
    after = METFORMIN | LAB | {"lab_timing": "after_first_drug_date"}
    assert api.post("/count", json=after).json() == {"count": 20}
    assert refused(api.post("/count", json=METFORMIN | LAB | {"lab_timing": "any_time"}))
    assert api.post("/count", json=after).json() == {"count": 20}  # a repeat is fine


def test_the_default_question_goes_first_on_a_new_store(start):
    """The very first request is one that would block it, and is itself refused."""
    api = start()
    assert refused(api.post("/count", json=METFORMIN | LAB | {"lab_timing": "any_time"}))
    assert api.get("/research-question").json()["count"] == 20


def test_history_survives_an_api_restart(start):
    lab_only = LAB | {"diagnosis_code": "44054006"}  # the 23 patients high on any date
    fifty = {"drug": "fiftypill"}
    assert start().post("/count", json=fifty).json() == {"count": 50}
    assert start().post("/count", json=fifty).json() == {"count": 50}
    assert refused(start().post("/count", json=lab_only))


def test_clearing_history_releases_the_default_question_first(finished, tmp_path):
    guarded = guard.GuardedStore(finished.out, tmp_path / "history.sqlite")
    guarded.count(question.Filters(drug="fiftypill"))
    before = guarded.history_size()
    guarded.clear_history()
    assert guarded.history_size() == before - 1
    assert guarded.count(question.Filters(**METFORMIN, **LAB, lab_timing="any_time")) is None


# --- Funnel ----------------------------------------------------------------

def test_funnel_steps_never_differ_by_a_small_group(finished, tmp_path):
    guarded = guard.GuardedStore(finished.out, tmp_path / "history.sqlite")
    shown = []
    for ask in ({"drug": "shiftedpill", "diagnosis_code": "44054006"}, {"drug": "fiftyfivepill"},
                METFORMIN | LAB, {"drug": "tenpill"} | LAB):
        funnel = guarded.funnel(question.Filters(**ask))
        shown += [step["count"] for step in funnel if step["count"] is not None]
    assert PEOPLE in shown
    for a in shown:
        for b in shown:
            assert a == b or abs(a - b) >= config.MIN_COUNT


def test_a_step_that_leaves_out_a_few_patients_is_hidden(finished, tmp_path):
    guarded = guard.GuardedStore(finished.out, tmp_path / "history.sqlite")
    # 40 are diagnosed and 35 of them took it, so showing both would reveal a group of 5.
    funnel = guarded.funnel(question.Filters(drug="shiftedpill", diagnosis_code="44054006"))
    assert [step["count"] for step in funnel] == [60, 40, None]
    assert guard.funnel_lines(funnel)[-1].split()[0] == "hidden"


def test_funnel_steps_are_remembered(start):
    api = start()
    api.get("/research-question")
    # The funnel showed the 40 diagnosed patients, so these 43 would now reveal 3 people.
    assert refused(api.post("/count", json={"drug": "fortythreepill"}))


# --- Bad requests ----------------------------------------------------------

@pytest.mark.parametrize("body", [
    {"patient_id": "PAT-1"},
    {"drug": "metformin", "sql": "SELECT 1"},
    {"drug": "metformin'; DROP TABLE patients; --"},
    {"drug": "metformin' OR '1'='1"},
    {"diagnosis_code": "44054006 OR 1=1"},
    {"lab_code": "4548-4' UNION SELECT patient_id FROM patients --", "lab_unit": "%", "lab_above": 1},
    {"drug": "metformin", "min_age": 91},
    {"drug": "metformin", "min_age": "18"},
    {"min_age": 18},
    {"lab_code": "4548-4"},
    LAB | {"lab_unit": "mmol/mol"},
    LAB | {"lab_timing": "after_first_drug_date"},
    ["metformin"],
])
def test_bad_request_is_rejected_without_repeating_it(start, body):
    response = start().post("/count", json=body)
    assert response.status_code == 422
    assert set(response.json()) == {"rejected"}
    for text in ("DROP", "UNION", "PAT-1", "SELECT", "1=1"):
        assert text not in response.text


def test_not_a_number_is_rejected(start):
    body = '{"lab_code": "4548-4", "lab_unit": "%", "lab_above": NaN}'
    assert start().post("/count", content=body, headers={"content-type": "application/json"}).status_code == 422


def test_injection_in_a_free_text_unit_is_only_a_value(start):
    body = {"lab_code": "made-up", "lab_unit": "' OR 1=1 --", "lab_above": 0}
    assert refused(start().post("/count", json=body))


# --- What comes out --------------------------------------------------------

def test_no_endpoint_returns_ids_or_dates(start):
    api = start()
    assert set(api.app.openapi()["paths"]) == {"/count", "/research-question", "/quality"}
    text = api.get("/research-question").text + api.get("/quality").text
    assert not re.search(r"(PAT|ENC|STO)-[0-9a-f]{6}|test-patient|\d{4}-\d{2}-\d{2}", text)


def test_quality_hides_small_row_counts():
    rows = {"rows_in": 100, "kept": 97, "rejected": 3, "quarantined": 0, "duplicates_removed": 0}
    report = {"files": {"conditions": rows},
              "rules": [{"rule": "x", "severity": "low", "action": "reject", "rows": {"conditions": 3}}]}
    text = json.dumps(hide_small_rows(report))
    assert "97" not in text and "3" not in text
    assert "fewer than 10" in text


def test_missing_store_is_a_clear_error(tmp_path):
    response = TestClient(create_app(tmp_path, tmp_path / "h.sqlite")).get("/research-question")
    assert response.status_code == 503


def test_question_command_uses_the_same_guard(finished, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(guard.GuardedStore.__init__, "__defaults__", (tmp_path / "history.sqlite",))

    def ask(**filters):
        file = tmp_path / "question.json"
        file.write_text(json.dumps({"question": "How many?"} | filters), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["clinguard", "question", "--file", str(file), "--out", str(finished.out)])
        assert cli.main() == 0
        return capsys.readouterr().out

    assert "Answer: 10\n" in ask(drug="tenpill")
    assert f"Answer: {guard.REFUSAL}" in ask(drug="ninepill")
    # The command's counts are remembered for the API too.
    assert refused(TestClient(create_app(finished.out, tmp_path / "history.sqlite")).post(
        "/count", json=METFORMIN | LAB | {"lab_timing": "any_time"}))


def test_run_report_hides_a_small_answer(run):
    result = run(observations=[{}])  # one patient, who matches the default question
    asked = result.report["research_question"]
    assert asked["answer"] == guard.REFUSAL
    assert all(step["count"] is None for step in asked["funnel"])
    assert asked["pandas_finds_the_same_patients"]


def test_report_rounds_counts_of_people(run):
    people = [{"Id": f"test-patient-{n}", "DRIVERS": "" if n < 14 else f"D{n}00000",
               "PASSPORT": "" if n < 3 else f"P{n}00000"} for n in range(30)]
    blanks = run(patients=people).report["blanks_kept"]["patients"]
    assert blanks["DRIVERS"] == "about 10" and blanks["PASSPORT"] == "fewer than 10"
