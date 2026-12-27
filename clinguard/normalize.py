"""Clean the four raw tables: dates, duplicates, blanks, units, drug names, patient checks.

Each file goes through the same three tables:
  staged_<file>  trimmed text, parsed dates, and which rows are exact duplicates
  judged_<file>  the first rule that removes the row (removed_by), and one true/false
                 column for every rule that only flags or fixes it
  <file>         the clean rows

REMOVE and MARK below hold the rules as SQL conditions, in the order they apply.
"""
from datetime import date

import duckdb

from . import config
from .drugs import generic_name
from .ingest import quote

TIMESTAMP_OR_DATE = r"\d{4}-\d{2}-\d{2}(T([01]\d|2[0-3]):[0-5]\d:[0-5]\dZ)?"
NUMBER = r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?"

# The date column that every row must have.
REQUIRED_DATE = {"patients": "BIRTHDATE", "conditions": "START",
                 "medications": "START", "observations": "DATE"}
OPTIONAL_DATE = {"patients": "DEATHDATE", "conditions": "STOP", "medications": "STOP"}

_RECORD_REMOVE = {
    "blank_required_field": "CODE IS NULL",
    "unknown_patient": "birth_date IS NULL",
    "bad_or_blank_required_date": "main_date IS NULL",
    "date_before_birth": "main_date < birth_date",
}
REMOVE = {
    "patients": {
        "blank_required_field": "Id IS NULL",
        "bad_or_blank_required_date": "main_date IS NULL",
        "conflicting_patient_rows": "rows_for_id > 1",
    },
    "conditions": _RECORD_REMOVE,
    "medications": _RECORD_REMOVE,
    "observations": _RECORD_REMOVE | {
        "non_numeric_value": "is_numeric AND number IS NULL",
        "ecg_trace": f"CODE = '{config.ECG_TRACE}'",
        "unknown_or_missing_unit": "is_numeric AND NOT unit_ok",
    },
}

_RECORD_MARK = {
    "after_death": "main_date > death_date",
    "after_run_date": "main_date > $today",
    "timestamp_to_date": "main_was_timestamp",
}
# Compared as written, so a STOP earlier on the same day is caught too.
_STOP_MARK = {
    "bad_optional_date": "STOP IS NOT NULL AND other_date IS NULL",
    "stop_before_start": """other_date IS NOT NULL AND
        left(STOP, least(length(STOP), length(START))) <
        left(START, least(length(STOP), length(START)))""",
}
MARK = {
    "patients": {
        "bad_optional_date": "DEATHDATE IS NOT NULL AND (other_date IS NULL OR other_date < main_date)",
        "after_run_date": "main_date > $today OR other_date > $today",
        "timestamp_to_date": "main_was_timestamp",
    },
    "conditions": _RECORD_MARK | _STOP_MARK,
    "medications": _RECORD_MARK | _STOP_MARK | {
        "drug_name_normalized": "DESCRIPTION IS DISTINCT FROM drug",
    },
    "observations": _RECORD_MARK | {
        "unusual_lab_value": "is_numeric AND (final_number < usual_low OR final_number > usual_high)",
        "unit_relabelled": "new_unit IS NOT NULL AND NOT converts",
        "unit_converted": "coalesce(converts, false)",
    },
}


def age_sql(birth: str, day: str) -> str:
    """Completed years. Someone born on 29 February turns a year older on 1 March."""
    return f"""(year({day}) - year({birth}) - CASE WHEN
        month({day}) * 100 + day({day}) < month({birth}) * 100 + day({birth})
        THEN 1 ELSE 0 END)"""


