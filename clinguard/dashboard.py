"""The dashboard: one page, its names and its check results.

Patient counts are never worked out here. The page asks the guarded API for them, like any other user.
"""
import json
import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from . import config, question
from .drugs import REVIEWED, SEPARATOR
from .guard import GuardedStore
from .ingest import DataError

STATIC = Path(__file__).parent / "static"
SCRIPTS = ("common.js", "field.js", "overview.js", "query.js", "quality.js", "privacy.js", "app.js")
# Fixed lists, not read from the store, so a dropdown never shows what the patients have.
NAMES = json.loads((Path(__file__).parent / "lookups" / "readable_names.json").read_text(encoding="utf-8"))
DRUGS = sorted({name for names in REVIEWED.values() for name in names.split(SEPARATOR)})
RULES = {
    "exact_duplicate": "Exact duplicate",
    "blank_required_field": "Blank required field",
    "unknown_patient": "Unknown patient",
    "bad_or_blank_required_date": "Bad required date",
    "date_before_birth": "Before birth",
    "non_numeric_value": "Not a number",
    "conflicting_patient_rows": "Conflicting patient rows",
    "ecg_trace": "Heart trace",
    "unknown_or_missing_unit": "Unknown unit",
    "bad_optional_date": "Bad optional date",
    "stop_before_start": "Stop before start",
    "after_death": "After death",
    "after_run_date": "Future date",
    "unusual_lab_value": "Unusual lab value",
    "unit_relabelled": "Unit label fixed",
    "unit_converted": "Unit converted",
    "drug_name_normalized": "Generic drug name",
    "timestamp_to_date": "Timestamp to date",
}
HEADERS = {
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    # The browser refuses inline scripts and anything from another site.
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}


def add_pages(app: FastAPI, guarded: GuardedStore, out: Path) -> None:
    def add_file(path: str, name: str, media_type: str) -> None:
        # The type is given here because Windows can report the wrong one for .js files.
        app.get(path, include_in_schema=False)(
            lambda: FileResponse(STATIC / name, media_type=media_type, headers=HEADERS))

    add_file("/", "index.html", "text/html")
    add_file("/dashboard/style.css", "style.css", "text/css")
    for name in SCRIPTS:
        add_file(f"/dashboard/{name}", name, "text/javascript")

    @app.get("/dashboard/options", include_in_schema=False)
    def options():
        """Names for the dropdowns, and the default question to start from."""
        ask = guarded.default_question()
        return {
            "diagnoses": [{"value": code, "label": name} for code, name in NAMES["diagnoses"].items()],
            "drugs": [{"value": name, "label": drug_label(name)} for name in DRUGS],
            "labs": [{"value": code, "label": name, "unit": config.LAB_UNITS[code]["unit"],
                      "unit_label": unit_label(config.LAB_UNITS[code]["unit"])}
                     for code, name in NAMES["labs"].items()],
            "max_age": config.MAX_AGE_SHOWN,
            "default": ask.model_dump(exclude={"question"}),
            "funnel": funnel_labels(ask),
            "rules": RULES,
        }

    @app.get("/dashboard/status", include_in_schema=False)
    def status():
        return checks(out)


def checks(out: Path) -> dict:
    """The results of the checks. Only the fields named here leave the reports."""
    report, attacks = read_run_report(out), _read(out / "attack_report.json")
    return {
        "pandas_match": report["research_question"]["pandas_finds_the_same_patients"],
        "leaks": sum(report["leak_scan"]["leaks"].values()),
        "dates_shifted": report["private_store"].get("dates_shifted"),  # missing in older reports
        "minimum_count": config.MIN_COUNT,
        "attacks": attacks and [{key: row[key] for key in ("attack", "guard_off", "guard_on")} for row in attacks],
    }


def read_run_report(out: Path) -> dict:
    report = _read(out / "run_report.json")
    if report is None:
        raise DataError("there is no run report; run the pipeline first")
    return report


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except ValueError:
        raise DataError(f"{path.name} is damaged; make it again") from None


def drug_label(name: str) -> str:
    """'penicillin g' -> 'Penicillin G'."""
    return re.sub(r" [a-z]\d*$", lambda end: end.group().upper(), name[0].upper() + name[1:])


def unit_label(unit: str) -> str:
    """'mL/min/{1.73_m2}' -> 'mL/min/1.73 m2'."""
    special = {"Cel": "°C", "a": "years", "{nominal}": "", "{count}": "visits", "{#}": "nodes", "{T-score}": ""}
    return special.get(unit, re.sub(r"[\[\]{}]", "", unit).replace("_", " "))


def funnel_labels(ask: question.Filters) -> list[str]:
    """A short name for each step, in the same order as query.steps."""
    labels = ["All patients"]
    if ask.diagnosis_code:
        labels.append(NAMES["diagnoses"].get(ask.diagnosis_code, f"Diagnosis {ask.diagnosis_code}"))
    if ask.drug:
        labels.append(f"On {ask.drug}")
    if ask.min_age is not None:
        labels.append(f"Aged {ask.min_age}+")
    if ask.lab_code:
        lab, unit = NAMES["labs"].get(ask.lab_code, ask.lab_code), unit_label(ask.lab_unit)
        after = ask.lab_timing == question.AFTER_FIRST_DRUG
        labels.append(f"{'Later ' if after else ''}{lab} above {ask.lab_above:g}{'' if unit == '%' else ' '}{unit}".strip())
    return labels
