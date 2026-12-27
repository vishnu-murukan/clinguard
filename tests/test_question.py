"""Every case runs through both versions of the question, SQL and pandas."""
import ast
import json
import os
import time
from pathlib import Path

import pytest

from clinguard import ingest, pipeline, question, verify
from conftest import PATIENT, SECRET, Run, write_folder

ME = {PATIENT["Id"]}  # turned into the made-up ID before comparing
NOBODY = set()
DIABETES = [{}]
FIRST_DOSE = [{"START": "2020-01-01T10:00:00Z"}]
HIGH_LATER = [{"DATE": "2020-01-02T10:00:00Z", "VALUE": "5.8"}]


@pytest.fixture
def ask(tmp_path):
    """Returns the patients found, after checking both versions found the same ones."""
    def _ask(time_zone="UTC", file=question.DEFAULT_FILE, **files):
        files = {"conditions": DIABETES, "medications": FIRST_DOSE, "observations": HIGH_LATER} | files
        folder = write_folder(tmp_path / "data", **files)
        run = Run(folder, tmp_path / "out", time_zone)
        every_way = pipeline.check(folder, run.out, file, SECRET)  # shifted, unshifted and pandas
        from_pandas = verify.cohort(folder, file)
        made_up = {run.disguise.made_up_id("PAT", patient) for patient in from_pandas}
        assert all(patients == made_up for patients in every_way.values())
        return from_pandas
    return _ask


@pytest.fixture
def ist_machine(monkeypatch):
    """Set the computer's clock to India time, where the system allows it."""
    monkeypatch.setenv("TZ", "IST-5:30" if os.name == "nt" else "Asia/Kolkata")
    if hasattr(time, "tzset"):
        time.tzset()
    yield
    monkeypatch.undo()
    if hasattr(time, "tzset"):
        time.tzset()


# --- Boundaries ------------------------------------------------------------

@pytest.mark.parametrize("taken, found", [
    ("2019-12-31T10:00:00Z", NOBODY),
    ("2020-01-01T09:00:00Z", NOBODY),
    ("2020-01-01T11:00:00Z", NOBODY),  # same day, later hour
    ("2020-01-02T00:00:00Z", ME),
])
def test_lab_must_be_on_a_later_day(ask, taken, found):
    assert ask(observations=[{"DATE": taken, "VALUE": "9"}]) == found


@pytest.mark.parametrize("value, unit, found", [
    ("5.7", "%", NOBODY),
    ("5.70", "%", NOBODY),
    ("5.71", "%", ME),
    ("38.785", "mmol/mol", NOBODY),  # converts to 5.7 once rounded
    ("39", "mmol/mol", ME),
    ("39", "unknown", NOBODY),
])
def test_lab_must_be_strictly_above_the_cutoff(ask, value, unit, found):
    assert ask(observations=[{"DATE": "2020-01-02T10:00:00Z", "VALUE": value, "UNITS": unit}]) == found


@pytest.mark.parametrize("born, found", [
    ("2002-01-01", ME),      # turns 18 on the first metformin date
    ("2002-01-02", NOBODY),  # one day younger
])
def test_age_on_the_first_drug_date(ask, born, found):
    assert ask(patients=[PATIENT | {"BIRTHDATE": born}]) == found


@pytest.mark.parametrize("dose, lab, found", [
    # 23:30 UTC is already the next day in India. It must still count as the same day.
    ("2020-01-01T10:00:00Z", "2020-01-01T23:30:00Z", NOBODY),
    # In India both of these fall on 2 January. As written they are a day apart.
    ("2020-01-01T23:30:00Z", "2020-01-02T05:00:00Z", ME),
])
def test_late_evening_on_a_machine_in_india(ask, ist_machine, dose, lab, found):
    assert ask(time_zone="Asia/Kolkata", medications=[{"START": dose}],
               observations=[{"DATE": lab, "VALUE": "9"}]) == found


# --- Cohort rules ----------------------------------------------------------

def test_first_dose_is_the_earliest_of_any_metformin_row(ask):
    combination = {"CODE": "made-up", "START": "2019-01-01T10:00:00Z",
                   "DESCRIPTION": "Metformin hydrochloride 500 MG / sitagliptin 50 MG Oral Tablet"}
    lab = [{"DATE": "2019-06-01T10:00:00Z"}]
    assert ask(observations=lab) == NOBODY
    assert ask(medications=FIRST_DOSE + [combination], observations=lab) == ME


