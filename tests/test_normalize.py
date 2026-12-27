import csv
import random

import pytest

from clinguard import config
from conftest import PATIENT


def removed(run):
    with open(run.out / "reject_log.csv", encoding="utf-8") as file:
        return [(r["file"], int(r["row_number"]), r["rule"]) for r in csv.DictReader(file)]


# --- Rows that must be removed ---------------------------------------------

@pytest.mark.parametrize("row, rule", [
    ({"DATE": "2020-02-30T10:00:00Z"}, "bad_or_blank_required_date"),
    ({"DATE": "2020-01-01T25:00:00Z"}, "bad_or_blank_required_date"),
    ({"DATE": "01/02/2020"}, "bad_or_blank_required_date"),
    ({"DATE": ""}, "bad_or_blank_required_date"),
    ({"DATE": "1960-05-09T10:00:00Z"}, "date_before_birth"),
    ({"PATIENT": "nobody"}, "unknown_patient"),
    ({"PATIENT": ""}, "unknown_patient"),
    ({"CODE": " "}, "blank_required_field"),
    ({"VALUE": "high"}, "non_numeric_value"),
    ({"VALUE": ""}, "non_numeric_value"),
    ({"VALUE": "nan"}, "non_numeric_value"),
    ({"VALUE": "high", "TYPE": "text"}, "non_numeric_value"),
    ({"UNITS": "furlongs"}, "unknown_or_missing_unit"),
    ({"UNITS": ""}, "unknown_or_missing_unit"),
    ({"CODE": config.ECG_TRACE, "TYPE": "text", "UNITS": ""}, "ecg_trace"),
])
def test_bad_observation_is_removed_and_logged(run, row, rule):
    result = run(observations=[{}, row])
    assert removed(result) == [("observations", 2, rule)]
    assert result.report["files"]["observations"]["kept"] == 1


def test_record_on_the_day_of_birth_is_kept(run):
    assert removed(run(observations=[{"DATE": "1960-05-10T00:00:00Z"}])) == []


def test_conflicting_patient_rows_are_set_aside_with_their_records(run):
    result = run(patients=[PATIENT, PATIENT | {"BIRTHDATE": "1990-01-01"}], observations=[{}])
    assert result.report["files"]["patients"]["quarantined"] == 2
    assert result.count("unknown_patient") == 1


# --- Duplicates ------------------------------------------------------------

def test_exact_duplicates_leave_one_copy(run):
    result = run(observations=[{}, {}, {}])
    assert removed(result) == [("observations", 2, "exact_duplicate"), ("observations", 3, "exact_duplicate")]


def test_same_day_results_are_not_duplicates(run):
    """Same value at another time, and another value at the same time, are both real tests."""
    result = run(observations=[{}, {"DATE": "2016-01-01T11:00:00Z"}, {"VALUE": "6.2"}])
    assert removed(result) == []


# --- Dates and ages --------------------------------------------------------

def test_late_evening_timestamp_keeps_its_date_in_any_time_zone(run):
    result = run(observations=[{"DATE": "2020-01-01T23:30:00Z"}])
    result.con.execute("SET TimeZone = 'Asia/Kolkata'")
    assert result.rows("SELECT CAST(obs_date AS VARCHAR) FROM observations") == [("2020-01-01",)]


@pytest.mark.parametrize("born, on, age", [
    ("2000-06-15", "2018-06-14", 17),
    ("2000-06-15", "2018-06-15", 18),
    ("2000-02-29", "2018-02-28", 17),
    ("2000-02-29", "2018-03-01", 18),
])
def test_age_is_completed_years(run, born, on, age):
    result = run(patients=[PATIENT | {"BIRTHDATE": born}], medications=[{"START": f"{on}T08:00:00Z"}])
    assert result.rows("SELECT age FROM medications") == [(age,)]


def test_stop_before_start_is_kept_with_a_blank_stop(run):
    result = run(medications=[
        {"START": "2015-03-01T10:00:00Z", "STOP": "2015-03-01T09:00:00Z"},
        {"START": "2015-03-01T10:00:00Z", "STOP": "2015-03-02T09:00:00Z"}])
    assert result.count("stop_before_start") == 1
    assert result.rows("SELECT stop_date IS NULL FROM medications ORDER BY row_number") == [(True,), (False,)]


