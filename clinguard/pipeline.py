"""Runs the steps in order. Raw and cleaned rows stay in memory and are never written to disk."""
import shutil
from datetime import date
from pathlib import Path

import duckdb

from . import config, guard, ingest, normalize, privacy, query, question, report, store, verify
from .ingest import DataError
from .leakscan import LeakScanner

BUILDING = "_building"  # files wait here until the leak scan has passed
OUTPUT_FILES = {store.FILE_NAME, *report.FILE_NAMES}


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET temp_directory = ''")  # never spill raw patient rows to disk
    return con


def clean(con: duckdb.DuckDBPyConnection, data: str, today: date) -> dict[str, dict]:
    """Load and clean the four files. Returns each file's checksum, row count and columns."""
    inputs = ingest.load(con, data)
    normalize.run(con, {name: info["columns"] for name, info in inputs.items()}, today)
    return inputs


def run(con, data: str, out: str, today: date | None = None,
        secret: bytes | None = None, shift_dates: bool = True,
        history_file: str | Path = config.HISTORY_FILE) -> dict:
    """The whole pipeline. Nothing appears in `out` unless the leak scan finds no leak."""
    today = today or date.today()
    folder, building = Path(out), Path(out) / BUILDING
    _check_out_folder(folder)
    inputs = clean(con, data, today)
    secret = secret or privacy.load_secret()
    disguise = privacy.Disguise(secret)

    shutil.rmtree(building, ignore_errors=True)
    building.mkdir(parents=True)
    try:
        checksums = [info["sha256"] for info in inputs.values()]
        store.write(con, building, disguise, today, checksums, shift_dates)
        result = report.build(con, inputs, today)
        result["private_store"] = _describe(building)
        result["research_question"] = _answer(building, data, disguise, history_file)
        report.write_logs(con, building)
        report.write(result, building)

        scanner = LeakScanner(con, secret)
        result["leak_scan"] = scanner.scan(building)
        _stop_on_leak(result["leak_scan"])
        report.write(result, building)  # again, now with the scan result
        for name in report.REPORT_NAMES:
            if any(leaks for leaks, _ in scanner.scan_file(building / name).values()):
                raise DataError(f"leak scan failed in {name}. Nothing was written")

        for path in building.iterdir():
            path.replace(folder / path.name)
    finally:
        shutil.rmtree(building, ignore_errors=True)
    return result


def _check_out_folder(folder: Path) -> None:
    """Refuse a folder with other files in it: they would sit unscanned beside private data."""
    others = [p.name for p in folder.iterdir() if p.name not in OUTPUT_FILES | {BUILDING}] if folder.is_dir() else []
    if others:
        raise DataError(f"the output folder holds {len(others)} file(s) this program did not make; "
                        "use an empty folder")


def _stop_on_leak(scan: dict) -> None:
    if scan["leaks"]:
        places = ", ".join(f"{place} ({n})" for place, n in scan["leaks"].items())
        raise DataError(f"leak scan failed: original values found in {places}. Nothing was written")


def _describe(folder: Path) -> dict:
    con = store.open_store(folder)
    try:
        hidden = {name: con.execute(f"SELECT count(*) FROM {name} WHERE day_after_90 > 0").fetchone()[0]
                  for name in ("conditions", "medications", "observations")}
        left_out = con.execute("SELECT count(*) FROM patients WHERE birth_date IS NULL").fetchone()[0]
        return {
            "columns": store.columns(con),
            "birth_dates_left_out": f"{left_out:,}" if left_out >= config.MIN_COUNT
                                    else f"fewer than {config.MIN_COUNT}",
            "record_dates_left_out_at_90_plus": hidden,
        }
    finally:
        con.close()


def _ask_store(folder: Path | str, asked: question.Question) -> set[str]:
    con = store.open_store(folder)
    try:
        return query.cohort(con, asked)
    finally:
        con.close()


def _pandas_cohort(data: str, question_file, disguise: privacy.Disguise) -> set[str]:
    """The pandas answer under made-up IDs. The link to the original IDs exists only here, in memory."""
    return {disguise.made_up_id("PAT", patient) for patient in verify.cohort(data, question_file)}


def _answer(folder: Path, data: str, disguise: privacy.Disguise, history_file) -> dict:
    asked = question.load()
    funnel = guard.GuardedStore(folder, history_file).funnel(asked)
    same = _ask_store(folder, asked) == _pandas_cohort(data, question.DEFAULT_FILE, disguise)
    return {"question": asked.question, "answer": guard.as_text(funnel[-1]["count"]),
            "funnel": funnel, "pandas_finds_the_same_patients": same}


def check(data: str, out: str, question_file, secret: bytes | None = None) -> dict[str, set[str]]:
    """The matching patients found three ways, all under made-up IDs."""
    asked = question.load(question_file)
    after = _ask_store(out, asked)
    disguise = privacy.Disguise(secret or privacy.load_secret())

    con, today = connect(), date.today()
    clean(con, data, today)
    con.execute("ATTACH ':memory:' AS unshifted")
    privacy.build(con, "unshifted", disguise, today, shift_dates=False)
    con.execute("USE unshifted")
    return {"SQL, before date shifting": query.cohort(con, asked),
            "SQL, private store (shifted)": after,
            "pandas, raw files": _pandas_cohort(data, question_file, disguise)}
