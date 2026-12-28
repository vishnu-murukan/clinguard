"""The dashboard: what it serves, what it never shows, and that it goes through the guard."""
import json
import re
import shutil

import pytest
from fastapi.testclient import TestClient

from clinguard import attack, config, dashboard, guard, question
from clinguard.api import create_app
from test_api import finished, start  # noqa: F401  (fixtures)

PRIVATE = re.compile(r"(PAT|ENC|PAY|STO|SSN)-[0-9a-f]{6}|test-patient|\d{4}-\d{2}-\d{2}|row_number")
PAGE_FILES = {"/": "text/html", "/dashboard/style.css": "text/css", **{f"/dashboard/{name}": "text/javascript" for name in dashboard.SCRIPTS}}
ATTACKS = [{"attack": "Narrow filter", "guard_off": True, "guard_on": False},
           {"attack": "Combined counts", "guard_off": True, "guard_on": True}]


@pytest.fixture
def with_attacks(finished, tmp_path):  # noqa: F811
    """A copy of the finished output that also holds an attack report."""
    def _start(text):
        out = shutil.copytree(finished.out, tmp_path / "out")
        (out / attack.RESULTS_NAME).write_text(text, encoding="utf-8")
        return TestClient(create_app(out, tmp_path / "history.sqlite"))
    return _start


def test_all_pages_load(start):  # noqa: F811
    api = start()
    for path, kind in PAGE_FILES.items():
        reply = api.get(path)
        assert reply.status_code == 200 and reply.headers["content-type"].startswith(kind)
        assert "script-src 'self'" in reply.headers["content-security-policy"]
    page = api.get("/").text
    for name in ("overview", "query", "quality", "privacy"):
        assert f'<section id="{name}"' in page and f'href="#{name}"' in page
    for field in re.findall(r'<(?:select|input) id="(\w+)"', page):
        assert f'<label for="{field}">' in page


def test_nothing_comes_from_the_internet_and_values_are_only_text():
    text = "".join(path.read_text(encoding="utf-8") for path in dashboard.STATIC.iterdir())
    assert set(re.findall(r"https?://[^\s\"')]+", text)) == {"http://www.w3.org/2000/svg"}  # a name, never loaded
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b|new Function|@import", text)
    assert not re.search(r'\son\w+="|style="', (dashboard.STATIC / "index.html").read_text(encoding="utf-8"))


def test_no_text_is_smaller_than_14px():
    css = (dashboard.STATIC / "style.css").read_text(encoding="utf-8")
    sizes = [int(n) for n in re.findall(r"font(?:-size)?:[^;]*?(\d+)px", css)]
    assert sizes and min(sizes) >= 14
    assert not re.search(r"font-size:\s*[\d.]+(?:em|rem|%)", css)


def test_names_cover_every_rule_and_are_accepted_by_the_api(start):  # noqa: F811
    found = start().get("/dashboard/options").json()
    assert set(found["rules"]) == set(config.RULES)
    assert all(len(name.split()) <= 4 for name in found["rules"].values())
    for item in found["diagnoses"]:
        question.Filters(diagnosis_code=item["value"])
    for item in found["drugs"]:
        question.Filters(drug=item["value"])
    for item in found["labs"]:
        question.Filters(lab_code=item["value"], lab_unit=item["unit"], lab_above=1.0)


def test_the_form_starts_with_the_default_question_and_it_works(start):  # noqa: F811
    api = start()
    found, answer = api.get("/dashboard/options").json(), api.get("/research-question").json()
    assert found["default"] == question.load().model_dump(exclude={"question"})
    assert len(found["funnel"]) == len(answer["funnel"])
    reply = api.post("/count", json=found["default"])
    assert reply.status_code == 200 and reply.json() == {"count": answer["count"]}


def test_funnel_names_follow_the_filters():
    assert dashboard.funnel_labels(question.Filters()) == ["All patients"]
    ask = question.Filters(diagnosis_code="made-up", drug="newdrug", lab_code="4548-4", lab_unit="%", lab_above=5.7)
    assert dashboard.funnel_labels(ask) == ["All patients", "Diagnosis made-up", "On newdrug", "HbA1c above 5.7%"]


