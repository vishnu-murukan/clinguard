"""Every code, unit, threshold and rule in one place.

Nothing here is a patient ID, a data path or an expected answer.
"""
import json
from pathlib import Path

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

# (code, unit as written) -> correct label. The value does not change.
UNIT_RELABEL = {
    ("6768-6", "[iU]/L"): "U/L",   # ALP
    ("1742-6", "[iU]/L"): "U/L",   # ALT
    ("1920-8", "[iU]/L"): "U/L",   # AST
    # This LOINC code is defined per 1.73 m2, so plain mL/min is taken as a short label.
    ("33914-3", "mL/min"): "mL/min/{1.73_m2}",
}

# (code, unit as written) -> (factor, offset). new value = value * factor + offset
UNIT_CONVERT = {
    (HBA1C, "mmol/mol"): (0.09148, 2.152),
}
CONVERTED_DECIMALS = 2  # stops a converted 5.7 landing a hair above 5.7

# Labs whose written unit cannot be trusted, because the value gives it away.
# Globulin: "g/L" values up to this limit are already on the g/dL scale.
GLOBULIN_MAX_G_DL = 10.0
# Total protein: "g/dL" values from this limit up are really g/L. Protein that high
# is impossible, and albumin + globulin from the same blood draw agrees with value / 10.
TOTAL_PROTEIN_MIN_G_L = 20.0

# --- Rules -----------------------------------------------------------------
REJECT, QUARANTINE, FLAG, FIX = "reject", "quarantine", "keep and flag", "fix and log"
SEVERITY_ACTION = {"critical": REJECT, "high": QUARANTINE, "medium": FLAG, "low": FIX}

RULE_SEVERITY = {
    "bad_or_blank_required_date": "critical",
    "date_before_birth": "critical",
    "unknown_patient": "critical",
    "non_numeric_value": "critical",
    "unknown_or_missing_unit": "high",
    "ecg_trace": "high",
    "stop_before_start": "medium",
    "after_death": "medium",
    "after_run_date": "medium",
    "unusual_lab_value": "medium",
    "exact_duplicate": "low",
    "unit_relabelled": "low",
    "unit_converted": "low",
    "drug_name_normalized": "low",
    "timestamp_to_date": "low",
}

# --- Privacy ---------------------------------------------------------------
MIN_COUNT = 10             # counts below this are refused
MAX_AGE_SHOWN = 90         # ages from here up become one group
STATE_DIR = Path(".clinguard")            # gitignored, never inside the output folder
SECRET_FILE = STATE_DIR / "secret.key"