def test_age_uses_the_first_dose_not_a_later_one(ask):
    assert ask(patients=[PATIENT | {"BIRTHDATE": "2002-06-01"}],
               medications=FIRST_DOSE + [{"START": "2021-01-01T10:00:00Z"}],
               observations=[{"DATE": "2021-02-01T10:00:00Z"}]) == NOBODY


def test_diagnosis_counts_from_any_date_but_must_exist(ask):
    assert ask(conditions=[{"START": "2024-01-01"}]) == ME
    assert ask(conditions=[{"CODE": "1"}]) == NOBODY


def test_each_patient_is_judged_on_their_own_records(ask):
    other = {"Id": "test-patient-b"}
    assert ask(patients=[PATIENT, other], conditions=[{}, {"PATIENT": other["Id"]}],
               medications=FIRST_DOSE + [FIRST_DOSE[0] | {"PATIENT": other["Id"]}]) == ME


@pytest.mark.parametrize("lab, found", [
    ("2020-01-01T23:00:00Z", NOBODY),
    ("2020-01-02T10:00:00Z", ME),
    ("2019-12-31T10:00:00Z", NOBODY),
])
@pytest.mark.parametrize("born", ["1925-06-01", "1930-01-01", "1930-01-02"])
def test_day_order_still_works_at_90_or_over(ask, born, lab, found):
    """94, exactly 90 and turning 90 the day after the first dose: some dates are left out."""
    assert ask(patients=[PATIENT | {"BIRTHDATE": born}], observations=[{"DATE": lab, "VALUE": "9"}]) == found


@pytest.mark.parametrize("born, min_age, found", [
    ("1930-01-01", 90, ME),      # 90 on the first dose
    ("1930-01-02", 90, NOBODY),  # 89 on the first dose and 90 at the lab the next day
    ("1930-01-02", 89, ME),      # the same patient crosses 90 between dose and lab
    ("1920-01-01", 90, ME),      # 100, stored as 90
])
def test_age_filter_around_90(ask, tmp_path, born, min_age, found):
    assert ask(file=edited(tmp_path, min_age=min_age), patients=[PATIENT | {"BIRTHDATE": born}]) == found


# --- The question file and the check itself --------------------------------

def edited(tmp_path, **changes):
    path = tmp_path / "question.json"
    path.write_text(json.dumps(json.loads(question.DEFAULT_FILE.read_text(encoding="utf-8")) | changes),
                    encoding="utf-8")
    return path


def test_editing_the_file_changes_the_question(ask, tmp_path):
    assert ask(file=edited(tmp_path, lab_above=6)) == NOBODY
    assert ask(file=edited(tmp_path, min_age=70)) == NOBODY
    assert ask(file=edited(tmp_path, drug="insulin")) == NOBODY
    early = [{"DATE": "2019-01-01T10:00:00Z"}]
    assert ask(file=edited(tmp_path, lab_timing="any_time"), observations=early) == ME


def test_filters_are_optional_in_both_versions(ask, tmp_path):
    def only(name, **filters):
        path = tmp_path / name
        path.write_text(json.dumps({"question": "test"} | filters), encoding="utf-8")
        return path

    other = {"Id": "test-patient-b"}
    both = [PATIENT, other]
    lab = {"lab_code": "4548-4", "lab_unit": "%", "lab_above": 5}
    assert ask(file=only("a.json"), patients=both) == ME | {other["Id"]}
    assert ask(file=only("b.json", diagnosis_code="44054006"), patients=both) == ME
    assert ask(file=only("c.json", drug=" Metformin "), patients=both) == ME
    assert ask(file=only("d.json", **lab), patients=both, medications=[]) == ME


@pytest.mark.parametrize("changes", [
    {"min_age": "18"}, {"min_age": True}, {"lab_timing": "sometimes"},
    {"lab_unit": "mmol/mol"}, {"extra": 1}, {"min_age": 91}, {"min_age": -1}, {"min_age": 18.5},
    {"lab_above": "5.7"}, {"lab_above": float("nan")}, {"lab_code": None}, {"drug": None},
    {"drug": "metformin'; DROP TABLE patients; --"}, {"diagnosis_code": "1 OR 1=1"}, {"question": ""},
])
def test_bad_question_file_is_refused(tmp_path, changes):
    with pytest.raises(ingest.DataError):
        question.load(edited(tmp_path, **changes))


def test_pandas_version_shares_no_code_with_the_project():
    tree = ast.parse(Path(verify.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {"." * node.level + (node.module or "") for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom)}
    assert imported == {"json", "re", "pathlib", "numpy", "pandas"}
