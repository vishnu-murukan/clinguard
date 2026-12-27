"""The rules must be consistent, and private files must stay out of git."""
import shutil
import subprocess

import pytest

from clinguard import config


def test_every_rule_has_a_known_severity():
    assert set(config.RULE_SEVERITY.values()) <= set(config.SEVERITY_ACTION)


def test_unit_rules_lead_to_the_target_unit():
    for (code, _), new_unit in config.UNIT_RELABEL.items():
        assert config.LAB_UNITS[code]["unit"] == new_unit
    for code, written_unit in config.UNIT_CONVERT:
        assert config.LAB_UNITS[code]["unit"] != written_unit


def test_hba1c_conversion_does_not_push_5_7_over_the_cutoff():
    factor, offset = config.UNIT_CONVERT[(config.HBA1C, "mmol/mol")]
    mmol_mol = (5.7 - offset) / factor
    assert round(mmol_mol * factor + offset, config.CONVERTED_DECIMALS) == 5.7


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
