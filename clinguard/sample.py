"""A small sample of the data folder, for the bad input and metamorphic tests.

The sample holds raw rows, so it lives in memory and in a temporary folder outside git,
which is deleted at the end even if something fails.
"""
import csv
import random
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import config, ingest, pipeline, question
from .ingest import DataError

Table = list[dict[str, str]]


def take(data: str, size: int, seed: int = 1) -> dict[str, Table]:
    """Rows of up to `size` patients. Half have the default question's diagnosis and drug, if possible."""
    ask = question.load()
    con = pipeline.connect()
    try:
        ingest.load(con, data)
        # Only patients with one row and at least one observation are useful here.
        usable = {row[0] for row in con.execute("""
            SELECT Id FROM raw_patients WHERE Id IS NOT NULL GROUP BY Id HAVING count(*) = 1
            INTERSECT SELECT PATIENT FROM raw_observations""").fetchall()}
        likely = {row[0] for row in con.execute("""
            SELECT PATIENT FROM raw_conditions WHERE CODE = ?
            INTERSECT SELECT PATIENT FROM raw_medications WHERE contains(lower(DESCRIPTION), ?)""",
            [ask.diagnosis_code, ask.drug]).fetchall()} & usable
        pick = random.Random(seed)
        chosen = pick.sample(sorted(likely), min(size // 2, len(likely)))
        others = sorted(usable - set(chosen))
        chosen += pick.sample(others, min(size - len(chosen), len(others)))
        return {name: _rows(con, name, chosen) for name in config.REQUIRED_COLUMNS}
    finally:
        con.close()


def _rows(con, name: str, patients: list[str]) -> Table:
    owner = "Id" if name == "patients" else "PATIENT"
    result = con.execute(f"SELECT * FROM raw_{name} WHERE {owner} IN (SELECT unnest($ids)) ORDER BY rowid",
                         {"ids": patients})
    columns = [column[0] for column in result.description]
    return [dict(zip(columns, (value or "" for value in row))) for row in result.fetchall()]


def write(tables: dict[str, Table], folder: Path) -> Path:
    folder.mkdir()
    for name, rows in tables.items():
        with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, list(rows[0]) if rows else config.REQUIRED_COLUMNS[name])
            writer.writeheader()
            writer.writerows(rows)
    return folder


@contextmanager
def temporary_folder():
    with tempfile.TemporaryDirectory(prefix="clinguard-") as name:
        folder = Path(name).resolve()
        if any((parent / ".git").exists() for parent in folder.parents):
            raise DataError("the system's temporary folder is inside a git repository")
        yield folder
