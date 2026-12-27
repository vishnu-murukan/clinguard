"""Runs the steps in order. Raw rows stay in memory and are never written to disk."""
from datetime import date

import duckdb

from . import ingest, normalize, query, question, report, verify


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET temp_directory = ''")  # never spill raw patient rows to disk
    return con


def clean(con: duckdb.DuckDBPyConnection, data: str, today: date) -> dict[str, dict]:
    """Load and clean the four files. Returns each file's checksum, row count and columns."""
    inputs = ingest.load(con, data)
    normalize.run(con, {name: info["columns"] for name, info in inputs.items()}, today)
    return inputs


def run(con: duckdb.DuckDBPyConnection, data: str, out: str, today: date | None = None) -> dict:
    today = today or date.today()
    inputs = clean(con, data, today)
    result = report.build(con, inputs, today)
    report.write(con, result, out)
    return result


def answer_two_ways(data: str, question_file) -> tuple[set[str], set[str]]:
    """The matching patients from the SQL version and from the separate pandas version."""
    asked = question.load(question_file)
    con = connect()
    clean(con, data, date.today())
    return query.cohort(con, asked), verify.cohort(data, question_file)
