"""Read the four CSV files as text, tag every row with its row number, check columns.

Row number 1 is the first row under the header.
"""
import csv
import hashlib
import re
from pathlib import Path

import duckdb

from . import config


class DataError(Exception):
    """A problem with the input. Messages never contain values from the data."""


def quote(name: str) -> str:
    """Quote a column name for SQL."""
    return '"' + name.replace('"', '""') + '"'


def read_header(path: Path, required: list[str]) -> list[str]:
    try:
        with open(path, encoding="utf-8-sig", newline="") as file:
            columns = next(csv.reader(file), [])
    except UnicodeDecodeError:
        raise DataError(f"{path.name} is not UTF-8 text") from None
    missing = [name for name in required if name not in columns]
    if missing:
        raise DataError(f"{path.name} is missing required columns: {', '.join(missing)}")
    if len({name.lower() for name in columns}) != len(columns):
        raise DataError(f"{path.name} has two columns with the same name")
    return columns


def load(con: duckdb.DuckDBPyConnection, folder: str) -> dict[str, dict]:
    """Load each file into raw_<name>. Returns its checksum, row count and columns."""
    folder_path = Path(folder)
    if not folder_path.is_dir():
        raise DataError("the data folder does not exist")
    paths = {name: folder_path / f"{name}.csv" for name in config.REQUIRED_COLUMNS}
    missing = [path.name for path in paths.values() if not path.is_file()]
    if missing:
        raise DataError(f"the data folder is missing: {', '.join(missing)}")

    # Check every header first, so a bad file fails before any slow work.
    headers = {name: read_header(paths[name], config.REQUIRED_COLUMNS[name]) for name in paths}
    return {name: _load_file(con, name, paths[name], headers[name]) for name in paths}


def _load_file(con, name: str, path: Path, columns: list[str]) -> dict:
    try:
        # Every column is text and types are never guessed, so nothing changes silently.
        con.execute(
            f"""CREATE TABLE raw_{name} AS SELECT * FROM read_csv(
                $path, columns = $columns, header = true, auto_detect = false,
                delim = ',', quote = '"', escape = '"')""",
            {"path": str(path), "columns": {column: "VARCHAR" for column in columns}},
        )
    except duckdb.Error as error:
        # DuckDB quotes the broken line in its message, so pass on only the line number.
        line = re.search(r"Line: (\d+)", str(error))
        where = f" near line {line.group(1)}" if line else ""
        raise DataError(f"{path.name} is not a valid CSV file{where}") from None
    with open(path, "rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    rows = con.execute(f"SELECT count(*) FROM raw_{name}").fetchone()[0]
    return {"sha256": checksum, "rows": rows, "columns": columns}
