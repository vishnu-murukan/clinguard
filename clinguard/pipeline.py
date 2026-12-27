"""Runs the steps in order. Raw and cleaned rows stay in memory and are never written to disk."""
import shutil
from datetime import date
from pathlib import Path

import duckdb

from . import config, guard, ingest, normalize, privacy, query, question, report, store, verify
from .ingest import DataError
from .leakscan import LeakScanner

BUILDING = "_building"  # files wait here until the leak scan has passed
OUTPUT_FILES = {store.FILE_NAME, *report.FILE_NAMES, "attack_report.md", "attack_report.json"}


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
        history_file: str | Path | None = None,
        question_file: str | Path = question.DEFAULT_FILE, demo: bool = False) -> dict:
    """The whole pipeline. Nothing appears in `out` unless the leak scan finds no leak."""
    asked = question.load(question_file)
    today = today or date.today()
    folder, building = Path(out), Path(out) / BUILDING
    _check_out_folder(folder)
    inputs = clean(con, data, today)
    secret = secret or privacy.load_secret()
    disguise = privacy.Disguise(secret)

    shutil.rmtree(building, ignore_errors=True)
    building.mkdir(parents=True)
    try:
        checksums = "|".join(info["sha256"] for info in inputs.values())
        info = store.Info(disguise.made_up_id("STO", checksums), demo, asked.model_dump_json())
        store.write(con, building, disguise, today, info, shift_dates)
        result = report.build(con, inputs, today)
        result["private_store"] = _describe(building) | {"dates_shifted": shift_dates}
        result["research_question"] = _answer(building, data, disguise, history_file, question_file)
        report.write_logs(con, building)
        report.write(result, building)
        _scan_outputs(LeakScanner(con, secret), building, result)
        for path in building.iterdir():
            path.replace(folder / path.name)
    finally:
        shutil.rmtree(building, ignore_errors=True)
    return result


def _scan_outputs(scanner: LeakScanner, building: Path, result: dict) -> None:
    """Scan everything, add the result to the reports, then scan the reports again."""
    result["leak_scan"] = scanner.scan(building)
    if leaks := result["leak_scan"]["leaks"]:
        places = ", ".join(f"{place} ({n})" for place, n in leaks.items())
        raise DataError(f"leak scan failed: original values found in {places}. Nothing was written")
    report.write(result, building)
    for name in report.REPORT_NAMES:
        if any(leaks for leaks, _ in scanner.scan_file(building / name).values()):
            raise DataError(f"leak scan failed in {name}. Nothing was written")


def _check_out_folder(folder: Path) -> None:
    """Refuse a folder with other files in it: they would sit unscanned beside private data."""
    others = [p.name for p in folder.iterdir() if p.name not in OUTPUT_FILES | {BUILDING}] if folder.is_dir() else []
    if others:
        raise DataError(f"the output folder holds {len(others)} file(s) this program did not make; "
                        "use an empty folder")


def _describe(folder: Path) -> dict:
    con = store.open_store(folder)
    try:
        hidden = {name: con.execute(f"SELECT count(*) FROM {name} WHERE day_after_90 > 0").fetchone()[0]
                  for name in ("conditions", "medications", "observations")}
        left_out = con.execute("SELECT count(*) FROM patients WHERE birth_date IS NULL").fetchone()[0]
        return {
            "columns": store.columns(con),
            "birth_dates_left_out": report.about(left_out),
            "record_dates_left_out_at_90_plus": hidden,
        }
    finally:
        con.close()


def store_cohort(folder: Path | str, asked: question.Filters) -> set[str]:
    """The matching made-up IDs, for checks inside the program. Never show them."""
    con = store.open_store(folder)
    try:
        return query.cohort(con, asked)
    finally:
        con.close()


def _pandas_cohort(data: str, question_file, disguise: privacy.Disguise) -> set[str]:
    """The pandas answer under made-up IDs. The link to the original IDs exists only here, in memory."""
    return {disguise.made_up_id("PAT", patient) for patient in verify.cohort(data, question_file)}


def _answer(folder: Path, data: str, disguise: privacy.Disguise, history_file, question_file) -> dict:
    asked = question.load(question_file)
    funnel = guard.GuardedStore(folder, history_file).funnel(asked)
    same = store_cohort(folder, asked) == _pandas_cohort(data, question_file, disguise)
    return {"question": asked.question, "answer": guard.as_text(funnel[-1]["count"]),
            "funnel": funnel, "pandas_finds_the_same_patients": same}


def _key_file(out: str) -> Path:
    con = store.open_store(out)
    try:
        return config.DEMO_SECRET_FILE if store.read_info(con).demo else config.SECRET_FILE
    finally:
        con.close()


def run_demo(con, data: str, out: str, question_file: str | Path) -> dict:
    """A fresh store with a new key and its own default question. The guard works as usual.

    A new key gives a new store ID, so the history starts empty without deleting anything.
    """
    question.load(question_file)  # stop on a bad file before replacing the demo key
    if (Path(out) / store.FILE_NAME).exists() and _key_file(out) != config.DEMO_SECRET_FILE:
        raise DataError("that folder holds the main store; use another folder for a demo")
    return run(con, data, out, secret=privacy.new_secret(config.DEMO_SECRET_FILE),
               question_file=question_file, demo=True)


def check(data: str, out: str, question_file, secret: bytes | None = None) -> dict[str, set[str]]:
    """The matching patients found three ways, all under made-up IDs."""
    asked = question.load(question_file)
    after = store_cohort(out, asked)
    disguise = privacy.Disguise(secret or privacy.load_secret(_key_file(out)))

    con, today = connect(), date.today()
    clean(con, data, today)
    con.execute("ATTACH ':memory:' AS unshifted")
    privacy.build(con, "unshifted", disguise, today, shift_dates=False)
    con.execute("USE unshifted")
    return {"SQL, before date shifting": query.cohort(con, asked),
            "SQL, private store (shifted)": after,
            "pandas, raw files": _pandas_cohort(data, question_file, disguise)}
