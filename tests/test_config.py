"""The rules must be consistent, and private files must stay out of git."""
import shutil
import subprocess

import pytest

from clinguard import config


def test_every_rule_has_a_known_severity():
    assert {rule.severity for rule in config.RULES.values()} <= set(config.SEVERITY_ACTION)


def test_unit_rules_lead_to_the_target_unit():
    for rule in config.UNIT_RULES:
        assert rule.unit == config.LAB_UNITS[rule.code]["unit"]


def test_only_total_protein_has_a_rule_that_rescales_its_own_unit():
    same_label = {rule.code for rule in config.UNIT_RULES if rule.written == rule.unit}
    assert same_label == {"2885-2"}


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("path", [
    "data/patients.csv", "anywhere/observations.csv", "x.zip", "out/clean.duckdb",
    "out/run_report.json", config.SECRET_FILE.as_posix(),
])
def test_private_files_are_ignored_by_git(path):
    result = subprocess.run(["git", "check-ignore", "-q", path])
    if result.returncode == 128:
        pytest.skip("not a git checkout")
    assert result.returncode == 0
