"""A printable report of one answered question: a single HTML page with no outside files.

It adds nothing to what the pages already show. A question can be reported only after it was answered,
and a step's count appears only if it is the answer or is already on the Overview page.
"""
import hashlib
import json
import subprocess
from datetime import datetime
from functools import cache
from html import escape
from pathlib import Path

from . import dashboard, question, store
from .guard import GuardedStore

REFUSAL = "No report: this question has no answer yet."  # the same text whatever the reason
NOT_SHOWN = "Not shown"
PACKAGE = Path(__file__).parent
STYLE = """
@page { size: A4; margin: 13mm 15mm; }
* { box-sizing: border-box; }
body { max-width: 180mm; margin: 8mm auto; background: #fff; color: #000; font: 10.5pt/1.35 "Segoe UI", Arial, sans-serif; }
h1 { margin: 0; font-size: 19pt; }
h2 { margin: 13pt 0 4pt; padding-bottom: 2pt; border-bottom: 1pt solid #000; font-size: 12.5pt; break-after: avoid; }
p, ul { margin: 3pt 0; }
ul { padding-left: 14pt; }
section { break-inside: avoid; }
.question { font-size: 12pt; }
.result { margin: 0; font-size: 44pt; font-weight: 700; line-height: 1.1; }
.result small { font-size: 14pt; font-weight: 400; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 2.5pt 6pt 2.5pt 0; border-bottom: .5pt solid #999; text-align: left; vertical-align: top; }
.numbers th:not(:first-child), .numbers td:not(:first-child) { padding-right: 0; text-align: right; }
.facts th { width: 38mm; }
code, pre { font: 9.5pt/1.35 Consolas, Menlo, monospace; overflow-wrap: anywhere; white-space: pre-wrap; }
pre { margin: 4pt 0; padding: 5pt 7pt; border: .5pt solid #999; }
@media print { body { max-width: none; margin: 0; } }
"""


class Answered:
    """The questions this server has answered. Asking for any other report runs nothing."""

    def __init__(self, out: Path):
        self.out, self._seen = out, set()

    def _key(self, ask: question.Filters):
        con = store.open_store(self.out)
        try:
            return store.read_info(con).store_id, ask  # new data must be asked about again
        finally:
            con.close()

    def add(self, ask: question.Filters) -> None:
        self._seen.add(self._key(ask))

    def __contains__(self, ask: question.Filters) -> bool:
        return self._key(ask) in self._seen


def build(guarded: GuardedStore, out: Path, ask: question.Filters, count: int, quality: dict) -> str:
    """`count` has just come from the guard, and `quality` is what /quality returns."""
    default = guarded.default_question()
    run, checks = dashboard.read_run_report(out), dashboard.checks(out)
    is_default = _filters(default) == ask
    words = default.question if is_default else in_words(ask)
    return _page(
        _section("Question", _p(words, "question")),
        _section("Rules and codes", _codes(ask), _list(question.explain(ask))),
        _section("Result", f'<p class="result">{count:,} <small>patients</small></p>'),
        _section("Cohort funnel", *_funnel(ask, count, default, guarded.funnel(default))),
        _section("Data quality totals", _quality(quality["files"])),
        _section("Privacy checks", _privacy(checks)),
        _section("Verification", *_verification(checks["pandas_match"] if is_default else None)),
        _section("Reproduce this result", *_reproduce(out, ask, words, is_default, run)),
    )


# --- The question ----------------------------------------------------------

def _filters(ask: question.Question) -> question.Filters:
    return question.Filters(**ask.model_dump(exclude={"question"}))


def in_words(ask: question.Filters) -> str:
    wanted = dashboard.funnel_labels(ask)[1:]
    return f"How many patients match all of these: {'; '.join(wanted)}?" if wanted else "How many patients are there?"


def prefixes(ask: question.Filters) -> list[question.Filters]:
    """The filters behind each step, in the same order as query.steps."""
    so_far, found = {}, [question.Filters()]
    for name in ("diagnosis_code", "drug", "min_age", "lab_code"):
        if (value := getattr(ask, name)) is None:
            continue
        so_far[name] = value
        if name == "lab_code":
            so_far |= {key: getattr(ask, key) for key in ("lab_unit", "lab_above", "lab_timing")}
        found.append(question.Filters(**so_far))
    return found


def _codes(ask: question.Filters) -> str:
    names, rows = dashboard.NAMES, []
    if ask.diagnosis_code:
        rows.append(("Diagnosis", names["diagnoses"].get(ask.diagnosis_code, "Not in the name list"),
                     f"SNOMED CT {ask.diagnosis_code}"))
    if ask.drug:
        rows.append(("Drug", dashboard.drug_label(ask.drug), "Generic ingredient name"))
    if ask.lab_code:
        rows.append(("Lab", names["labs"].get(ask.lab_code, "Not in the name list"), f"LOINC {ask.lab_code}"))
    return _table(["Filter", "Name", "Code"], rows) if rows else ""


def _funnel(ask, count: int, default, default_funnel: list[dict]) -> list[str]:
    """Never asks the guard for a step of another question: that would release a new count."""
    on_overview = {step: found["count"] for step, found in zip(prefixes(_filters(default)), default_funnel)}
    steps = prefixes(ask)
    rows = []
    for label, step in zip(dashboard.funnel_labels(ask), steps):
        n = count if step == steps[-1] else on_overview.get(step, NOT_SHOWN)
        rows.append((label, "Hidden" if n is None else n))
    note = _p('"Not shown" means the dashboard does not show this step, so the report does not add it.')
    return [_table(["Step", "Patients"], rows, "numbers"), note if any(n == NOT_SHOWN for _, n in rows) else ""]


