"""Writes and opens the private DuckDB file. Only private tables are ever written to it."""
from datetime import date
from pathlib import Path

import duckdb

from . import privacy
from .ingest import DataError

FILE_NAME = "private.duckdb"


def write(con, folder: Path, disguise: privacy.Disguise, today: date, shift_dates: bool = True) -> None:
    path = str(folder / FILE_NAME).replace("'", "''")
    con.execute(f"ATTACH '{path}' AS private_store")
    try:
        privacy.build(con, "private_store", disguise, today, shift_dates)
    finally:
        con.execute("DETACH private_store")


def open_store(folder: str | Path) -> duckdb.DuckDBPyConnection:
    path = Path(folder) / FILE_NAME
    if not path.is_file():
        raise DataError(f"{FILE_NAME} is not in the output folder; run the pipeline first")
    return duckdb.connect(str(path), read_only=True)


def columns(store) -> dict[str, list[str]]:
    """Table name -> column names."""
    tables: dict[str, list[str]] = {}
    for table, column in store.execute("""SELECT table_name, column_name FROM information_schema.columns
                                          ORDER BY table_name, ordinal_position""").fetchall():
        tables.setdefault(table, []).append(column)
    return tables
