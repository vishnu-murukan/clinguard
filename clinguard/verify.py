"""Independent pandas check of a research question, straight from the raw CSVs.

This file must not import anything from clinguard: a shared bug would go unnoticed.
It works things out differently on purpose:
  drug   the drug name as a word in the raw description, not the RxNorm lookup
  age    subtracting YYYYMMDD numbers, not comparing months and days
  lab    its own HbA1c conversion

Limit: it does not know brand names or the globulin and total protein unit fixes, so
it can only confirm questions that do not depend on those.
"""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd


def _read(folder, name, columns=None):
    return pd.read_csv(Path(folder) / f"{name}.csv", dtype=str, keep_default_na=False,
                       usecols=columns, encoding="utf-8-sig")


def _day(text):
    """The calendar date as written, as a YYYYMMDD number. NaN if it is not a real date."""
    text = text.str.strip()
    plain = pd.to_datetime(text.where(text.str.len() == 10), format="%Y-%m-%d", errors="coerce")
    # Z is matched as a plain letter, so no time zone is ever applied.
    stamped = pd.to_datetime(text.where(text.str.len() == 20), format="%Y-%m-%dT%H:%M:%SZ", errors="coerce")
    day = plain.fillna(stamped)
    return day.dt.year * 10000 + day.dt.month * 100 + day.dt.day


def _births(folder):
    """Birth day per patient, leaving out unusable birth dates and contradictory rows."""
    patients = _read(folder, "patients").drop_duplicates()
    ids = patients["Id"].str.strip()
    usable = (ids != "") & ~ids.duplicated(keep=False)
    return pd.Series(_day(patients["BIRTHDATE"])[usable].values, index=ids[usable]).dropna()


def _with_dates(rows, date_column, births):
    """Add owner, day and birth. Drop bad dates, unknown patients and records before birth."""
    owner = rows["PATIENT"].str.strip()
    rows = rows.assign(owner=owner, day=_day(rows[date_column]), birth=owner.map(births))
    return rows[rows["day"] >= rows["birth"]]  # false when either is missing


def cohort(folder, question_file) -> set[str]:
    ask = json.loads(Path(question_file).read_text(encoding="utf-8"))
    births = _births(folder)
    found = set(births.index)
    first = None

    if ask.get("diagnosis_code"):
        rows = _read(folder, "conditions", ["START", "PATIENT", "CODE"])
        rows = rows[rows["CODE"].str.strip() == ask["diagnosis_code"]]
        found &= set(_with_dates(rows, "START", births)["owner"])

    if ask.get("drug"):
        rows = _read(folder, "medications", ["START", "PATIENT", "CODE", "DESCRIPTION"])
        word = rf"\b{re.escape(ask['drug'].strip())}\b"
        named = rows["DESCRIPTION"].str.contains(word, case=False, regex=True)
        rows = _with_dates(rows[named & (rows["CODE"].str.strip() != "")], "START", births)
        first = rows.sort_values("day").drop_duplicates("owner").set_index("owner")
        age = (first["day"] - first["birth"]) // 10000
        found &= set(first.index[age >= (ask.get("min_age") or 0)])

    if ask.get("lab_code"):
        found &= set(_high_labs(folder, ask, births, first)["owner"])
    return found


def _high_labs(folder, ask, births, first):
    labs = _read(folder, "observations", ["DATE", "PATIENT", "CODE", "VALUE", "UNITS"])
    labs = _with_dates(labs[labs["CODE"].str.strip() == ask["lab_code"]], "DATE", births)
    unit = labs["UNITS"].str.strip()
    value = pd.to_numeric(labs["VALUE"].str.strip(), errors="coerce").replace([np.inf, -np.inf], np.nan)
    if ask["lab_code"] == "4548-4":
        value = value.where(unit != "mmol/mol", (value * 0.09148 + 2.152).round(2))
        unit = unit.replace("mmol/mol", "%")
    high = labs[(unit == ask["lab_unit"]) & (value > ask["lab_above"])]
    if ask.get("lab_timing") == "after_first_drug_date":
        high = high[high["day"] > high["owner"].map(first["day"])]
    return high
