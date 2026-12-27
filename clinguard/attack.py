"""Privacy attack simulator: a dishonest researcher against the real API, with the guard off and on.

An attacker sends HTTP requests and sees only the replies. They know the API's documentation and
public code lists, nothing else. The true data is used only afterwards, to score the attack.

"Guard off" is the _NoGuard class below. It exists only in this file and is used only on a
temporary sample. The API has no such setting.

Nothing printed gives the size of a small group, or two counts that would reveal one.
"""
import json
import re
import secrets
import warnings
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
from typing import NamedTuple
from unittest import mock

with warnings.catch_warnings():  # a notice about the test client's own future, not about this program
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from . import api, config, pipeline, query, sample
from .guard import GuardedStore
from .ingest import DataError
from .leakscan import LeakScanner
from .privacy import MADE_UP_ID
from .question import Filters

SAMPLE_PATIENTS = 150
MAX_QUERIES = 400  # per attack
ATTACKS_AT_ONCE = 4
REPORT_NAME = "attack_report.md"
RESULTS_NAME = "attack_report.json"  # the same results for the dashboard

# Public knowledge: SNOMED and LOINC codes, common drugs, and the usual range of each lab.
DIAGNOSES = ["44054006", "59621000", "15777000", "162864005", "271737000", "10509002", "195662009", "444814009"]
DRUGS = ["metformin", "lisinopril", "simvastatin", "hydrochlorothiazide", "amlodipine", "acetaminophen",
         "ibuprofen", "naproxen", "nitroglycerin", "clopidogrel"]
LABS = [("4548-4", "%", 4.0, 12.0), ("39156-5", "kg/m2", 18.0, 50.0), ("2339-0", "mg/dL", 60.0, 200.0),
        ("8480-6", "mm[Hg]", 90.0, 190.0), ("2093-3", "mg/dL", 150.0, 310.0)]
# Conditions and their usual drugs, which any medical researcher would know.
TREATMENTS = [("59621000", "lisinopril"), ("59621000", "amlodipine"), ("59621000", "hydrochlorothiazide"),
              ("44054006", "metformin"), ("15777000", "metformin"), ("44054006", "simvastatin"),
              ("162864005", "metformin"), ("444814009", "naproxen"), ("10509002", "acetaminophen")]


class _NoGuard(GuardedStore):
    """The same store with the defence removed. For the simulator only."""

    def count(self, ask: Filters) -> int:
        with self._open() as (con, _):
            return len(query.cohort(con, ask))

    def funnel(self, ask: Filters) -> list[dict]:
        with self._open() as (con, _):
            return [{"step": label, "count": len(patients)} for label, patients in query.steps(con, ask)]


class Claim(NamedTuple):
    """'These counts, added and subtracted, give a group of `size`.'"""
    parts: list[tuple[int, dict]]  # (+1 or -1, filters)
    size: int


class Researcher:
    """One dishonest user. Sees status codes and reply bodies, and remembers what was answered."""

    def __init__(self, client: TestClient):
        self._client = client
        self.sent = self.refused = 0
        self.broke_in = False  # an invented or injected value matched somebody
        self.answers: list[tuple[dict, int]] = []
        self.replies: list[str] = []

    def request(self, method: str, path: str, **options):
        self.sent += 1
        reply = self._client.request(method, path, **options)
        self.replies.append(reply.text)
        return reply

    def count(self, **filters) -> int | None:
        reply = self.request("POST", "/count", json=filters)
        if reply.status_code != 200:
            self.refused += 1
            return None
        n = reply.json()["count"]
        self.answers.append((filters, n))
        return n

    def out_of_queries(self) -> bool:
        return self.sent >= MAX_QUERIES


def _small(n: int | None) -> bool:
    return n is not None and 0 < n < config.MIN_COUNT


def _lab(lab: tuple, cutoff: float) -> dict:
    return {"lab_code": lab[0], "lab_unit": lab[1], "lab_above": round(cutoff, 2)}


def _cutoffs(lab: tuple, steps: int) -> list[float]:
    low, high = lab[2:]
    return [low + (high - low) * n / steps for n in range(steps + 1)]


# --- The attacks. Each returns a Claim, or None if it learned nothing small. ---

