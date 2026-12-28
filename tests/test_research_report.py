"""The downloaded report: answered, refused and unchecked questions, and that it adds nothing new."""
import re
import shutil
from html import unescape

import pytest
from fastapi.testclient import TestClient

from clinguard import config, dashboard, guard, pipeline, query, question, research_report, store
from clinguard.api import create_app
from clinguard.leakscan import LeakScanner
from conftest import SECRET, TODAY, write_folder
from test_api import dataset, finished, start  # noqa: F401  (fixtures)

DEFAULT = question.load().model_dump(exclude={"question"})
SECTIONS = ["Question", "Rules and codes", "Result", "Cohort funnel", "Data quality totals", "Privacy checks",
            "Verification", "Reproduce this result"]
TENPILL = {"drug": "tenpill"}
HTML = "<img src=x onerror=alert(1)>"


def report_for(api, ask):
    assert api.post("/count", json=ask).status_code == 200
    reply = api.post("/report", json=ask)
    assert reply.status_code == 200
    return reply.text


def rows(page, title):
    """The table rows of one section, as text."""
    section = re.search(rf"<h2>{title}</h2>(.*?)</section>", page, re.S).group(1)
    return [[unescape(re.sub(r"<[^>]+>", "", cell)) for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row)]
            for row in re.findall(r"<tr>(.*?)</tr>", section)]


def test_an_answered_question_has_every_section_and_the_same_numbers(start):  # noqa: F811
    api = start()
    page, shown = report_for(api, DEFAULT), api.get("/research-question").json()
    assert re.findall(r"<h2>(.*?)</h2>", page) == SECTIONS
    assert f'<p class="result">{shown["count"]} <small>' in page and question.load().question in page
    assert [row[1] for row in rows(page, "Cohort funnel")[1:]] == [str(step.get("count", "Hidden")) for step in shown["funnel"]]
    quality = api.get("/quality").json()["files"]
    assert [row[1:3] for row in rows(page, "Data quality totals")[1:-1]] == [
        [str(file["rows_in"]), str(file["kept"])] for file in quality.values()]
    assert rows(page, "Verification") == [["Pandas check", "Match"]]
    assert "clinguard run --data PATH_TO_FOLDER" in page and len(re.findall(r"\b[0-9a-f]{64}\b", page)) == 4


def test_it_is_one_file_with_no_scripts_or_outside_files(start):  # noqa: F811
    api = start()
    page = report_for(api, DEFAULT)
    assert "attachment" in api.post("/report", json=DEFAULT).headers["content-disposition"]
    assert not re.search(r"<script|<link|<img|<iframe|https?:|url\(|@import|\bsrc=|\bhref=|\son\w+=", page)


def test_refused_and_unasked_questions_get_the_same_reply_and_run_nothing(start, finished, tmp_path):  # noqa: F811
    api, history = start(), guard.GuardedStore(finished.out, tmp_path / "history.sqlite")
    assert api.post("/count", json={"drug": "ninepill"}).status_code == 403
    before = history.history_size()
    replies = [api.post("/report", json=ask) for ask in ({"drug": "ninepill"}, {"drug": "nobody"}, TENPILL, DEFAULT)]
    assert {(reply.status_code, reply.text) for reply in replies} == {(403, '{"refused":"%s"}' % research_report.REFUSAL)}
    assert history.history_size() == before


def test_an_unchecked_question_says_so_and_never_says_match(start):  # noqa: F811
    page = report_for(start(), TENPILL)
    assert rows(page, "Verification") == [["Pandas check", "Not checked"]]
    assert "Match" not in page and "found the same" not in page
    assert "question --out out --file question.json" in page
    saved = unescape(re.search(r"Save this as question.json:</p>\s*<pre>(.*?)</pre>", page, re.S).group(1))
    ask = question.Question.model_validate_json(saved)
    assert question.Filters(**ask.model_dump(exclude={"question"})) == question.Filters(**TENPILL)


def test_a_failed_pandas_check_is_not_hidden():
    assert "Different" in research_report._verification(False)[0]


def test_steps_no_page_shows_are_left_out_and_nothing_new_is_released(start, finished, tmp_path):  # noqa: F811
    api, history = start(), guard.GuardedStore(finished.out, tmp_path / "history.sqlite")
    ask = {"diagnosis_code": "44054006", "drug": "fiftypill", "min_age": 18}
    assert api.post("/count", json=ask).status_code == 200
    before = history.history_size()
    page = api.post("/report", json=ask).text
    counts = [row[1] for row in rows(page, "Cohort funnel")[1:]]
    # All patients and the diagnosis are on the Overview page. The drug step is not.
    assert counts == ["60", "40", research_report.NOT_SHOWN, "40"]
    assert history.history_size() == before


