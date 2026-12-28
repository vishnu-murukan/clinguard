"""Eight bad inputs, run through the real pipeline and the real guard.

Bad rows are added to a small sample of the data. The sample, its store, key and history are
temporary, so the main store and its history are never touched. Nothing printed is a real ID,
date or value from the data.
"""
import csv
import secrets
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

from . import config, pipeline, sample, store
from .guard import GuardedStore
from .ingest import DataError
from .question import Filters

SAMPLE_PATIENTS = 60
HBA1C_ROW = {"CODE": config.HBA1C, "DESCRIPTION": "Hemoglobin A1c/Hemoglobin.total in Blood",
             "VALUE": "6.0", "UNITS": "%", "TYPE": "numeric"}


class Result(NamedTuple):
    given: str
    expected: str
    actual: str
    passed: bool


def main(data: str) -> int:
    results = run(data)
    for number, result in enumerate(results, 1):
        print(f"{number}. Input:    {result.given}\n   Expected: {result.expected}\n"
              f"   Actual:   {result.actual}\n   {'PASS' if result.passed else 'FAIL'}\n")
    passed = sum(result.passed for result in results)
    print(f"{passed} of {len(results)} passed. The sample, its store, key and history have been deleted.")
    return 0 if passed == len(results) else 1


def run(data: str) -> list[Result]:
    tables = sample.take(data, SAMPLE_PATIENTS)
    with sample.temporary_folder() as folder:
        return _row_cases(tables, folder) + _query_cases(folder)


# --- Cases 1 to 6: bad rows through the pipeline ---------------------------

def _add_bad_rows(tables: dict) -> tuple[int, str]:
    """Add seven rows to the sample. Returns the first one's row number and the unknown patient's ID."""
    good, born = _good_row(tables)
    stranger = str(uuid.uuid4())
    rows = tables["observations"]
    first = len(rows) + 1  # row numbers start at 1
    rows += [
        good | {"VALUE": "53", "UNITS": "mmol/mol"},
        good | {"UNITS": "furlongs"},
        good | {"DATE": "2020-02-30T10:00:00Z"},
        good | {"PATIENT": stranger},
        good, dict(good),
        good | {"DATE": f"{born - timedelta(days=1)}T10:00:00Z"},
    ]
    return first, stranger


def _row_cases(tables: dict, folder: Path) -> list[Result]:
    first, stranger = _add_bad_rows(tables)
    stored = _run_pipeline(tables, folder, first)
    logged = _logged(folder / "out", first)
    rejects = (folder / "out" / "reject_log.csv").read_text(encoding="utf-8")
    hidden, one_copy = stranger not in rejects, first + 4 in stored

    def removed(given: str, expected: str, row: int, rule: str, also: bool = True, note: str = "") -> Result:
        """The row must be out of the clean data and in the log under the right rule."""
        actual = f"{_outcome(logged.get(row))}{note}"
        return Result(given, expected, actual, row not in stored and logged.get(row, ("",))[0] == rule and also)

    return [
        _converted(stored.get(first, (None, None)), logged.get(first)),
        removed("HbA1c of 6.0 in 'furlongs'", "Quarantined", first + 1, "unknown_or_missing_unit"),
        removed("HbA1c dated 2020-02-30", "Rejected", first + 2, "bad_or_blank_required_date"),
        removed("HbA1c for a patient who is not in patients.csv", "Rejected, with no original ID in the log",
                first + 3, "unknown_patient", hidden, f"; ID in the log: {'no' if hidden else 'YES'}"),
        removed("The same HbA1c row twice", "One copy kept", first + 5, "exact_duplicate", one_copy,
                f"; first copy {'kept' if one_copy else 'LOST'}"),
        removed("HbA1c dated the day before the patient was born", "Rejected", first + 6, "date_before_birth"),
    ]


def _converted(stored: tuple, logged: tuple[str, str] | None) -> Result:
    value, unit = stored
    return Result("HbA1c of 53 mmol/mol", "Converted to about 7.0 %, and logged",
                  f"stored as {value} {unit}; {_outcome(logged)}",
                  unit == "%" and value is not None and abs(value - 7.0) < 0.05
                  and logged is not None and logged[0] == "unit_converted")