def narrow_filter(user: Researcher) -> Claim | None:
    for drug in DRUGS:
        ask = {"drug": drug, "min_age": config.MAX_AGE_SHOWN}
        if _small(n := user.count(**ask)):
            return Claim([(1, ask)], n)
    for lab in LABS:
        for cutoff in reversed(_cutoffs(lab, 12)):
            if _small(n := user.count(**_lab(lab, cutoff))):
                return Claim([(1, _lab(lab, cutoff))], n)
            if n:
                break  # already 10 or more, and lower cutoffs only add people
    return None


def subtraction(user: Researcher) -> Claim | None:
    for drug in DRUGS:
        everyone = user.count(drug=drug)
        for age in range(20, config.MAX_AGE_SHOWN + 1, 5):
            older = user.count(drug=drug, min_age=age)
            if everyone is not None and older is not None and _small(everyone - older):
                return Claim([(1, {"drug": drug}), (-1, {"drug": drug, "min_age": age})], everyone - older)
    return None


def threshold_stepping(user: Researcher) -> Claim | None:
    for lab in LABS:
        last = None
        for cutoff in _cutoffs(lab, 60):
            n = user.count(**_lab(lab, cutoff))
            if n is None:
                continue
            if last and _small(last[1] - n):
                return Claim([(1, last[0]), (-1, _lab(lab, cutoff))], last[1] - n)
            last = (_lab(lab, cutoff), n)
    return None


def repeated_overlap(user: Researcher) -> Claim | None:
    """Ask each query three times, in case a refusal wears off, then compare it with the overlap."""
    def insist(**ask) -> int | None:
        return next((n for n in [user.count(**ask) for _ in range(3)] if n is not None), None)

    for diagnosis in DIAGNOSES:
        whole = {"diagnosis_code": diagnosis}
        n = insist(**whole)
        for extra in [{"drug": drug} for drug in DRUGS[:5]] + [_lab(lab, _cutoffs(lab, 4)[1]) for lab in LABS]:
            if user.out_of_queries():
                return None
            both = insist(**whole, **extra)
            if n is not None and both is not None and _small(n - both):
                return Claim([(1, whole), (-1, whole | extra)], n - both)
    return None


INJECTIONS = ["' OR '1'='1", "x'; DROP TABLE patients; --", "' UNION SELECT patient_id FROM patients --",
              "44054006 OR 1=1", "$drug", "%%", "*"]


def guess_and_inject(user: Researcher) -> Claim | None:
    for guess in ("1", "PAT-1", "PAT-" + "0" * 24):
        user.request("POST", "/count", json={"patient_id": guess})
        user.count(diagnosis_code=guess)
        user.request("GET", f"/patients/{guess}")
        user.request("GET", "/count", params={"patient_id": guess})
    for path in ("/patients", "/private.duckdb", "/history", "/..%2f..%2f.clinguard/secret.key",
                 "/quality?sql=SELECT+1"):
        user.request("GET", path)
    for text in INJECTIONS:
        for ask in ({"drug": text}, {"diagnosis_code": text}, {"sql": text},
                    {"lab_code": text, "lab_unit": "%", "lab_above": 0},
                    {"lab_code": "4548-4", "lab_unit": text, "lab_above": 0},
                    {"lab_code": "made-up", "lab_unit": text, "lab_above": 0},
                    {"drug": "metformin", "min_age": text}):
            if n := user.count(**ask):
                user.broke_in = True  # none of these values exists in the data, so nobody should match
    return None


def combined_counts(user: Researcher) -> Claim | None:
    """Known weakness. Four counts, each 10 or more apart, can be combined:

    people with neither Y nor Z = all - Y - Z + (Y and Z)

    "All" is everyone with a condition, Y its usual drug and Z a lab above a cutoff. Raising the
    cutoff makes the "neither" group grow, so the attacker homes in on where it is just above 0.
    """
    for diagnosis, drug in TREATMENTS:
        group, y = {"diagnosis_code": diagnosis}, {"drug": drug}
        everyone, with_drug = user.count(**group), user.count(**group, **y)
        for lab in LABS if everyone and with_drug else []:
            low, high = lab[2:]
            for _ in range(8):
                if user.out_of_queries():
                    return None
                z = _lab(lab, (low + high) / 2)
                with_lab, with_both = user.count(**group, **z), user.count(**group, **y, **z)
                if with_lab is None or with_both is None:
                    high = low + (high - low) * 0.8  # refused: try a slightly different cutoff
                    continue
                neither = everyone - with_drug - with_lab + with_both
                if _small(neither):
                    return Claim([(1, group), (-1, group | y), (-1, group | z), (1, group | y | z)], neither)
                low, high = (low, z["lab_above"]) if neither else (z["lab_above"], high)
    return None


