"""What a researcher may ask: the typed filters, question files and plain explanations.

The API and the question files use the same schema. Unknown fields are refused.
"""
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from . import config
from .ingest import DataError

DEFAULT_FILE = Path(__file__).parent.parent / "questions" / "default.json"
AFTER_FIRST_DRUG = "after_first_drug_date"
ANY_TIME = "any_time"

Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,20}$")]
DrugName = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 -]{0,59}$")]


class Filters(BaseModel):
    """Every filter is optional. A patient must match all the ones given."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    diagnosis_code: Code | None = None  # SNOMED, diagnosed on any date
    drug: DrugName | None = None        # generic ingredient name
    # Completed years on the first drug date. Ages from 90 up are one group, so 90 is the limit.
    min_age: Annotated[int, Field(ge=0, le=config.MAX_AGE_SHOWN)] | None = None
    lab_code: Code | None = None        # LOINC
    lab_unit: Annotated[str, Field(max_length=30)] | None = None
    lab_above: Annotated[float, Field(allow_inf_nan=False)] | None = None  # strictly above
    lab_timing: Literal["after_first_drug_date", "any_time"] = ANY_TIME

    @model_validator(mode="after")
    def _filters_fit_together(self):
        lab = (self.lab_code, self.lab_unit, self.lab_above)
        if None in lab and lab != (None, None, None):
            raise ValueError("lab_code, lab_unit and lab_above must be given together")
        if self.drug is None and self.min_age is not None:
            raise ValueError("min_age is the age on the first drug date, so it needs a drug")
        if self.lab_timing == AFTER_FIRST_DRUG and (self.drug is None or self.lab_code is None):
            raise ValueError(f"{AFTER_FIRST_DRUG} needs a drug and a lab")
        known = config.LAB_UNITS.get(self.lab_code)
        if known and known["unit"] != self.lab_unit:
            raise ValueError(f"this lab is stored in {known['unit']}, so lab_unit must be too")
        return self


class Question(Filters):
    question: Annotated[str, Field(min_length=1, max_length=500)]  # the question in words


def load(path: str | Path = DEFAULT_FILE) -> Question:
    try:
        return Question.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
    except OSError:
        raise DataError("cannot open the question file") from None
    except ValidationError as error:
        problems = "; ".join(f"{p['field']}: {p['problem']}" for p in describe_errors(error.errors()))
        raise DataError(f"the question file is not valid. {problems}") from None
    except ValueError:
        raise DataError("the question file is not valid JSON") from None


def describe_errors(errors) -> list[dict[str, str]]:
    """Which field is wrong and why, without repeating what was sent."""
    return [{"field": ".".join(str(part) for part in e["loc"] if part != "body") or "filters",
             "problem": e["msg"]} for e in errors]


def explain(ask: Filters) -> list[str]:
    """The rules behind an answer, in plain words."""
    rules = ["Each patient is counted once."]
    if ask.diagnosis_code:
        rules.append(f"Diagnosis: SNOMED code {ask.diagnosis_code}, recorded on any date.")
    if ask.drug:
        rules.append(f"Drug: any prescription containing {ask.drug}, including combinations. "
                     "The first drug date is the earliest start date.")
    if ask.min_age is not None:
        rules.append(f"Age: at least {ask.min_age} completed years on the first drug date.")
    if ask.lab_code:
        rules.append(f"Lab: {lab_name(ask)} (LOINC {ask.lab_code}) strictly above "
                     f"{ask.lab_above:g} {ask.lab_unit}. Exactly {ask.lab_above:g} does not count.")
        rules.append("Timing: the lab was on a later calendar day than the first drug date. "
                     "The same day does not count." if ask.lab_timing == AFTER_FIRST_DRUG
                     else "Timing: the lab can be from any date.")
    return rules


def lab_name(ask: Filters) -> str:
    return config.LAB_UNITS.get(ask.lab_code, {}).get("name", "lab")
