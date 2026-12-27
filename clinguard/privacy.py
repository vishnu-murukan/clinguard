"""Made-up IDs, date shifting and age grouping: turns the clean tables into private ones.

Records at age 90 or over keep no date, only day_after_90: 1 for the patient's first such day,
2 for the next, and so on. A date there would give the exact age away when set against
an earlier record. Every other record has its shifted date and day_after_90 = 0.
"""
import hashlib
import hmac
import secrets
from datetime import date
from pathlib import Path

from . import config
from .ingest import DataError
from .normalize import age_sql

MADE_UP_ID = r"(PAT|ENC|PAY|NAM|ADR|SSN|DRV|PPT)-[0-9a-f]{24}"
_FLAGS = "s.after_death, s.after_run_date"


def new_secret(path: Path) -> bytes:
    """Make a random key and save it, replacing any key already there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(secrets.token_hex(32), encoding="ascii")
    return bytes.fromhex(path.read_text(encoding="ascii"))


def load_secret(path: Path | None = None) -> bytes:
    """Read the secret key, creating a random one on the first run. Never print it."""
    path = path or config.SECRET_FILE
    if not path.exists():
        return new_secret(path)
    try:
        secret = bytes.fromhex(path.read_text(encoding="ascii").strip())
    except ValueError:
        secret = b""
    if len(secret) < 32:
        raise DataError("the secret key file is damaged; move it away and run again for a new one")
    return secret


class Disguise:
    """Everything that depends on the secret key."""

    def __init__(self, secret: bytes):
        self._secret = secret

    def _digest(self, label: str, value: str) -> str:
        return hmac.new(self._secret, f"{label}:{value}".encode(), hashlib.sha256).hexdigest()

    def made_up_id(self, kind: str, value: str) -> str:
        """The label is part of the hash, so equal values of different kinds never match."""
        return f"{kind}-{self._digest(kind, value)[:24]}"

    def day_shift(self, patient_id: str) -> int:
        """One whole number of days per patient, up to a limit either way, never 0."""
        limit = config.MAX_SHIFT_DAYS
        number = int(self._digest("shift", patient_id), 16) % (2 * limit)
        return number - limit if number < limit else number - limit + 1


def build(con, target: str, disguise: Disguise, today: date, shift_dates: bool = True) -> None:
    """Create the four private tables in the attached database `target`.

    shift_dates=False exists only to show that shifting does not change an answer.
    Rows are sorted by made-up ID, so their order gives no link back to the raw files.
    """
    con.create_function("made_up_id", disguise.made_up_id, ["VARCHAR", "VARCHAR"], "VARCHAR")
    con.create_function("day_shift", disguise.day_shift, ["VARCHAR"], "INTEGER")
    try:
        _make_maps(con, today, shift_dates)
        _patients(con, target)
        _conditions(con, target)
        _medications(con, target)
        _observations(con, target)
    finally:
        con.remove_function("made_up_id")
        con.remove_function("day_shift")


def _make_maps(con, today: date, shift_dates: bool) -> None:
    """In memory only: original ID -> made-up ID, shift and age group."""
    old = config.MAX_AGE_SHOWN
    con.execute("""CREATE OR REPLACE TEMP VIEW events AS
        SELECT patient_id, encounter_id, start_date AS day, age FROM conditions
        UNION ALL SELECT patient_id, encounter_id, start_date, age FROM medications
        UNION ALL SELECT patient_id, encounter_id, obs_date, age FROM observations""")
    # 90 or over at any record, at death, or today if no death is recorded.
    con.execute(f"""CREATE OR REPLACE TEMP TABLE patient_map AS
        SELECT p.patient_id, p.birth_date, made_up_id('PAT', p.patient_id) AS new_id,
               {"day_shift(p.patient_id)" if shift_dates else "0"} AS shift,
               greatest(coalesce(e.oldest, 0),
                        {age_sql("p.birth_date", "coalesce(p.death_date, $today)")}) >= {old}
               AS aged_90_plus
        FROM patients p LEFT JOIN
             (SELECT patient_id, max(age) AS oldest FROM events GROUP BY patient_id) e
             USING (patient_id)""", {"today": today})
    con.execute("""CREATE OR REPLACE TEMP TABLE encounter_map AS
        SELECT encounter_id, made_up_id('ENC', encounter_id) AS new_id
        FROM (SELECT DISTINCT encounter_id FROM events WHERE encounter_id IS NOT NULL)""")
    con.execute("""CREATE OR REPLACE TEMP TABLE payer_map AS
        SELECT payer_id, made_up_id('PAY', payer_id) AS new_id
        FROM (SELECT DISTINCT payer_id FROM medications WHERE payer_id IS NOT NULL)""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE old_age_days AS
        SELECT patient_id, day,
               row_number() OVER (PARTITION BY patient_id ORDER BY day) AS day_after_90
        FROM (SELECT DISTINCT patient_id, day FROM events WHERE age >= {old})""")


def _patients(con, target: str) -> None:
    old = config.MAX_AGE_SHOWN
    con.execute(f"""CREATE TABLE {target}.patients AS
        SELECT m.new_id AS patient_id,
               made_up_id('NAM', concat_ws('|', first_name, last_name, suffix, maiden_name)) AS name_id,
               made_up_id('ADR', address) AS address_id,
               made_up_id('SSN', ssn) AS ssn_id,
               made_up_id('DRV', drivers) AS drivers_id,
               made_up_id('PPT', passport) AS passport_id,
               CASE WHEN NOT aged_90_plus THEN p.birth_date + shift END AS birth_date,
               p.death_date IS NOT NULL AS died,
               CASE WHEN {age_sql("p.birth_date", "p.death_date")} < {old}
                    THEN p.death_date + shift END AS death_date,
               aged_90_plus, marital, race, ethnicity, gender, bad_optional_date, after_run_date
        FROM patients p JOIN patient_map m USING (patient_id)
        ORDER BY m.new_id""")


def _record_sql(day: str, new_day: str, rest: str, table: str, joins: str = "") -> str:
    """The part every record table shares: IDs, shifted date, day order and grouped age."""
    old = config.MAX_AGE_SHOWN
    return f"""
        SELECT m.new_id AS patient_id, e.new_id AS encounter_id,
               CASE WHEN s.age < {old} THEN s.{day} + m.shift END AS {new_day},
               coalesce(d.day_after_90, 0) AS day_after_90,
               least(s.age, {old}) AS age, {rest}
        FROM {table} s
        JOIN patient_map m USING (patient_id)
        LEFT JOIN encounter_map e USING (encounter_id)
        LEFT JOIN old_age_days d ON s.age >= {old} AND d.patient_id = s.patient_id AND d.day = s.{day}
        {joins}
        ORDER BY m.new_id, day_after_90, {new_day}, s.code"""


def _stop_date() -> str:
    return (f"CASE WHEN {age_sql('m.birth_date', 's.stop_date')} < {config.MAX_AGE_SHOWN} "
            "THEN s.stop_date + m.shift END AS stop_date")


def _conditions(con, target: str) -> None:
    rest = f"{_stop_date()}, s.code, s.description, {_FLAGS}, s.bad_optional_date, s.stop_before_start"
    con.execute(f"CREATE TABLE {target}.conditions AS "
                + _record_sql("start_date", "start_date", rest, "conditions"))


def _medications(con, target: str) -> None:
    rest = f"""{_stop_date()}, y.new_id AS payer_id, s.code, s.drug, s.reason_code, s.reason,
               {_FLAGS}, s.bad_optional_date, s.stop_before_start"""
    con.execute(f"CREATE TABLE {target}.medications AS "
                + _record_sql("start_date", "start_date", rest, "medications",
                              "LEFT JOIN payer_map y USING (payer_id)"))


def _observations(con, target: str) -> None:
    rest = f"s.code, s.description, s.value_number, s.value_text, s.unit, {_FLAGS}, s.unusual_lab_value"
    con.execute(f"CREATE TABLE {target}.observations AS "
                + _record_sql("obs_date", "obs_date", rest, "observations"))
