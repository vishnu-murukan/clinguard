"""Writes and opens the private DuckDB file. Only private tables are ever written to it."""
from datetime import date
from pathlib import Path
from typing import NamedTuple

import duckdb

from . import privacy
from .ingest import DataError

FILE_NAME = "private.duckdb"


class Info(NamedTuple):
    """What a store says about itself."""
    store_id: str          # same files and key, same ID, so a rerun keeps its query history
    demo: bool             # demo stores have their own key and history
    default_question: str  # as JSON; the guard releases it before anything else


def write(con, folder: Path, disguise: privacy.Disguise, today: date, info: Info,
          shift_dates: bool = True) -> None:
    path = str(folder / FILE_NAME).replace("'", "''")
    con.execute(f"ATTACH '{path}' AS private_store")
    try:
        privacy.build(con, "private_store", disguise, today, shift_dates)
        con.execute("CREATE TABLE private_store.store_info "
                    "(store_id VARCHAR, demo BOOLEAN, default_question VARCHAR)")
        con.execute("INSERT INTO private_store.store_info VALUES (?, ?, ?)", list(info))
    finally:
        con.execute("DETACH private_store")


def open_store(folder: str | Path) -> duckdb.DuckDBPyConnection:
    path = Path(folder) / FILE_NAME
    if not path.is_file():
        raise DataError(f"{FILE_NAME} is not in the output folder; run the pipeline first")
    return duckdb.connect(str(path), read_only=True)


def read_info(con) -> Info:
    try:
        return Info(*con.execute("SELECT store_id, demo, default_question FROM store_info").fetchone())
    except duckdb.Error:
        raise DataError("the store was made by an older version; run the pipeline again") from None


def columns(store) -> dict[str, list[str]]:
    """Table name -> column names."""
    tables: dict[str, list[str]] = {}
    for table, column in store.execute("""SELECT table_name, column_name FROM information_schema.columns
                                          ORDER BY table_name, ordinal_position""").fetchall():
        tables.setdefault(table, []).append(column)
    return tables
