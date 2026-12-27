"""Cohort logic: which patients match a question. Runs on the cleaned tables.

Patient sets stay inside the program. Only counts are ever shown, through show_count.
"""
from . import config
from .drugs import SEPARATOR
from .question import AFTER_FIRST_DRUG, Question

COHORT_SQL = """
    WITH first_drug AS (
        SELECT patient_id, min(start_date) AS first_date, arg_min(age, start_date) AS age
        FROM medications
        WHERE list_contains(string_split(drug, $separator), $drug)
        GROUP BY patient_id
    )
    SELECT patient_id
    FROM first_drug f
    WHERE f.age >= $min_age
      AND EXISTS (SELECT 1 FROM conditions c
                  WHERE c.patient_id = f.patient_id AND c.code = $diagnosis_code)
      AND EXISTS (SELECT 1 FROM observations o
                  WHERE o.patient_id = f.patient_id AND o.code = $lab_code
                    AND o.unit = $lab_unit AND o.value_number > $lab_above
                    AND (NOT $after_only OR o.obs_date > f.first_date))
"""


def cohort(con, question: Question) -> set[str]:
    rows = con.execute(COHORT_SQL, {
        "separator": SEPARATOR,
        "drug": question.drug,
        "min_age": question.min_age,
        "diagnosis_code": question.diagnosis_code,
        "lab_code": question.lab_code,
        "lab_unit": question.lab_unit,
        "lab_above": question.lab_above,
        "after_only": question.lab_timing == AFTER_FIRST_DRUG,
    }).fetchall()
    return {row[0] for row in rows}


def show_count(patients: set[str]) -> str:
    n = len(patients)
    return f"{n:,}" if n >= config.MIN_COUNT else f"fewer than {config.MIN_COUNT}"