def test_impossible_stop_is_blanked_not_rejected(run):
    result = run(conditions=[{"STOP": "2011-13-01"}])
    assert result.count("bad_optional_date") == 1
    assert result.rows("SELECT stop_date FROM conditions") == [(None,)]


def test_after_death_and_future_records_are_kept_and_flagged(run):
    result = run(patients=[PATIENT | {"DEATHDATE": "2020-01-01"}],
                 observations=[{"DATE": "2020-01-01T10:00:00Z"}, {"DATE": "2020-01-02T10:00:00Z"},
                               {"DATE": "2030-01-01T10:00:00Z"}])
    assert result.rows("SELECT after_death, after_run_date FROM observations ORDER BY row_number") == [
        (False, False), (True, False), (True, True)]


# --- Units -----------------------------------------------------------------

@pytest.mark.parametrize("code, value, unit, new_value, new_unit", [
    (config.HBA1C, "53", "mmol/mol", 7.0, "%"),
    (config.HBA1C, "5.7", "%", 5.7, "%"),
    ("1742-6", "30", "[iU]/L", 30, "U/L"),
    ("33914-3", "90", "mL/min", 90, "mL/min/{1.73_m2}"),
    (config.GLOBULIN, "2.8", "g/L", 2.8, "g/dL"),
    (config.GLOBULIN, "28", "g/L", 2.8, "g/dL"),
    (config.GLOBULIN, "2.8", "g/dL", 2.8, "g/dL"),
    (config.TOTAL_PROTEIN, "70", "g/dL", 7.0, "g/dL"),
    (config.TOTAL_PROTEIN, "20", "g/dL", 2.0, "g/dL"),
    (config.TOTAL_PROTEIN, "7", "g/dL", 7.0, "g/dL"),
    ("1751-7", "45", "g/dL", 45, "g/dL"),  # albumin: the protein rule must not touch it
])
def test_unit_rules(run, code, value, unit, new_value, new_unit):
    result = run(observations=[{"CODE": code, "VALUE": value, "UNITS": unit}])
    assert result.rows("SELECT value_number, unit FROM observations") == [
        (pytest.approx(new_value, abs=0.005), new_unit)]


def test_unusual_lab_value_is_flagged_not_rejected(run):
    result = run(observations=[{"CODE": "38483-4", "VALUE": "80", "UNITS": "mg/dL"}])
    assert result.count("unusual_lab_value") == 1
    assert result.report["files"]["observations"]["kept"] == 1


def test_unlisted_lab_needs_a_single_unit(run):
    new = {"CODE": "made-up-1", "UNITS": "x"}
    assert run(observations=[new, new | {"VALUE": "7"}]).report["lab_codes_not_in_lookup"] == ["made-up-1"]
    mixed = run(observations=[new, new | {"UNITS": "y"}])
    assert mixed.count("unknown_or_missing_unit") == 2


# --- The run as a whole ----------------------------------------------------

def test_report_lists_every_rule_even_at_zero_and_files_reconcile(run):
    result = run(observations=[{}, {}, {"UNITS": "?"}, {"VALUE": "x"}])
    assert [r["rule"] for r in result.report["rules"]] == list(config.RULES)
    assert result.report["files"]["observations"] == {
        "rows_in": 4, "kept": 1, "rejected": 1, "quarantined": 1, "duplicates_removed": 1}


def test_outputs_hold_no_original_ids_or_values(run):
    result = run(
        patients=[PATIENT | {"DEATHDATE": "2001-01-01"}],
        observations=[{"PATIENT": "secret-unknown-id"}, {"VALUE": "secret-value"}, {}],
        medications=[{"CODE": "0", "DESCRIPTION": "Newdrug 5 MG Oral Tablet"}])
    written = "".join(p.read_text(encoding="utf-8") for p in result.out.iterdir() if p.suffix != ".duckdb")
    for private in ("secret-unknown-id", "secret-value", PATIENT["Id"], "999-00-0001", "Testlast", "Example"):
        assert private not in written


def test_row_order_does_not_change_the_clean_data(run):
    rows = [{"VALUE": str(v)} for v in (5, 5, 6, 7, 40)] + [{"VALUE": "50", "UNITS": "mmol/mol"}, {"UNITS": "?"}]
    clean = "SELECT * EXCLUDE (row_number) FROM observations ORDER BY ALL"
    before = run(observations=rows).rows(clean)
    random.Random(1).shuffle(rows)
    assert run(observations=rows).rows(clean) == before
