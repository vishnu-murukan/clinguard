"""The query API. It returns counts and rules only: no records, IDs or dates."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse

from . import config, dashboard, question, research_report
from .guard import REFUSAL, GuardedStore
from .ingest import DataError


def create_app(out: str | Path, history_file: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="ClinGuard", description="Count patients without seeing individuals.")
    out, guarded = Path(out), GuardedStore(out, history_file)
    research_report.code_version()  # the version that is running, not one checked out later
    _add_counts(app, guarded, out)
    _add_information(app, guarded, out)
    dashboard.add_pages(app, guarded, out)
    _add_error_replies(app)
    return app


def _add_counts(app: FastAPI, guarded: GuardedStore, out: Path) -> None:
    """Counting patients, and a report on a count already given."""
    answered = research_report.Answered(out)

    @app.post("/count")
    def count(filters: question.Filters):
        """Count the patients who match every filter given."""
        n = guarded.count(filters)
        if n is None:
            return JSONResponse({"refused": REFUSAL}, status_code=403)
        answered.add(filters)
        return {"count": n}

    @app.post("/report", include_in_schema=False)
    def report(filters: question.Filters):
        """A printable page about a question already answered by /count."""
        # A question not answered before stops here, so this is no second way to try one.
        n = guarded.count(filters) if filters in answered else None
        if n is None:
            return JSONResponse({"refused": research_report.REFUSAL}, status_code=403)
        page = research_report.build(guarded, out, filters, n, _read_quality(out))
        return HTMLResponse(page, headers={
            "Content-Disposition": 'attachment; filename="clinguard-report.html"', "Cache-Control": "no-store"})


def _add_information(app: FastAPI, guarded: GuardedStore, out: Path) -> None:
    """The default question and the row totals."""
    @app.get("/research-question")
    def research_question():
        """The default question, its rules and its step-by-step funnel."""
        ask = guarded.default_question()
        funnel = guarded.funnel(ask)
        answer = funnel[-1]["count"]
        return {"question": ask.question,
                **({"refused": REFUSAL} if answer is None else {"count": answer}),
                "how_it_was_counted": question.explain(ask),
                "funnel": [step if step["count"] is not None else {"step": step["step"], "hidden": True}
                           for step in funnel]}

    @app.get("/quality")
    def quality():
        """Rows in, kept and removed, and rows per rule."""
        return _read_quality(out)


def _add_error_replies(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    def bad_request(_: Request, error: RequestValidationError):
        return JSONResponse({"rejected": question.describe_errors(error.errors())}, status_code=422)

    @app.exception_handler(DataError)
    def not_ready(_: Request, error: DataError):
        return JSONResponse({"error": str(error)}, status_code=503)


def _read_quality(out: Path) -> dict:
    return hide_small_rows(dashboard.read_run_report(out))


def hide_small_rows(report: dict) -> dict:
    """Row totals, with 1 to 9 hidden. If a removal is hidden, so is `kept`, or subtracting shows it."""
    hidden = f"fewer than {config.MIN_COUNT}"

    def small(n: int) -> bool:
        return 0 < n < config.MIN_COUNT

    files = {}
    for name, rows in report["files"].items():
        removed = [n for key, n in rows.items() if key not in ("rows_in", "kept")]
        files[name] = {key: hidden if small(n) else n for key, n in rows.items()}
        if any(map(small, removed)):
            files[name]["kept"] = "hidden"
    rules = [{"rule": r["rule"], "severity": r["severity"], "action": r["action"],
              "rows": {name: hidden if small(n) else n for name, n in r["rows"].items()}}
             for r in report["rules"]]
    return {"files": files, "rules": rules}
