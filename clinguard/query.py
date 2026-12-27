"""Cohort logic: which patients match the filters. Runs on the private store.

This returns sets of made-up patient IDs, for use inside the program only.
Anything shown to a person goes through guard.py.
"""
from .drugs import SEPARATOR
from .question import AFTER_FIRST_DRUG, Filters, lab_name

# Records at age 90 or over have no date, only day_after_90 = 1, 2, 3... Dated records have 0,
# so a higher day_after_90 is always a later day, and dates decide between records that have one.
FIRST_DRUG = """
    WITH first_drug AS (
        SELECT DISTINCT ON (patient_id) patient_id, start_date, day_after_90, age
        FROM medications
        WHERE list_contains(string_split(drug, $separator), $drug)
        ORDER BY patient_id, day_after_90, start_date
    )
    SELECT p.patient_id FROM patients p LEFT JOIN first_drug f USING (patient_id) WHERE true"""
HAS_DIAGNOSIS = """
    AND EXISTS (SELECT 1 FROM conditions c
                WHERE c.patient_id = p.patient_id AND c.code = $diagnosis_code)"""
HAS_DRUG = """
    AND f.patient_id IS NOT NULL"""
OLD_ENOUGH = """
    AND f.age >= $min_age"""
HAS_LAB = """
    AND EXISTS (SELECT 1 FROM observations o
                WHERE o.patient_id = p.patient_id AND o.code = $lab_code
                  AND o.unit = $lab_unit AND o.value_number > $lab_above
                  AND (NOT $after_only OR o.day_after_90 > f.day_after_90
                       OR (o.day_after_90 = f.day_after_90 AND o.obs_date > f.start_date)))"""


def steps(con, ask: Filters) -> list[tuple[str, set[str]]]:
    """The cohort after each filter in turn: (what the step adds, the patients left)."""
    sql, values = FIRST_DRUG, {"separator": SEPARATOR, "drug": ask.drug}
    found = []

    def add(label: str, condition: str = "", **new_values) -> None:
        nonlocal sql
        sql += condition
        values.update(new_values)
        found.append((label, {row[0] for row in con.execute(sql, values).fetchall()}))

    add("All patients in the dataset")
    if ask.diagnosis_code:
        add(f"with diagnosis {ask.diagnosis_code}", HAS_DIAGNOSIS, diagnosis_code=ask.diagnosis_code)
    if ask.drug:
        add(f"who were prescribed {ask.drug}", HAS_DRUG)
    if ask.min_age is not None:
        add(f"aged {ask.min_age} or over on the first {ask.drug} date", OLD_ENOUGH, min_age=ask.min_age)
    if ask.lab_code:
        after = ask.lab_timing == AFTER_FIRST_DRUG
        add(f"with {lab_name(ask)} above {ask.lab_above:g} {ask.lab_unit}"
            + (f" on a later day than the first {ask.drug} date" if after else " on any date"),
            HAS_LAB, lab_code=ask.lab_code, lab_unit=ask.lab_unit, lab_above=ask.lab_above, after_only=after)
    return found


def cohort(con, ask: Filters) -> set[str]:
    return steps(con, ask)[-1][1]