AGE = age_sql("birth_date", "main_date")
STOP_DATE = "CASE WHEN NOT bad_optional_date AND NOT stop_before_start THEN other_date END AS stop_date"
CLEAN_COLUMNS = {
    "patients": """Id AS patient_id, main_date AS birth_date,
        CASE WHEN NOT bad_optional_date THEN other_date END AS death_date,
        SSN AS ssn, DRIVERS AS drivers, PASSPORT AS passport,
        "FIRST" AS first_name, "LAST" AS last_name, SUFFIX AS suffix, MAIDEN AS maiden_name,
        ADDRESS AS address, MARITAL AS marital, RACE AS race, ETHNICITY AS ethnicity,
        GENDER AS gender""",
    "conditions": f"""PATIENT AS patient_id, ENCOUNTER AS encounter_id, main_date AS start_date,
        {STOP_DATE}, {AGE} AS age, CODE AS code, DESCRIPTION AS description""",
    "medications": f"""PATIENT AS patient_id, ENCOUNTER AS encounter_id, PAYER AS payer_id,
        main_date AS start_date, {STOP_DATE}, {AGE} AS age, CODE AS code, drug,
        REASONCODE AS reason_code, REASONDESCRIPTION AS reason""",
    "observations": f"""PATIENT AS patient_id, ENCOUNTER AS encounter_id, main_date AS obs_date,
        {AGE} AS age, CODE AS code, DESCRIPTION AS description, final_number AS value_number,
        CASE WHEN NOT is_numeric THEN VALUE END AS value_text, final_unit AS unit""",
}


def run(con: duckdb.DuckDBPyConnection, columns: dict[str, list[str]], today: date) -> None:
    """Turn raw_<file> into clean <file> tables and fill row_log. Patients go first."""
    con.execute("CREATE TABLE row_log (file VARCHAR, row_number BIGINT, rule VARCHAR)")
    _make_lookups(con)
    for name in config.REQUIRED_COLUMNS:
        _stage(con, name, columns[name])
        _judge(con, name, today)
        _log(con, name)
        marks = ", ".join(rule for rule in MARK[name] if config.RULES[rule].severity == "medium")
        con.execute(f"""CREATE TABLE {name} AS
            SELECT row_number, {CLEAN_COLUMNS[name]}, {marks}
            FROM judged_{name} WHERE removed_by IS NULL""")


def _make_lookups(con) -> None:
    """Put the config tables into DuckDB so the SQL can join them."""
    _table(con, "lab_units", "code VARCHAR, unit VARCHAR",
           [(code, lab["unit"]) for code, lab in config.LAB_UNITS.items()])
    _table(con, "unit_rules", """code VARCHAR, written VARCHAR, unit VARCHAR,
           factor DOUBLE, "offset" DOUBLE, low DOUBLE, high DOUBLE""", config.UNIT_RULES)
    _table(con, "usual_range", "code VARCHAR, low DOUBLE, high DOUBLE",
           [(code, *limits) for code, limits in config.USUAL_RANGE.items()])
    drugs = con.execute("""SELECT DISTINCT nullif(trim(CODE), ''), nullif(trim(DESCRIPTION), '')
                           FROM raw_medications WHERE nullif(trim(CODE), '') IS NOT NULL""").fetchall()
    _table(con, "drug_names", "code VARCHAR, description VARCHAR, drug VARCHAR, reviewed BOOLEAN",
           [(code, text, *generic_name(code, text)) for code, text in drugs])


def _table(con, name: str, columns: str, rows: list[tuple]) -> None:
    """Create a small table and fill it in one statement."""
    con.execute(f"CREATE TABLE {name} ({columns})")
    if rows:
        marks = ", ".join(["(" + ", ".join("?" * len(rows[0])) + ")"] * len(rows))
        con.execute(f"INSERT INTO {name} VALUES {marks}", [value for row in rows for value in row])


def _date(column: str) -> str:
    """The calendar date as written, or NULL if the full value is not a real date."""
    return (f"CASE WHEN regexp_full_match({column}, '{TIMESTAMP_OR_DATE}') "
            f"THEN try_cast(left({column}, 10) AS DATE) END")


def _stage(con, name: str, columns: list[str]) -> None:
    original = ", ".join(quote(column) for column in columns)
    trimmed = ", ".join(f"nullif(trim({quote(c)}), '') AS {quote(c)}" for c in columns)
    main, other = REQUIRED_DATE[name], OPTIONAL_DATE.get(name)
    # Duplicates are found on the full original row, before timestamps are cut to dates.
    con.execute(f"""CREATE TABLE staged_{name} AS
        WITH numbered AS (
            SELECT rowid + 1 AS row_number, * FROM raw_{name}
        ), marked AS (
            SELECT *, row_number() OVER (PARTITION BY {original} ORDER BY row_number) > 1
                   AS is_duplicate FROM numbered
        ), trimmed AS (
            SELECT row_number, is_duplicate, {trimmed} FROM marked
        )
        SELECT *, {_date(main)} AS main_date, length({main}) > 10 AS main_was_timestamp,
               {_date(other) if other else 'NULL'} AS other_date
        FROM trimmed""")
    con.execute(f"DROP TABLE raw_{name}")