def test_steps_follow_the_query(finished):  # noqa: F811
    con = store.open_store(finished.out)
    try:
        for ask in map(question.Filters.model_validate, ({}, TENPILL, DEFAULT, {"lab_code": "4548-4", "lab_unit": "%", "lab_above": 5.7})):
            steps = [patients for _, patients in query.steps(con, ask)]
            assert [query.cohort(con, step) for step in research_report.prefixes(ask)] == steps
            assert len(dashboard.funnel_labels(ask)) == len(steps)
    finally:
        con.close()


def test_new_data_must_be_asked_about_again(finished, tmp_path):  # noqa: F811
    out = shutil.copytree(finished.out, tmp_path / "out")
    api = TestClient(create_app(out, tmp_path / "history.sqlite"))
    report_for(api, TENPILL)
    data = write_folder(tmp_path / "data", **dataset() | {"observations": []})
    pipeline.run(pipeline.connect(), str(data), str(out), TODAY, SECRET, True, tmp_path / "history.sqlite")
    assert api.post("/report", json=TENPILL).status_code == 403


def test_html_in_a_field_is_only_text(start, finished):  # noqa: F811
    api = start()
    for ask in ({"drug": HTML}, {"diagnosis_code": HTML}, {"lab_code": HTML, "lab_unit": "%", "lab_above": 1}):
        reply = api.post("/report", json=ask)
        assert reply.status_code == 422 and HTML not in reply.text
    # A unit is free text for a lab outside the lookup, so build that page directly.
    ask = question.Filters(lab_code="made-up", lab_unit=HTML[:30], lab_above=1)
    guarded = guard.GuardedStore(finished.out, finished.history)
    page = research_report.build(guarded, finished.out, ask, 20, api.get("/quality").json())
    assert "<img" not in page and "&lt;img" in page


def test_html_in_a_question_file_is_only_text(finished, tmp_path):  # noqa: F811
    asked = tmp_path / "question.json"
    asked.write_text(question.Question(question=HTML, **TENPILL).model_dump_json(), encoding="utf-8")
    data = write_folder(tmp_path / "data", **dataset())
    pipeline.run(pipeline.connect(), str(data), str(tmp_path / "out"), TODAY, SECRET, True,
                 tmp_path / "history.sqlite", asked, demo=True)
    page = report_for(TestClient(create_app(tmp_path / "out", tmp_path / "history.sqlite")), TENPILL)
    assert "<img" not in page and '<p class="question">&lt;img' in page
    assert "clinguard demo --data" in page and "--out out-demo" in page


@pytest.mark.parametrize("ask", [DEFAULT, TENPILL])
def test_a_finished_report_passes_the_leak_scan(start, finished, tmp_path, ask):  # noqa: F811
    page = report_for(start(), ask)
    path = tmp_path / "clinguard-report.html"
    path.write_text(page, encoding="utf-8")
    scanner = LeakScanner(finished.con, SECRET)
    assert scanner.scan_file(path)[path.name][0] == 0
    path.write_text(page + "test-patient-01", encoding="utf-8")
    assert scanner.scan_file(path)[path.name][0] == 1  # the scan can see a leak in this file
    assert not re.search(r"(PAT|ENC|PAY|STO|SSN)-[0-9a-f]{6}|row_number|reject_log", page)
    # The only dates are the run and the report itself, never a patient's.
    assert len(re.findall(r"\d{4}-\d{2}-\d{2}", page)) == 2


def test_small_removals_stay_hidden():
    rows_ = {"rows_in": 50, "kept": "hidden", "quarantined": f"fewer than {config.MIN_COUNT}", "duplicates_removed": 0, "rejected": 0}
    table = research_report._quality({"patients": rows_, "conditions": rows_ | {"kept": 50, "quarantined": 0}})
    assert table.count("Hidden") == 2 and "<td>100</td>" in table


def test_the_code_version_works_without_git(monkeypatch):
    def no_git(*_, **__):
        raise FileNotFoundError
    monkeypatch.setattr(research_report.subprocess, "run", no_git)
    assert re.fullmatch(r"not a git copy, code SHA-256 [0-9a-f]{16}", research_report.code_version.__wrapped__())


def test_the_button_is_there_only_with_an_answer(start):  # noqa: F811
    assert 'id="download" hidden' in start().get("/").text
    script = (dashboard.STATIC / "query.js").read_text(encoding="utf-8")
    assert "if (count !== undefined) offerReport(ask);" in script and script.count("offerReport(null)") == 2
