"""Writes and opens the private DuckDB file. Only private tables are ever written to it."""
from datetime import date
from pathlib import Path

import duckdb

from . import privacy
from .ingest import DataError

FILE_NAME = "private.duckdb"


def write(con, folder: Path, disguise: privacy.Disguise, today: date, checksums: list[str],
          shift_dates: bool = True) -> None:
    path = str(folder / FILE_NAME).replace("'", "''")
    con.execute(f"ATTACH '{path}' AS private_store")
    try:
        privacy.build(con, "private_store", disguise, today, shift_dates)
        # The same files and key always give the same store ID, so a rerun keeps its query history.
        con.execute("CREATE TABLE private_store.store_info AS SELECT $id AS store_id",
                    {"id": disguise.made_up_id("STO", "|".join(checksums))})
    finally:
        con.execute("DETACH private_store")


def open_store(folder: str | Path) -> duckdb.DuckDBPyConnection:
    path = Path(folder) / FILE_NAME
    if not path.is_file():
        raise DataError(f"{FILE_NAME} is not in the output folder; run the pipeline first")
    return duckdb.connect(str(path), read_only=True)


def store_id(con) -> str:
    return con.execute("SELECT store_id FROM store_info").fetchone()[0]


def columns(store) -> dict[str, list[str]]:
    """Table name -> column names."""
    tables: dict[str, list[str]] = {}
    for table, column in store.execute("""SELECT table_name, column_name FROM information_schema.columns
                                          ORDER BY table_name, ordinal_position""").fetchall():
        tables.setdefault(table, []).append(column)
    return tables