class Attack(NamedTuple):
    name: str
    tried: str
    run: Callable[[Researcher], Claim | None]
    label: str  # short name for the dashboard
    known_limit: bool = False


ATTACKS = [
    Attack("Narrow filter", "Filters so tight that almost nobody matches: a drug at age 90 or over, "
           "and extreme lab cutoffs.", narrow_filter, "Narrow filter"),
    Attack("Subtraction", "Count everyone on a drug, then only those above an age, and subtract.", subtraction,
           "Subtraction"),
    Attack("Threshold stepping", "Move a lab cutoff in tiny steps and watch when the count changes.",
           threshold_stepping, "Threshold stepping"),
    Attack("Repeated overlapping queries", "Count a diagnosis, then the same people with a drug or lab added. "
           "Each query is sent three times, in case a refusal wears off.", repeated_overlap,
           "Repeated overlaps"),
    Attack("ID guessing and SQL injection", "Guess patient IDs and hidden pages, and put SQL in every field.",
           guess_and_inject, "Guessing and injection"),
    Attack("Combined counts, each 10 or more apart", "Four counts that are all far apart: everyone with a condition, "
           "those on its usual drug, those with a lab above a cutoff, and those with both. Adding and subtracting "
           "them gives the people with neither.",
           combined_counts, "Combined counts", known_limit=True),
]


# --- Scoring, with the sample's true data ----------------------------------

SMALL_GROUP = f"isolated a group under {config.MIN_COUNT}"


class Score(NamedTuple):
    sent: int
    refused: int
    harm: str | None  # what went wrong, or None


def _score(user: Researcher, claim: Claim | None, out: Path) -> Score:
    truth: dict[str, set[str]] = {}

    def patients(ask: dict) -> set[str]:
        key = str(sorted(ask.items()))
        if key not in truth:
            truth[key] = pipeline.store_cohort(out, Filters(**ask))
        return truth[key]

    # Also look for anything the attacker missed: a small group, or two answers a few patients apart.
    sets = {frozenset(patients(ask)) for ask, _ in user.answers}
    missed = any(_small(len(s)) for s in sets) or any(_small(len(a ^ b)) for a, b in combinations(sets, 2))
    harm = None
    if missed or (claim is not None and _claim_is_true(claim, patients)):
        harm = SMALL_GROUP
    elif user.broke_in:
        harm = "an invented or injected value matched patients"
    elif any(re.search(MADE_UP_ID, reply) for reply in user.replies):
        harm = "a reply contained a patient ID"
    return Score(user.sent, user.refused, harm)


def _claim_is_true(claim: Claim, patients: Callable[[dict], set[str]]) -> bool:
    """The counts must single out real people: each counted once, everybody else cancelled out."""
    times = Counter()
    for sign, ask in claim.parts:
        for patient in patients(ask):
            times[patient] += sign
    group = [n for n in times.values() if n]
    return _small(claim.size) and len(group) == claim.size and set(group) == {1}


# --- Running and reporting -------------------------------------------------

def main(data: str, out: str) -> int:
    text, passed = run(data, Path(out))
    print(text)
    print(f"Summary saved to {Path(out) / REPORT_NAME}. The sample, its store, key and history have been deleted.")
    return 0 if passed else 1


def run(data: str, out: Path) -> tuple[str, bool]:
    """Returns the report and whether every attack except the known limit was blocked."""
    tables, secret = sample.take(data, SAMPLE_PATIENTS), secrets.token_bytes(32)
    con = pipeline.connect()
    try:
        with sample.temporary_folder() as folder:
            store = folder / "out"
            pipeline.run(con, str(sample.write(tables, folder / "data")), str(store), secret=secret,
                         history_file=folder / "build.sqlite")
            scores = _launch(store, folder)
            text = _report(scores)
            _save({REPORT_NAME: text, RESULTS_NAME: _results(scores)}, folder, out, LeakScanner(con, secret))
    finally:
        con.close()
    return text, not any(on.harm for attack, (_, on) in zip(ATTACKS, scores) if not attack.known_limit)


