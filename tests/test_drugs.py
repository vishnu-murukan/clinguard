import pytest

from clinguard.drugs import REVIEWED, generic_name, name_from_text


@pytest.mark.parametrize("text, name", [
    ("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", "metformin"),
    ("Metformin hydrochloride 500 MG / sitagliptin 50 MG Oral Tablet [Janumet]", "metformin / sitagliptin"),
    ("amLODIPine 2.5 MG Oral Tablet", "amlodipine"),
    ("NDA020503 200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", "albuterol"),
    ("Acetaminophen/Hydrocodone", "acetaminophen / hydrocodone"),
    ("ferrous sulfate 325 MG Oral Tablet", "ferrous sulfate"),
    ("", "unknown drug"),
    (None, "unknown drug"),
])
def test_text_rule(text, name):
    assert name_from_text(text) == name


def test_reviewed_lookup_wins_and_unseen_codes_are_marked():
    code = next(iter(REVIEWED))
    assert generic_name(code, "anything") == (REVIEWED[code], True)
    assert generic_name("not-a-code", "Newdrug 5 MG Oral Tablet") == ("newdrug", False)


def test_lookup_names_are_lower_case_with_no_strengths():
    for name in REVIEWED.values():
        assert name == name.lower()
        assert " mg" not in name
