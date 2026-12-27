"""A demo store: new key, own history, another default question, same guard."""
import json

import pytest
from fastapi.testclient import TestClient

from clinguard import config, guard, ingest, pipeline, question
from clinguard.api import create_app
from conftest import write_folder
from test_api import LAB, METFORMIN, dataset

ANY_DATE = METFORMIN | LAB | {"lab_timing": "any_time"}
AFTER = METFORMIN | LAB | {"lab_timing": "after_first_drug_date"}


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    for name in ("SECRET_FILE", "HISTORY_FILE", "DEMO_SECRET_FILE", "DEMO_HISTORY_FILE"):
        monkeypatch.setattr(config, name, tmp_path / "state" / name)


@pytest.fixture
def data(tmp_path):
    return str(write_folder(tmp_path / "data", **dataset()))


@pytest.fixture
def file(tmp_path):
    path = tmp_path / "demo.json"
    path.write_text(json.dumps({"question": "Any date?"} | ANY_DATE), encoding="utf-8")
    return path


def build(data, out, file=None):
    con = pipeline.connect()
    result = pipeline.run_demo(con, data, str(out), file) if file else pipeline.run(con, data, str(out))
    con.close()
    return result


def test_demo_releases_its_own_question_first_and_is_still_guarded(tmp_path, data, file):
    report = build(data, tmp_path / "demo", file)
    assert report["research_question"]["answer"] == "23"
    api = TestClient(create_app(tmp_path / "demo"))
    assert api.get("/research-question").json()["question"] == "Any date?"
    # The usual default question is now the one that is too close.
    assert api.post("/count", json=AFTER).status_code == 403
    assert api.post("/count", json={"drug": "ninepill"}).status_code == 403


def test_demo_leaves_the_main_store_key_and_history_alone(tmp_path, data, file):
    build(data, tmp_path / "main")
    before = config.SECRET_FILE.read_bytes(), config.HISTORY_FILE.read_bytes()
    build(data, tmp_path / "demo", file)
    guard.GuardedStore(tmp_path / "demo").count(question.Filters(drug="tenpill"))
    assert (config.SECRET_FILE.read_bytes(), config.HISTORY_FILE.read_bytes()) == before
    assert guard.GuardedStore(tmp_path / "main").count(question.Filters(**ANY_DATE)) is None


def test_every_demo_gets_a_new_key_and_an_empty_history(tmp_path, data, file):
    build(data, tmp_path / "demo", file)
    key = config.DEMO_SECRET_FILE.read_bytes()
    fresh = guard.GuardedStore(tmp_path / "demo").history_size()
    guard.GuardedStore(tmp_path / "demo").count(question.Filters(drug="tenpill"))
    build(data, tmp_path / "demo", file)
    assert config.DEMO_SECRET_FILE.read_bytes() != key
    assert guard.GuardedStore(tmp_path / "demo").history_size() == fresh


def test_demo_will_not_replace_the_main_store(tmp_path, data, file):
    build(data, tmp_path / "main")
    with pytest.raises(ingest.DataError, match="main store"):
        build(data, tmp_path / "main", file)
    assert not config.DEMO_SECRET_FILE.exists()


def test_a_bad_question_file_stops_before_the_key_is_replaced(tmp_path, data, file):
    file.write_text("{}", encoding="utf-8")
    with pytest.raises(ingest.DataError):
        build(data, tmp_path / "demo", file)
    assert not config.DEMO_SECRET_FILE.exists()


def test_verify_uses_the_key_of_the_store_it_checks(tmp_path, data, file):
    build(data, tmp_path / "main")
    build(data, tmp_path / "demo", file)
    for out in ("main", "demo"):
        first, *others = pipeline.check(data, str(tmp_path / out), file).values()
        assert len(first) == 23 and all(patients == first for patients in others)