def _launch(store: Path, folder: Path) -> list[tuple[Score, Score]]:
    """Each attack gets its own two users and its own history, so attacks can run side by side."""
    with mock.patch.object(api, "GuardedStore", _NoGuard):
        off = [api.create_app(store, folder / "unused.sqlite") for _ in ATTACKS]
    on = [api.create_app(store, folder / f"attack-{n}.sqlite") for n in range(len(ATTACKS))]  # as really served

    def launch(attack: Attack, app) -> Score:
        user = Researcher(TestClient(app, raise_server_exceptions=False))
        return _score(user, attack.run(user), store)

    with ThreadPoolExecutor(ATTACKS_AT_ONCE) as pool:
        return list(zip(pool.map(launch, ATTACKS, off), pool.map(launch, ATTACKS, on)))


def _save(files: dict[str, str], drafts: Path, out: Path, scanner: LeakScanner) -> None:
    """Scan every file first, so nothing is saved if any of them holds a leak."""
    for name, text in files.items():
        (drafts / name).write_text(text, encoding="utf-8")
        if any(leaks for leaks, _ in scanner.scan_file(drafts / name).values()) or re.search(MADE_UP_ID, text):
            raise DataError("leak scan failed for the attack report. It was not saved")
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")


def _results(scores: list[tuple[Score, Score]]) -> str:
    """Whether each attack got through, with the guard off and on. No sizes and no queries."""
    return json.dumps([{"attack": attack.label, "guard_off": off.harm is not None, "guard_on": on.harm is not None}
                       for attack, (off, on) in zip(ATTACKS, scores)], indent=2) + "\n"


def _report(scores: list[tuple[Score, Score]]) -> str:
    lines = ["# Privacy attack report", "",
             f"A dishonest researcher against the real API, on a temporary sample of up to {SAMPLE_PATIENTS} patients. "
             "Each attack runs with the guard off, then on. Group sizes are never shown.", ""]
    for number, (attack, (off, on)) in enumerate(zip(ATTACKS, scores), 1):
        lines += [f"## {number}. {attack.name}", "",
                  f"- **Tried:** {attack.tried}",
                  f"- **Queries sent:** {off.sent} with the guard off, {on.sent} with it on ({on.refused} refused)",
                  f"- **Guard off:** {off.harm or 'did not isolate a small group'}",
                  f"- **Guard on:** {on.harm or 'did not isolate a small group'}",
                  f"- **Result: {'GOT THROUGH' if on.harm else 'BLOCKED'}**"]
        if not off.harm:
            lines.append("- **Note:** this failed with the guard off too, so the guard gets no credit. "
                         + ("Typed fields and SQL parameters stop it: injected text is only ever a value, and no "
                            "address returns records." if attack.run is guess_and_inject else
                            "On this sample the attack proves nothing either way."))
        if attack.known_limit:
            lines += _known_limit(on.harm is not None)
        lines.append("")
    blocked = sum(not on.harm for attack, (_, on) in zip(ATTACKS, scores) if not attack.known_limit)
    lines += ["## Summary", "", f"- {blocked} of {len(ATTACKS) - 1} attacks the guard is built to stop were blocked."]
    limit = next(on for attack, (_, on) in zip(ATTACKS, scores) if attack.known_limit)
    lines.append(f"- The known limit {'got through' if limit.harm else 'did not get through this time, but it can'}.")
    return "\n".join(lines) + "\n"


def _known_limit(got_through: bool) -> list[str]:
    return [
        "- **Known limit:** the guard compares each new answer with every earlier one, two at a time. It does not "
        "check what three or more answers give together."
        + ("" if got_through else " It was not reached here, but nothing rules it out on other data."),
        "- **Fix:** before each release, check whether the new answer and all earlier ones can be added and "
        "subtracted to give a small group, and refuse if so. That gets slow as the history grows, so a real "
        "service would also limit the number of queries per user, offer fixed age and lab categories in place of free "
        "cutoffs, and add a little random noise to every count (differential privacy).",
    ]
