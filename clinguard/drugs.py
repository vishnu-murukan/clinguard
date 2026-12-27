"""Generic drug names: a reviewed lookup by RxNorm code, then a text rule for unseen codes.

A name is a sorted list of ingredients joined by " / ", so a metformin combination
still has "metformin" as one of its ingredients.
"""
import json
import re
from pathlib import Path

REVIEWED = json.loads(
    (Path(__file__).parent / "lookups" / "drug_names.json").read_text(encoding="utf-8")
)

SEPARATOR = " / "
UNKNOWN = "unknown drug"

_LEADING = re.compile(
    r"^(?:nda\d+\s+|abuse-deterrent\s+|\d[\d.]*\s*(?:ml|hr|actuat)\s+)+", re.I)
_BRAND = re.compile(r"\[[^\]]*\]")
_STRENGTH = re.compile(r"\s\d[\d.,/]*\s*(?:mg|mcg|ug|g|ml|unt|meq|mmol|hr|actuat|%|day)(?=\W|$).*", re.I)
_FORM = re.compile(
    r"\s(?:(?:extended|delayed) release|oral|chewable|transdermal|topical|injection|"
    r"injectable|inhalant|inhalation|prefilled|tablet|capsule|cream|drug implant)\b.*", re.I)
_SALT = re.compile(
    r"\s(?:hydrochloride|hydrobromide|bromide|bitartrate|sulfate|succinate|maleate|acetate|"
    r"tartrate|mesylate|propionate|monohydrate|sodium|potassium|calcium)$", re.I)
_KEEP_SALT = {"ferrous sulfate", "magnesium sulfate", "zinc sulfate", "potassium acetate"}


def name_from_text(description: str | None) -> str:
    """Strip strength, form, brand and salt from a drug description."""
    text = _LEADING.sub("", _BRAND.sub("", description or "").strip())
    ingredients = set()
    for part in re.split(r"\s/\s|/(?!actuat)(?=[a-z]{4})", text, flags=re.I):
        name = _FORM.sub("", _STRENGTH.sub("", _LEADING.sub("", part.strip())))
        name = " ".join(name.lower().split())
        while name not in _KEEP_SALT and _SALT.search(name):
            name = _SALT.sub("", name)
        if name:
            ingredients.add(name)
    return SEPARATOR.join(sorted(ingredients)) or UNKNOWN


def generic_name(code: str, description: str | None) -> tuple[str, bool]:
    """Return (generic name, whether it came from the reviewed lookup)."""
    if code in REVIEWED:
        return REVIEWED[code], True
    return name_from_text(description), False
