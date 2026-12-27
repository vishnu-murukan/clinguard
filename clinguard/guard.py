"""The small-count guard: the only way a count leaves this program.

A count is released only if the group, everyone outside it, and its difference from every
earlier released group are each either empty (outside and difference only) or MIN_COUNT or more.

The sets behind released counts are kept in a private file, because only the sets themselves
can show that two groups differ by one person. Checking and saving happen under one lock,
so two requests at the same moment cannot slip past each other.
"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import config, query, question, store
from .ingest import DataError

# One text for every refusal, so the wording never tells which rule was broken.
REFUSAL = (f"Refused: this answer, or its difference from the whole dataset or from an earlier "
           f"answer, would describe fewer than {config.MIN_COUNT} patients.")


class History:
    """The patient sets already released, kept separately for each store."""

    def __init__(self, path: str | Path, store_id: str):
        self.path, self.store_id = Path(path), store_id

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch(mode=0o600)
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")  # one process or thread at a time
            con.execute("CREATE TABLE IF NOT EXISTS released (store_id TEXT, patients TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS started (store_id TEXT PRIMARY KEY)")
            yield con
            con.execute("COMMIT")
        except sqlite3.DatabaseError:
            raise DataError("the query history cannot be read, so no count can be released") from None
        finally:
            con.close()  # anything not committed is undone

    def _sets(self, con) -> list[set[str]]:
        rows = con.execute("SELECT patients FROM released WHERE store_id = ?", [self.store_id])
        return [set(json.loads(row[0])) for row in rows]

    def release(self, patients: set[str], everyone: int) -> int | None:
        """The count if it is safe to release, otherwise None. A released set is saved."""
        with self._locked() as con:
            return self._release(con, patients, everyone)

    def _release(self, con, patients: set[str], everyone: int) -> int | None:
        if len(patients) < config.MIN_COUNT or _too_small(everyone - len(patients)):
            return None
        earlier = self._sets(con)
        if any(_too_small(len(patients ^ other)) for other in earlier):
            return None
        if patients not in earlier:
            con.execute("INSERT INTO released VALUES (?, ?)", [self.store_id, json.dumps(sorted(patients))])
        return len(patients)

    def start(self, first_sets: list[set[str]], everyone: int, again: bool = False) -> None:
        """For a store with no history yet, release these sets before anything else."""
        with self._locked() as con:
            if again:
                con.execute("DELETE FROM released WHERE store_id = ?", [self.store_id])
                con.execute("DELETE FROM started WHERE store_id = ?", [self.store_id])
            if self._has_started(con):
                return
            con.execute("INSERT INTO started VALUES (?)", [self.store_id])
            for patients in first_sets:
                self._release(con, patients, everyone)

    def _has_started(self, con) -> bool:
        return con.execute("SELECT 1 FROM started WHERE store_id = ?", [self.store_id]).fetchone() is not None

    def has_started(self) -> bool:
        with self._locked() as con:
            return self._has_started(con)

    def size(self) -> int:
        with self._locked() as con:
            return len(self._sets(con))


def _too_small(n: int) -> bool:
    return 0 < n < config.MIN_COUNT


class GuardedStore:
    """The private store behind the guard. The API, the commands and the report all use this."""

    def __init__(self, folder: str | Path, history_file: str | Path | None = None):
        """Without a history_file, the store itself decides: the main history or the demo one."""
        self.folder, self.history_file = Path(folder), history_file

    @contextmanager
    def _open(self):
        # Opened for each request, so a new pipeline run is picked up at once.
        con = store.open_store(self.folder)
        try:
            info = store.read_info(con)
            usual = config.DEMO_HISTORY_FILE if info.demo else config.HISTORY_FILE
            yield con, History(self.history_file or usual, info.store_id)
        finally:
            con.close()

    def _start(self, con, history: History, again: bool = False) -> None:
        """The store's default question goes first, so no other query can block it."""
        if history.has_started() and not again:
            return  # saves working out the default question; start() checks again under the lock
        found = query.steps(con, _default_question(con))
        history.start(_answer_first(found), len(found[0][1]), again)

    def default_question(self) -> question.Question:
        with self._open() as (con, _):
            return _default_question(con)

    def count(self, ask: question.Filters) -> int | None:
        """Only the final count. None means refused."""
        with self._open() as (con, history):
            self._start(con, history)
            found = query.steps(con, ask)
            return history.release(found[-1][1], len(found[0][1]))

    def funnel(self, ask: question.Filters) -> list[dict]:
        """Every step's count, or None where hidden. The last step is the answer."""
        with self._open() as (con, history):
            self._start(con, history)
            found = query.steps(con, ask)
            everyone = len(found[0][1])
            # The answer matters most, so it is released before the steps leading to it.
            answer = history.release(found[-1][1], everyone)
            counts = [history.release(patients, everyone) for _, patients in found[:-1]] + [answer]
            return [{"step": label, "count": n} for (label, _), n in zip(found, counts)]

    def release_set(self, patients: set[str]) -> int | None:
        """For `verify`, which has already worked out the set."""
        with self._open() as (con, history):
            self._start(con, history)
            everyone = con.execute("SELECT count(*) FROM patients").fetchone()[0]
            return history.release(patients, everyone)

    def clear_history(self) -> None:
        with self._open() as (con, history):
            self._start(con, history, again=True)

    def history_size(self) -> int:
        with self._open() as (_, history):
            return history.size()


def _default_question(con) -> question.Question:
    return question.Question.model_validate_json(store.read_info(con).default_question)


def _answer_first(found: list[tuple[str, set[str]]]) -> list[set[str]]:
    sets = [patients for _, patients in found]
    return [sets[-1], *sets[:-1]]


def as_text(count: int | None) -> str:
    return REFUSAL if count is None else f"{count:,}"


def funnel_lines(funnel: list[dict]) -> list[str]:
    """A hidden step never says why, because the reason would be a clue."""
    return [f"{'hidden' if s['count'] is None else format(s['count'], ','):>8}  {s['step']}" for s in funnel]
