"""Loads a research question from a small JSON file and checks it."""
import json
from dataclasses import dataclass, fields
from pathlib import Path

from . import config
from .ingest import DataError

DEFAULT_FILE = Path(__file__).parent.parent / "questions" / "default.json"
AFTER_FIRST_DRUG = "after_first_drug_date"  # strictly later calendar day
ANY_TIME = "any_time"


@dataclass(frozen=True)
class Question:
    question: str        # the question in words
    diagnosis_code: str  # SNOMED, diagnosed on any date
    drug: str            # generic ingredient name
    min_age: int         # completed years on the first drug date
    lab_code: str        # LOINC
    lab_unit: str
    lab_above: float     # strictly above
    lab_timing: str      # AFTER_FIRST_DRUG or ANY_TIME


def load(path: str | Path = DEFAULT_FILE) -> Question:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError:
        raise DataError("cannot open the question file") from None
    except ValueError:
        raise DataError("the question file is not valid JSON") from None

    expected = {field.name: field.type for field in fields(Question)}
    if not isinstance(raw, dict) or set(raw) != set(expected):
        raise DataError(f"a question file needs exactly these fields: {', '.join(expected)}")
    for name, kind in expected.items():
        allowed = (int, float) if kind is float else kind
        if isinstance(raw[name], bool) or not isinstance(raw[name], allowed):
            raise DataError(f"question field '{name}' must be of type {kind.__name__}")

    question = Question(**raw | {"drug": raw["drug"].strip().lower()})
    if question.lab_timing not in (AFTER_FIRST_DRUG, ANY_TIME):
        raise DataError(f"lab_timing must be {AFTER_FIRST_DRUG} or {ANY_TIME}")
    lab = config.LAB_UNITS.get(question.lab_code)
    if lab and lab["unit"] != question.lab_unit:
        raise DataError(f"lab {question.lab_code} is stored in {lab['unit']}, so lab_unit must be too")
    return question
