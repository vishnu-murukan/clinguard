"""Small made-up datasets. Every value here is invented, none comes from the real files."""
import csv
from datetime import date

import pytest

from clinguard import config, pipeline

DEFAULTS = {
    "patients": {"BIRTHDATE": "1960-05-10", "SSN": "999-00-0001", "FIRST": "Testfirst",
                 "LAST": "Testlast", "GENDER": "F", "ADDRESS": "1 Example Street"},
    "conditions": {"START": "2010-01-01", "CODE": "44054006", "DESCRIPTION": "Diabetes"},
    "medications": {"START": "2015-03-01T10:00:00Z", "CODE": "860975",
                    "DESCRIPTION": "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"},
    "observations": {"DATE": "2016-01-01T10:00:00Z", "CODE": config.HBA1C,
                     "DESCRIPTION": "Hemoglobin A1c", "VALUE": "6.1", "UNITS": "%", "TYPE": "numeric"},
}
PATIENT = {"Id": "test-patient-a"}


def write_folder(folder, **files):
    """write_folder(path, observations=[{...}]) fills in everything not given."""
    folder.mkdir(parents=True, exist_ok=True)
    files.setdefault("patients", [PATIENT])
    for name, columns in config.REQUIRED_COLUMNS.items():
        with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, columns)
            writer.writeheader()
            for row in files.get(name, []):
                owner = {} if name == "patients" else {"PATIENT": PATIENT["Id"]}
                writer.writerow(DEFAULTS[name] | owner | row)
    return folder


class Run:
    """One pipeline run, with short helpers for the tests."""

    def __init__(self, folder, out, time_zone="UTC"):
        self.con = pipeline.connect()
        self.con.execute(f"SET TimeZone = '{time_zone}'")
        self.out = out
        self.report = pipeline.run(self.con, str(folder), str(out), today=date(2026, 12, 27))

    def rows(self, sql):
        return self.con.execute(sql).fetchall()

    def count(self, rule):
        return next(r["total"] for r in self.report["rules"] if r["rule"] == rule)


@pytest.fixture
def run(tmp_path):
    def _run(**files):
        return Run(write_folder(tmp_path / "data", **files), tmp_path / "out")
    return _run
