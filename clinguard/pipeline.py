"""Runs the steps in order. Raw rows stay in memory and are never written to disk."""
from datetime import date

import duckdb

from . import ingest, normalize, report


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET temp_directory = ''")  # never spill raw patient rows to disk
    return con


def run(con: duckdb.DuckDBPyConnection, data: str, out: str, today: date | None = None) -> dict:
    today = today or date.today()
    inputs = ingest.load(con, data)
    normalize.run(con, {name: info["columns"] for name, info in inputs.items()}, today)
    result = report.build(con, inputs, today)
    report.write(con, result, out)
    return result