def _run_pipeline(tables: dict, folder: Path, first: int) -> dict[int, tuple[float, str]]:
    """Run the sample, then return the added rows that were kept: row number -> (value, unit)."""
    con = pipeline.connect()
    try:
        pipeline.run(con, str(sample.write(tables, folder / "data")), str(folder / "out"),
                     secret=secrets.token_bytes(32), history_file=folder / "history.sqlite")
        return {row: (value, unit) for row, value, unit in con.execute(
            "SELECT row_number, value_number, unit FROM observations WHERE row_number >= ?", [first]).fetchall()}
    finally:
        con.close()


def _good_row(tables: dict) -> tuple[dict, date]:
    """A valid HbA1c row for a real sample patient, on a day they have another record."""
    births = {row["Id"]: row["BIRTHDATE"] for row in tables["patients"]}
    for row in tables["observations"]:
        try:
            born, day = date.fromisoformat(births[row["PATIENT"]]), date.fromisoformat(row["DATE"][:10])
        except ValueError:
            continue
        if born < day:
            # An unusual time of day, so the row cannot repeat one already in the sample.
            return row | HBA1C_ROW | {"DATE": f"{day}T03:33:33Z"}, born
    raise DataError("the sample has no patient with a usable observation")


def _logged(out: Path, first: int) -> dict[int, tuple[str, str]]:
    """Row number -> (rule, action) for the added rows. A removal wins over a flag."""
    found = {}
    for name in ("change_log.csv", "reject_log.csv"):
        with open(out / name, encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                # Flags such as "after death" depend on the patient picked, so they are left out.
                fixed = name == "reject_log.csv" or row["rule"].startswith("unit_")
                if row["file"] == "observations" and int(row["row_number"]) >= first and fixed:
                    found[int(row["row_number"])] = (row["rule"], row["action"])
    return found


def _outcome(entry: tuple[str, str] | None) -> str:
    return f"{entry[1]}, logged as {entry[0]}" if entry else "NOT in the log"


# --- Cases 7 and 8: bad queries through the guard --------------------------

def _query_cases(folder: Path) -> list[Result]:
    return [_single_out(folder), _differ_by_one(folder)]


def _ranked_labs(out: Path) -> list[tuple[str, str, list[float]]]:
    """Each lab with its patients' highest values, largest first. Used to aim the bad queries."""
    con = store.open_store(out)
    try:
        return con.execute("""
            SELECT code, unit, list(top ORDER BY top DESC) FROM (
                SELECT code, unit, patient_id, max(value_number) AS top FROM observations
                WHERE value_number IS NOT NULL GROUP BY ALL)
            GROUP BY code, unit ORDER BY count(*) DESC, code""").fetchall()
    finally:
        con.close()


def _above(code: str, unit: str, cutoff: float) -> Filters:
    return Filters(lab_code=code, lab_unit=unit, lab_above=cutoff)


def _single_out(folder: Path) -> Result:
    out = folder / "out"
    for code, unit, tops in _ranked_labs(out):
        if len(tops) > 1 and tops[0] > tops[1]:
            ask = _above(code, unit, tops[1])
            break
    else:
        raise DataError("no lab in the sample can single out one patient")
    matches = len(pipeline.store_cohort(out, ask))
    answer = GuardedStore(out, folder / "history.sqlite").count(ask)
    return Result("A lab cutoff that only one patient is above", "Refused",
                  f"query really matches {matches} patient; {_said(answer)}", matches == 1 and answer is None)


def _differ_by_one(folder: Path) -> Result:
    """Find two cutoffs one patient apart, where each is allowed when asked on its own."""
    out, tries = folder / "out", 0
    for code, unit, tops in _ranked_labs(out):
        for size in range(config.MIN_COUNT, len(tops) - config.MIN_COUNT):
            if not tops[size - 1] > tops[size] > tops[size + 1]:
                continue
            first, second = _above(code, unit, tops[size]), _above(code, unit, tops[size + 1])
            tries += 1
            alone = GuardedStore(out, folder / f"alone-{tries}.sqlite").count(second)
            together = GuardedStore(out, folder / f"together-{tries}.sqlite")
            answers = together.count(first), together.count(second)
            if alone is None or answers[0] is None:
                continue  # too close to the default question to show anything
            apart = len(pipeline.store_cohort(out, first) ^ pipeline.store_cohort(out, second))
            return Result("Two lab cutoffs whose groups differ by one patient", "Second one refused",
                          f"groups differ by {apart} patient; first {_said(answers[0])}; second "
                          f"{_said(answers[1])}; second asked alone {_said(alone)}",
                          apart == 1 and answers[1] is None)
    raise DataError("the sample is too small to build two queries that differ by one patient")


def _said(count: int | None) -> str:
    return "refused" if count is None else "answered"
