"""Leak scan: searches every output for original values. Findings give places, never values.

A leak is any original patient, encounter or payer ID, SSN, licence, passport, full name,
address, or the secret key, anywhere inside a text. One leak fails the run.

Single names and very short values are counted separately as "possible": a surname such as
White is also an ordinary word, so a match there does not prove a leak.
"""
import csv
import re
from pathlib import Path

from . import store
from .privacy import MADE_UP_ID

MIN_LENGTH = 6  # shorter values turn up inside ordinary text by chance
_WORD = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")


class LeakScanner:
    def __init__(self, con, secret: bytes):
        """Collect the original values from every row read, including rejected ones."""
        exact = {secret.hex()}
        for table, column in [
            ("patients", "Id"), ("patients", "SSN"), ("patients", "DRIVERS"), ("patients", "PASSPORT"),
            ("patients", "ADDRESS"), ("conditions", "PATIENT"), ("conditions", "ENCOUNTER"),
            ("medications", "PATIENT"), ("medications", "ENCOUNTER"), ("medications", "PAYER"),
            ("observations", "PATIENT"), ("observations", "ENCOUNTER"),
        ]:
            exact.update(row[0].lower() for row in con.execute(
                f'SELECT DISTINCT "{column}" FROM judged_{table} WHERE "{column}" IS NOT NULL').fetchall())

        self._words = {value for value in exact if len(value) < MIN_LENGTH}
        for first, last, maiden in con.execute(
                'SELECT DISTINCT "FIRST", "LAST", MAIDEN FROM judged_patients').fetchall():
            for clean in (str, _without_digits):  # the source adds digits to names
                names = [clean(name).lower() for name in (first, last, maiden) if name]
                self._words.update(name for name in names if name)
                if first and last:
                    exact.update((f"{names[0]} {names[1]}", f"{names[1]}, {names[0]}", f"{names[1]} {names[0]}"))
        self._exact = {value for value in exact if len(value) >= MIN_LENGTH}
        self._words.update(value for value in exact if len(value) < MIN_LENGTH)
        self._lengths = sorted({len(value) for value in self._exact})

    def scan(self, folder: Path) -> dict:
        """Scan every file in the folder."""
        results = [self.scan_file(path) for path in sorted(folder.iterdir())]
        return {
            "values_searched_for": len(self._exact),
            "places_scanned": sum(len(r) for r in results),
            "leaks": {place: n for r in results for place, (n, _) in r.items() if n},
            "possible_name_words": {place: n for r in results for place, (_, n) in r.items() if n},
        }

    def scan_file(self, path: Path) -> dict[str, tuple[int, int]]:
        """Place -> (leaks, possible name words)."""
        if path.suffix == ".duckdb":
            # Read through DuckDB: the file is compressed, so searching its bytes would miss text.
            con = store.open_store(path.parent)
            try:
                tables = {f"{path.name} {table}": (table, names) for table, names in store.columns(con).items()}
                return self._scan_tables(con, tables)
            finally:
                con.close()
        if path.suffix == ".csv":
            return self._scan_csv(path)
        return {path.name: self._scan_texts([path.read_text(encoding="utf-8")])}

    def _scan_csv(self, path: Path) -> dict[str, tuple[int, int]]:
        with open(path, encoding="utf-8", newline="") as file:
            header, *rows = csv.reader(file)
        columns: dict[str, set[str]] = {name: {name} for name in header}
        for row in rows:
            for n, value in enumerate(row):  # a value past the last column is still scanned
                columns.setdefault(header[n] if n < len(header) else "extra", set()).add(value)
        return {f"{path.name}.{name}": self._scan_texts(list(values)) for name, values in columns.items()}

    def _scan_tables(self, con, tables: dict) -> dict[str, tuple[int, int]]:
        found = {}
        for place, (table, names) in tables.items():
            for name in names:
                values = con.execute(f"""SELECT DISTINCT CAST("{name}" AS VARCHAR) AS v FROM {table}
                    WHERE v IS NOT NULL AND NOT regexp_full_match(v, '{MADE_UP_ID}|[0-9.:-]{{1,5}}|true|false')
                    """).fetchall()
                found[f"{place}.{name}"] = self._scan_texts([name] + [value[0] for value in values])
        return found

    def _scan_texts(self, texts: list[str]) -> tuple[int, int]:
        leaks, words = 0, set()
        for text in map(str.lower, texts):
            leaks += text in self._exact or self._contains(text)
            words.update(self._words.intersection(_WORD.findall(text)))
        return leaks, len(words)

    def _contains(self, text: str) -> bool:
        return any(text[i:i + size] in self._exact
                   for size in self._lengths if size <= len(text)
                   for i in range(len(text) - size + 1))


def _without_digits(name: str) -> str:
    return re.sub(r"\d", "", name)
