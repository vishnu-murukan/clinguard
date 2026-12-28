"""Metamorphic tests: change the input in a way that should not matter, then compare.

They need no known answer, so they work on any data folder. Each change is run through the
whole pipeline on a sample, and the patients found are compared by their original IDs, in memory.
"""
import random
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from . import config, pipeline, question, sample, store
from .ingest import DataError
from .privacy import Disguise

SAMPLE_PATIENTS = 150
EXTRA_COPIES = 50
RUNS_AT_ONCE = 3  # the runs share nothing, so they can overlap


class Run(NamedTuple):
    patients: set[str]        # original IDs of the patients who match, in memory only
    answer: str               # as the guard shows it
    pandas_agrees: bool
    duplicates: int
    converted: int
    data: dict[str, str]      # private table -> fingerprint, ignoring row order


class Result(NamedTuple):
    change: str
    checks: dict[str, bool]   # what was expected -> whether it held
    answer: str


def main(data: str) -> int:
    base, results = run(data)
    print(f"Sample answer before any change: {base.answer}\n")
    for result in results:
        print(f"{'PASS' if all(result.checks.values()) else 'FAIL'}  {result.change}\n      answer: {result.answer}")
        for check, held in result.checks.items():
            print(f"      {'ok  ' if held else 'FAIL'} {check}")
    passed = sum(all(result.checks.values()) for result in results)
    print(f"\n{passed} of {len(results)} passed. The samples, stores, keys and histories have been deleted.")
    return 0 if passed == len(results) else 1


def run(data: str) -> tuple[Run, list[Result]]:
    tables = sample.take(data, SAMPLE_PATIENTS)
    key, other_key = secrets.token_bytes(32), secrets.token_bytes(32)
    ids = {row["Id"] for row in tables["patients"]}
    copied, copies = _add_copies(tables)
    rewritten, rewrites = _to_mmol_mol(tables)
    with sample.temporary_folder() as folder, ThreadPoolExecutor(RUNS_AT_ONCE) as pool:
        def start(name: str, changed: dict, secret: bytes = key, shift_dates: bool = True):
            return pool.submit(_run, changed, folder / name, secret, ids, shift_dates)

        runs = [start("base", tables), start("shuffled", _shuffle(tables)), start("repeated", copied),
                start("rekeyed", tables, other_key), start("converted", rewritten),
                start("unshifted", tables, shift_dates=False)]
        finished = [run.result() for run in runs]
    base = finished[0]
    if not base.patients:
        raise DataError("no sample patient matches the default question, so there is nothing to compare")
    return base, _compare_all(finished, copies, rewrites, _key_checks(ids, Disguise(key), Disguise(other_key)))


def _compare_all(runs: list[Run], copies: int, rewrites: int, key_checks: dict[str, bool]) -> list[Result]:
    """Compare each changed run with the first one."""
    base, shuffled, repeated, rekeyed, converted, unshifted = runs
    same_data = "same private data"
    return [
        _compare("Shuffle the rows of all four files", base, shuffled, {same_data: shuffled.data == base.data}),
        _compare(f"Add {copies} exact copies of observations", base, repeated, {
            same_data: repeated.data == base.data,
            f"duplicates removed rose by {copies}": 0 < copies == repeated.duplicates - base.duplicates}),
        _compare("Use a new secret key", base, rekeyed, key_checks
                 | {"private data changed": all(rekeyed.data[t] != base.data[t] for t in base.data)}),
        _compare(f"Rewrite {rewrites} HbA1c results in mmol/mol", base, converted, {
            same_data: converted.data == base.data,
            f"units converted rose by {rewrites}": 0 < rewrites == converted.converted - base.converted}),
        _compare("Turn date shifting off", base, unshifted,
                 {"private dates changed": unshifted.data["observations"] != base.data["observations"]}),
    ]


def _key_checks(ids: set[str], old: Disguise, new: Disguise) -> dict[str, bool]:
    before, after = ({disguise.made_up_id("PAT", i) for i in ids} for disguise in (old, new))
    moved = sum(old.day_shift(i) != new.day_shift(i) for i in ids)
    # Two keys can give one patient the same shift by chance, so most must change, not all.
    return {"every made-up patient ID changed": not before & after, "date shifts changed": moved > len(ids) / 2}


def _compare(change: str, base: Run, changed: Run, more: dict[str, bool]) -> Result:
    return Result(change, {
        "same count": len(changed.patients) == len(base.patients),
        "same set of patients": changed.patients == base.patients,
        "pandas finds the same patients": changed.pandas_agrees,
    } | more, changed.answer)


def _run(tables: dict, folder: Path, key: bytes, ids: set[str], shift_dates: bool) -> Run:
    folder.mkdir()
    con = pipeline.connect()
    try:
        report = pipeline.run(con, str(sample.write(tables, folder / "data")), str(folder / "out"), secret=key,
                              shift_dates=shift_dates, history_file=folder / "history.sqlite")
    finally:
        con.close()
    original = {Disguise(key).made_up_id("PAT", patient): patient for patient in ids}
    rules = {rule["rule"]: rule["total"] for rule in report["rules"]}
    return Run(patients={original[p] for p in pipeline.store_cohort(folder / "out", question.load())},
               answer=report["research_question"]["answer"],
               pandas_agrees=report["research_question"]["pandas_finds_the_same_patients"],
               duplicates=report["files"]["observations"]["duplicates_removed"],
               converted=rules["unit_converted"], data=_fingerprints(folder / "out"))


def _fingerprints(out: Path) -> dict[str, str]:
    con = store.open_store(out)
    try:
        return {name: con.execute(f"SELECT md5(string_agg(CAST(t AS VARCHAR), '|' ORDER BY CAST(t AS VARCHAR))) "
                                  f"FROM {name} t").fetchone()[0] for name in config.REQUIRED_COLUMNS}
    finally:
        con.close()


# --- The changes -----------------------------------------------------------

def _shuffle(tables: dict) -> dict:
    mix = random.Random(2)
    return {name: mix.sample(rows, len(rows)) for name, rows in tables.items()}


def _add_copies(tables: dict) -> tuple[dict, int]:
    rows = tables["observations"]
    copies = random.Random(3).sample(rows, min(EXTRA_COPIES, len(rows)))
    return tables | {"observations": rows + copies}, len(copies)


def _to_mmol_mol(tables: dict) -> tuple[dict, int]:
    """Only values with up to 2 decimals, because that is how precisely a conversion is stored."""
    rule = next(r for r in config.UNIT_RULES if (r.code, r.written) == (config.HBA1C, "mmol/mol"))
    rows, changed = [], set()
    for row in tables["observations"]:
        if row["CODE"] == rule.code and row["UNITS"] == rule.unit and re.fullmatch(r"\d+(\.\d{1,2})?", row["VALUE"]):
            row = row | {"VALUE": f"{(float(row['VALUE']) - rule.offset) / rule.factor:.4f}", "UNITS": rule.written}
            changed.add(tuple(row.values()))  # exact duplicates are removed, not converted
        rows.append(row)
    return tables | {"observations": rows}, len(changed)