# --- The checks ------------------------------------------------------------

def _quality(files: dict) -> str:
    keys = ("rows_in", "kept", "quarantined", "duplicates_removed", "rejected")
    rows = [(name.capitalize(), *(row[key] for key in keys)) for name, row in files.items()]
    totals = [sum(column) if all(isinstance(n, int) for n in column) else "Hidden"
              for column in ([row[key] for row in files.values()] for key in keys)]
    return _table(["File", "Rows in", "Kept", "Quarantined", "Duplicates", "Rejected"],
                  [*rows, ("Total", *totals)], "numbers")


def _privacy(checks: dict) -> str:
    shifted = {True: "On", False: "Off"}.get(checks["dates_shifted"], "Unknown")
    attacks = checks["attacks"]
    if attacks:
        through = [row["attack"] for row in attacks if row["guard_on"]]
        result = f"{len(attacks) - len(through)} of {len(attacks)} blocked on a test sample"
        result += f". Got through: {', '.join(through)}" if through else ""
    else:
        result = "Not run"
    return _facts([("Minimum count", f"{checks['minimum_count']} patients"),
                   ("Leak scan", f"{checks['leaks']} leaks found in the pipeline's output files"),
                   ("Date shift", shifted), ("Attack simulator", result)])


def _verification(pandas_match: bool | None) -> list[str]:
    """None means pandas never looked at this question. It checks only the store's default one."""
    if pandas_match is None:
        return [_facts([("Pandas check", "Not checked")]),
                _p("Only SQL has answered this question.")]
    if pandas_match:
        return [_facts([("Pandas check", "Match")]),
                _p("Separate pandas code on the raw files found the same patients as SQL.")]
    return [_facts([("Pandas check", "Different")]),
            _p("Separate pandas code on the raw files found different patients. Do not rely on this result.")]


# --- Running it again ------------------------------------------------------

def _reproduce(out: Path, ask, words: str, is_default: bool, run: dict) -> list[str]:
    con = store.open_store(out)
    try:
        demo = store.read_info(con).demo
    finally:
        con.close()
    folder, needs_file = "out-demo" if demo else "out", True
    if demo and is_default:
        command = f"python -m clinguard demo --data PATH_TO_FOLDER --out {folder} --file question.json"
    elif not demo and ask == _filters(question.load()):
        command, needs_file = f"python -m clinguard run --data PATH_TO_FOLDER --out {folder}", False
    else:  # the store has to be there first; a demo store was built with another question
        first = "" if demo else f"python -m clinguard run --data PATH_TO_FOLDER --out {folder}\n"
        command = f"{first}python -m clinguard question --out {folder} --file question.json"
    parts = [f"<pre>{escape(command)}</pre>"]
    if needs_file:
        saved = json.dumps({"question": words} | ask.model_dump(exclude_none=True), indent=2, ensure_ascii=False)
        parts += [_p("Save this as question.json:"), f"<pre>{escape(saved)}</pre>"]
    parts.append(_facts([("Code version", code_version()), ("Pipeline run", run["run_date"]),
                         ("Report made", datetime.now().astimezone().strftime("%Y-%m-%d %H:%M (UTC%z)"))]))
    parts.append(_table(["Data file", "SHA-256 checksum"],
                        [(name, info["sha256"]) for name, info in run["inputs"].items()], code=True))
    return parts


@cache
def code_version() -> str:
    """The git commit, or a checksum of the code if this is not a git copy. Worked out once, at the start."""
    def git(*words: str) -> str:
        return subprocess.run(["git", "-C", str(PACKAGE), *words], capture_output=True, text=True,
                              check=True, timeout=10).stdout.strip()
    try:
        git("ls-files", "--error-unmatch", "guard.py")  # not some other project's git folder
        commit = git("rev-parse", "--short=12", "HEAD")
        return f"git {commit}" + (", with local changes" if git("status", "--porcelain", "--", ".") else "")
    except (OSError, subprocess.SubprocessError):
        code = hashlib.sha256()
        for path in sorted(PACKAGE.rglob("*.py")):
            code.update(path.read_bytes())
        return f"not a git copy, code SHA-256 {code.hexdigest()[:16]}"


# --- HTML: every value is escaped here -------------------------------------

def _page(*sections: str) -> str:
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            # Even if a value got past the escaping, the browser would run and load nothing.
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">\n"
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>ClinGuard report</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<h1>ClinGuard report</h1>\n"
            + "\n".join(sections) + "\n</body>\n</html>\n")


def _section(title: str, *parts: str) -> str:
    return f"<section>\n<h2>{escape(title)}</h2>\n" + "\n".join(filter(None, parts)) + "\n</section>"


def _p(text: str, kind: str = "") -> str:
    return f'<p class="{kind}">{escape(text)}</p>' if kind else f"<p>{escape(text)}</p>"


def _list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"


def _table(headings: list[str], rows: list[tuple], kind: str = "", code: bool = False) -> str:
    def cell(value) -> str:
        text = escape(f"{value:,}" if isinstance(value, int) else str(value))
        return f"<td><code>{text}</code></td>" if code else f"<td>{text}</td>"
    head = "".join(f'<th scope="col">{escape(name)}</th>' for name in headings)
    body = "".join("<tr>" + "".join(map(cell, row)) + "</tr>" for row in rows)
    return f'<table class="{kind}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _facts(rows: list[tuple[str, str]]) -> str:
    return '<table class="facts"><tbody>' + "".join(
        f'<tr><th scope="row">{escape(name)}</th><td>{escape(value)}</td></tr>' for name, value in rows) + "</tbody></table>"