def _source(name: str) -> str:
    """The staged rows plus whatever the rules for this file need to look up."""
    if name == "patients":
        return """SELECT *, count(*) FILTER (NOT is_duplicate) OVER (PARTITION BY Id) AS rows_for_id
                  FROM staged_patients"""
    with_patient = f"""SELECT s.*, p.birth_date, p.death_date
                       FROM staged_{name} s LEFT JOIN patients p ON p.patient_id = s.PATIENT"""
    if name == "medications":
        return f"""SELECT r.*, d.drug FROM ({with_patient}) r LEFT JOIN drug_names d
                   ON d.code = r.CODE AND d.description IS NOT DISTINCT FROM r.DESCRIPTION"""
    if name == "observations":
        return _observation_source(with_patient)
    return with_patient


def _observation_source(with_patient: str) -> str:
    # A lab missing from lab_units.json is accepted only if the file gives it a single unit.
    return f"""
        WITH typed AS (
            SELECT r.*, u.unit AS target_unit,
                   coalesce(lower(r.TYPE) = 'numeric', false) OR u.unit IS NOT NULL AS is_numeric,
                   CASE WHEN regexp_full_match(r.VALUE, '{NUMBER}')
                        THEN try_cast(r.VALUE AS DOUBLE) END AS number
            FROM ({with_patient}) r LEFT JOIN lab_units u ON u.code = r.CODE
        ), mixed AS (
            SELECT CODE FROM typed WHERE is_numeric AND target_unit IS NULL
            GROUP BY CODE HAVING count(DISTINCT UNITS) > 1
        ), converted AS (
            SELECT t.*, c.unit AS new_unit, c.factor <> 1 OR c."offset" <> 0 AS converts,
                   coalesce(c.unit, t.UNITS) AS final_unit,
                   CASE WHEN NOT is_numeric THEN NULL
                        WHEN c.factor <> 1 OR c."offset" <> 0
                        THEN round(number * c.factor + c."offset", {config.CONVERTED_DECIMALS})
                        ELSE number END AS final_number
            FROM typed t LEFT JOIN unit_rules c
              ON c.code = t.CODE AND c.written = t.UNITS
             AND (c.low IS NULL OR t.number >= c.low) AND (c.high IS NULL OR t.number < c.high)
        )
        SELECT v.*, g.low AS usual_low, g.high AS usual_high,
               CASE WHEN final_unit IS NULL THEN false
                    WHEN target_unit IS NOT NULL THEN final_unit = target_unit
                    ELSE v.CODE NOT IN (SELECT CODE FROM mixed WHERE CODE IS NOT NULL)
               END AS unit_ok
        FROM converted v LEFT JOIN usual_range g ON g.code = v.CODE"""


def _judge(con, name: str, today: date) -> None:
    removals = " ".join(f"WHEN {test} THEN '{rule}'" for rule, test in REMOVE[name].items())
    marks = ", ".join(f"coalesce({test}, false) AS {rule}" for rule, test in MARK[name].items())
    con.execute(f"""CREATE TABLE judged_{name} AS
        SELECT *, CASE WHEN is_duplicate THEN 'exact_duplicate' {removals} END AS removed_by, {marks}
        FROM ({_source(name)})""", {"today": today})
    con.execute(f"DROP TABLE staged_{name}")


def _log(con, name: str) -> None:
    """Log one line per removed row, and one per rule for each kept row it touched."""
    con.execute(f"""INSERT INTO row_log SELECT '{name}', row_number, removed_by
                    FROM judged_{name} WHERE removed_by IS NOT NULL""")
    for rule in MARK[name]:
        con.execute(f"""INSERT INTO row_log SELECT '{name}', row_number, '{rule}'
                        FROM judged_{name} WHERE removed_by IS NULL AND {rule}""")