def test_a_refused_query_gives_no_hints(start):  # noqa: F811
    replies = [start().post("/count", json={"drug": drug}) for drug in ("ninepill", "nobody-takes-this")]
    assert {(reply.status_code, reply.text) for reply in replies} == {(403, json.dumps({"refused": guard.REFUSAL},
                                                                                     separators=(",", ":")))}
    script = "".join((dashboard.STATIC / name).read_text(encoding="utf-8") for name in dashboard.SCRIPTS)
    assert "refused" not in script.replace("countOrRefused", "").replace('"Refused"', "")  # the reason is never read


def test_the_patient_field_gets_only_names_and_released_counts():
    script = (dashboard.STATIC / "field.js").read_text(encoding="utf-8")
    assert "fetch" not in script and "/" + "count" not in script  # it cannot ask for anything itself
    assert "if (count === null) return;" in script  # a hidden step moves no dots
    page = (dashboard.STATIC / "overview.js").read_text(encoding="utf-8")
    assert "count: step.hidden ? null : step.count" in page


def test_overview_plays_only_after_run_is_clicked():
    script = (dashboard.STATIC / "overview.js").read_text(encoding="utf-8")
    assert 'run.addEventListener("click", start);' in script and "\n  wait();" in script and "\n  start();" not in script


def test_motion_can_be_turned_off():
    assert "prefers-reduced-motion: reduce" in (dashboard.STATIC / "style.css").read_text(encoding="utf-8")
    assert "if (lessMotion.matches) field.finish();" in (dashboard.STATIC / "overview.js").read_text(encoding="utf-8")


def test_html_and_sql_in_the_fields_are_only_values(start):  # noqa: F811
    api = start()
    for text in ("<img src=x onerror=alert(1)>", "' OR '1'='1", "x'; DROP TABLE patients; --"):
        for ask in ({"drug": text}, {"diagnosis_code": text}, {"drug": "metformin", "min_age": text},
                    {"lab_code": "4548-4", "lab_unit": "%", "lab_above": text}):
            reply = api.post("/count", json=ask)
            assert reply.status_code == 422 and text not in reply.json()["rejected"][0]["problem"]
        assert api.post("/count", json={"lab_code": "x", "lab_unit": text[:30], "lab_above": 0}).status_code == 403
    assert api.get("/research-question").json()["count"] == 20  # nothing was dropped


def test_no_ids_dates_or_logs_are_served(with_attacks):
    api = with_attacks(json.dumps(ATTACKS))
    for path in (*PAGE_FILES, "/dashboard/options", "/dashboard/status"):
        assert not PRIVATE.search(api.get(path).text), path
    for path in ("/reject_log.csv", "/dashboard/reject_log.csv", "/dashboard/../out/reject_log.csv",
                 "/dashboard/private.duckdb", "/dashboard/run_report.json"):
        assert api.get(path).status_code == 404


def test_status_passes_on_only_the_named_fields(with_attacks):
    api = with_attacks(json.dumps([row | {"size": 3} for row in ATTACKS]))
    assert api.get("/dashboard/status").json() == {
        "pandas_match": True, "leaks": 0, "dates_shifted": True, "minimum_count": config.MIN_COUNT, "attacks": ATTACKS}


def test_attacks_not_run_and_a_damaged_report(start, with_attacks):  # noqa: F811
    assert start().get("/dashboard/status").json()["attacks"] is None
    assert with_attacks("{broken").get("/dashboard/status").status_code == 503


def test_opening_the_dashboard_releases_nothing_new(finished, tmp_path):  # noqa: F811
    history = tmp_path / "history.sqlite"
    api = TestClient(create_app(finished.out, history))
    api.get("/research-question")
    before = guard.GuardedStore(finished.out, history).history_size()
    for path in (*PAGE_FILES, "/dashboard/options", "/dashboard/status", "/quality", "/research-question"):
        assert api.get(path).status_code == 200
    assert guard.GuardedStore(finished.out, history).history_size() == before


def test_without_a_store_the_page_opens_and_the_data_is_a_clear_error(tmp_path):
    api = TestClient(create_app(tmp_path, tmp_path / "h.sqlite"))
    assert api.get("/").status_code == 200
    assert api.get("/dashboard/options").status_code == api.get("/dashboard/status").status_code == 503


def test_units_and_drugs_are_readable():
    assert [dashboard.unit_label(u) for u in ("mm[Hg]", "mL/min/{1.73_m2}", "Cel", "{nominal}")] == [
        "mmHg", "mL/min/1.73 m2", "°C", ""]
    assert [dashboard.drug_label(d) for d in ("metformin", "vitamin b12")] == ["Metformin", "Vitamin B12"]
