import pytest

from clinguard import config, ingest, privacy, store
from conftest import PATIENT, SECRET, Run, write_folder

OTHER = {"Id": "test-patient-b", "BIRTHDATE": "1970-02-28", "FIRST": "Otherfirst", "LAST": "Otherlast"}
RECORDS = {
    "patients": [PATIENT | {"DEATHDATE": "2021-03-01"}, OTHER],
    "conditions": [{"STOP": "2012-02-29", "ENCOUNTER": "visit-one"}, {"PATIENT": OTHER["Id"]}],
    "medications": [{"STOP": "2016-03-01T10:00:00Z", "PAYER": "payer-one"}, {"PATIENT": OTHER["Id"]}],
    "observations": [{"ENCOUNTER": "visit-one"}, {"DATE": "2016-02-29T23:30:00Z", "VALUE": "7"},
                     {"PATIENT": OTHER["Id"], "DATE": "2015-03-02T10:00:00Z"}],
}
DATES = {"patients": ["birth_date", "death_date"], "conditions": ["start_date", "stop_date"],
         "medications": ["start_date", "stop_date"], "observations": ["obs_date"]}


# --- Made-up IDs -----------------------------------------------------------

def ids(run):
    return {table: run.private(f"SELECT DISTINCT {columns} FROM {table} ORDER BY ALL") for table, columns in {
        "patients": "patient_id, name_id, address_id, ssn_id",
        "medications": "patient_id, payer_id", "observations": "patient_id, encounter_id"}.items()}


def test_same_secret_gives_the_same_ids_and_a_new_one_changes_them_all(run):
    first, again = ids(run(**RECORDS)), ids(run(**RECORDS))
    assert first == again
    other = ids(run(secret=b"another made-up secret for tests", **RECORDS))
    for table in first:
        old = {value for row in first[table] for value in row if value}
        new = {value for row in other[table] for value in row if value}
        assert old and new and not old & new


def test_ids_link_the_tables(run):
    result = run(**RECORDS)
    assert result.private("""SELECT count(*) FROM observations o JOIN conditions c
                             USING (patient_id, encounter_id)""") == [(1,)]
    for table in ("conditions", "medications", "observations"):
        assert result.private(f"SELECT count(*) FROM {table} ANTI JOIN patients USING (patient_id)") == [(0,)]


def test_the_same_value_gets_a_different_id_for_each_kind():
    disguise = privacy.Disguise(SECRET)
    made_up = {disguise.made_up_id(kind, "123").split("-")[1] for kind in ("PAT", "ENC", "SSN")}
    assert len(made_up) == 3


# --- Date shifting ---------------------------------------------------------

def test_every_date_of_a_patient_moves_by_the_same_days(run):
    def dates(result):
        return {(table, column, patient, n): day for table, columns in DATES.items() for column in columns
                for n, (patient, day) in enumerate(result.private(
                    f"SELECT patient_id, {column} FROM {table} ORDER BY patient_id, {column}")) if day}

    before, after = dates(run(shift_dates=False, **RECORDS)), dates(run(**RECORDS))
    assert before.keys() == after.keys()
    moves = {}
    for key in before:
        moves.setdefault(key[2], set()).add((after[key] - before[key]).days)
    assert len(moves) == 2
    for patient, days in moves.items():
        assert len(days) == 1, "gaps between dates changed"
        assert days != {0}
    # The test itself must cover every date column.
    assert {key[:2] for key in before} == {(t, c) for t, columns in DATES.items() for c in columns}


def test_shift_is_never_zero_and_stays_in_range():
    disguise = privacy.Disguise(SECRET)
    shifts = {disguise.day_shift(str(n)) for n in range(20_000)}
    assert shifts == set(range(-config.MAX_SHIFT_DAYS, config.MAX_SHIFT_DAYS + 1)) - {0}


def test_ages_come_from_the_real_dates(run):
    """Whatever the shift does around a leap day, the stored age must not move."""
    for secret in (SECRET, b"another made-up secret for tests"):
        result = run(secret=secret, patients=[PATIENT | {"BIRTHDATE": "2000-02-29"}],
                     observations=[{"DATE": "2018-02-28T10:00:00Z"}, {"DATE": "2018-03-01T10:00:00Z"}])
        assert result.private("SELECT age FROM observations ORDER BY obs_date") == [(17,), (18,)]


# --- Ages of 90 and over ---------------------------------------------------

def test_exact_age_over_90_cannot_be_worked_out(run):
    result = run(patients=[PATIENT | {"BIRTHDATE": "1920-01-01", "DEATHDATE": "2016-01-01"}],
                 conditions=[{"START": "2000-01-01", "STOP": "2014-01-01"}],
                 observations=[{"DATE": "2009-12-31T10:00:00Z"}, {"DATE": "2010-01-01T10:00:00Z"},
                               {"DATE": "2015-01-01T09:00:00Z"}, {"DATE": "2015-01-01T10:00:00Z"}])
    assert result.private("SELECT birth_date, death_date, died, aged_90_plus FROM patients") == [
        (None, None, True, True)]
    assert result.private("SELECT start_date IS NULL, stop_date, age FROM conditions") == [(False, None, 80)]
    assert result.private("SELECT obs_date IS NULL, day_after_90, age FROM observations ORDER BY ALL") == [
        (False, 0, 89), (True, 1, 90), (True, 2, 90), (True, 2, 90)]


@pytest.mark.parametrize("patient, left_out", [
    ({"BIRTHDATE": "1936-12-27"}, True),   # 90 today, no death recorded
    ({"BIRTHDATE": "1936-12-28"}, False),  # 90 tomorrow
    ({"BIRTHDATE": "1920-01-01", "DEATHDATE": "2009-12-31"}, False),  # died at 89
    ({"BIRTHDATE": "1920-01-01", "DEATHDATE": "2010-01-01"}, True),   # died at 90
])
def test_birth_date_is_left_out_from_90(run, patient, left_out):
    result = run(patients=[PATIENT | patient])
    assert result.private("SELECT birth_date IS NULL FROM patients") == [(left_out,)]


# --- What is on disk -------------------------------------------------------

def test_out_holds_only_the_expected_files_and_no_identifying_columns(run):
    result = run(**RECORDS)
    assert {path.name for path in result.out.iterdir()} == {
        "private.duckdb", "run_report.json", "run_report.md", "reject_log.csv", "change_log.csv"}
    con = store.open_store(result.out)
    names = {name for columns in store.columns(con).values() for name in columns}
    con.close()
    assert not names & {"ssn", "drivers", "passport", "first_name", "last_name", "address", "city", "state",
                        "county", "zip", "lat", "lon", "birthplace", "row_number"}


def test_out_folder_with_other_files_is_refused(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ingest.DataError, match="did not make"):
        Run(write_folder(tmp_path / "data"), out)
    assert [path.name for path in out.iterdir()] == ["notes.txt"]


def test_secret_is_made_once_and_a_damaged_one_is_refused(tmp_path):
    path = tmp_path / "state" / "secret.key"
    secret = privacy.load_secret(path)
    assert len(secret) == 32
    assert privacy.load_secret(path) == secret
    path.write_text("abc", encoding="ascii")
    with pytest.raises(ingest.DataError) as error:
        privacy.load_secret(path)
    assert "abc" not in str(error.value)
