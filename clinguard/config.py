"""Every code, unit, threshold and rule in one place.

Nothing here is a patient ID, a data path or an expected answer.
"""
import json
from pathlib import Path
from typing import NamedTuple

# --- Input files -----------------------------------------------------------
# Required columns per file. Extra columns are allowed; a missing one is an error.
REQUIRED_COLUMNS = {
    "patients": [
        "Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "PREFIX",
        "FIRST", "LAST", "SUFFIX", "MAIDEN", "MARITAL", "RACE", "ETHNICITY",
        "GENDER", "BIRTHPLACE", "ADDRESS", "CITY", "STATE", "COUNTY", "ZIP",
        "LAT", "LON", "HEALTHCARE_EXPENSES", "HEALTHCARE_COVERAGE",
    ],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": [
        "START", "STOP", "PATIENT", "PAYER", "ENCOUNTER", "CODE", "DESCRIPTION",
        "BASE_COST", "PAYER_COVERAGE", "DISPENSES", "TOTALCOST", "REASONCODE",
        "REASONDESCRIPTION",
    ],
    "observations": [
        "DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE",
    ],
}

# --- Clinical codes --------------------------------------------------------
HBA1C = "4548-4"          # LOINC
GLOBULIN = "10834-0"      # LOINC
TOTAL_PROTEIN = "2885-2"  # LOINC
ECG_TRACE = "29303009"    # SNOMED; raw waveform, possibly identifying

# --- Units -----------------------------------------------------------------
# One target unit per numeric lab: {code: {"name": ..., "unit": ...}}
LAB_UNITS = json.loads(
    (Path(__file__).parent / "lookups" / "lab_units.json").read_text(encoding="utf-8")
)


class UnitRule(NamedTuple):
    """For one lab and one unit as written: new value = value * factor + offset.

    `low` (inclusive) and `high` (exclusive) limit the rule to values in that range,
    for labs whose written unit is wrong and only the value gives it away.
    """
    code: str
    written: str
    unit: str
    factor: float = 1.0
    offset: float = 0.0
    low: float | None = None
    high: float | None = None


UNIT_RULES = [
    # Same unit under two names.
    UnitRule("6768-6", "[iU]/L", "U/L"),   # ALP
    UnitRule("1742-6", "[iU]/L", "U/L"),   # ALT
    UnitRule("1920-8", "[iU]/L", "U/L"),   # AST
    # This LOINC code is defined per 1.73 m2, so plain mL/min is taken as a short label.
    UnitRule("33914-3", "mL/min", "mL/min/{1.73_m2}"),
    # Globulin trap: "g/L" values below 10 are already g/dL, so only the label is wrong.
    UnitRule(GLOBULIN, "g/L", "g/dL", high=10),
    UnitRule(GLOBULIN, "g/L", "g/dL", factor=0.1, low=10),
    # Total protein, the reverse trap: "g/dL" values of 20 or more are impossible and
    # really g/L. Albumin + globulin from the same blood draw agrees with value / 10.
    UnitRule(TOTAL_PROTEIN, "g/dL", "g/dL", factor=0.1, low=20),
    UnitRule(HBA1C, "mmol/mol", "%", factor=0.09148, offset=2.152),
]
CONVERTED_DECIMALS = 2  # stops a converted 5.7 landing a hair above 5.7

# Values outside these wide limits are kept and flagged, never rejected.
# Checked after unit conversion. {code: (low, high)}
USUAL_RANGE = {
    HBA1C: (3, 20),            # %
    "38483-4": (0.1, 15),      # creatinine, mg/dL
    "2160-0": (0.1, 15),       # creatinine, mg/dL
    TOTAL_PROTEIN: (3, 12),    # g/dL
    GLOBULIN: (1, 10),         # g/dL
    "2339-0": (20, 1000),      # glucose, mg/dL
    "2345-7": (20, 1000),      # glucose, mg/dL
    "2085-9": (5, 150),        # HDL cholesterol, mg/dL
    "6298-4": (1.5, 10),       # potassium, mmol/L
    "2823-3": (1.5, 10),       # potassium, mmol/L
    "2947-0": (100, 180),      # sodium, mmol/L
    "2951-2": (100, 180),      # sodium, mmol/L
    "718-7": (3, 25),          # hemoglobin, g/dL
}

# --- Rules -----------------------------------------------------------------
REJECT, QUARANTINE, FLAG, FIX = "reject", "quarantine", "keep and flag", "fix and log"
SEVERITY_ACTION = {"critical": REJECT, "high": QUARANTINE, "medium": FLAG, "low": FIX}


class Rule(NamedTuple):
    severity: str
    why: str


# In the order they are applied. A removed row is counted once, under the first rule it breaks.
RULES = {
    "exact_duplicate": Rule("low", "every field of the original row repeats an earlier row; one copy is kept"),
    "blank_required_field": Rule("critical", "patient Id or clinical code is blank"),
    "unknown_patient": Rule("critical", "no accepted patient has this ID"),
    "bad_or_blank_required_date": Rule("critical", "birth, START or observation date is blank or impossible"),
    "date_before_birth": Rule("critical", "record is dated before the patient was born"),
    "non_numeric_value": Rule("critical", "numeric lab without a usable number"),
    "conflicting_patient_rows": Rule("high", "one patient Id with different details; no safe way to choose"),
    "ecg_trace": Rule("high", "raw heart trace, possibly identifying"),
    "unknown_or_missing_unit": Rule("high", "numeric lab in a unit we cannot convert"),
    "bad_optional_date": Rule("medium", "STOP or death date is impossible; blanked"),
    "stop_before_start": Rule("medium", "STOP is before START; STOP blanked"),
    "after_death": Rule("medium", "dated after the patient died; often a death certificate"),
    "after_run_date": Rule("medium", "dated in the future"),
    "unusual_lab_value": Rule("medium", "outside the usual range, after conversion"),
    "unit_relabelled": Rule("low", "unit label corrected, value unchanged"),
    "unit_converted": Rule("low", "value converted to the target unit"),
    "drug_name_normalized": Rule("low", "drug name replaced by its generic name"),
    "timestamp_to_date": Rule("low", "timestamp cut to its calendar date, no time zone shift"),
}

# --- Privacy ---------------------------------------------------------------
MIN_COUNT = 10             # the smallest group any count may describe
MAX_AGE_SHOWN = 90         # ages from here up become one group
MAX_SHIFT_DAYS = 365       # each patient's dates move by 1 to this many days, either way
# In the project folder, gitignored, and never inside the output folder.
STATE_DIR = Path(__file__).parent.parent / ".clinguard"
SECRET_FILE = STATE_DIR / "secret.key"
HISTORY_FILE = STATE_DIR / "history.sqlite"  # patient sets behind released counts
# Demo stores never share a key or a history with the main store.
DEMO_SECRET_FILE = STATE_DIR / "demo" / "secret.key"
DEMO_HISTORY_FILE = STATE_DIR / "demo" / "history.sqlite"
