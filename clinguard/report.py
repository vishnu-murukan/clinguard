"""Run report: lineage, rule counts and checks. Totals only, never patient values."""
import json
from datetime import date
from pathlib import Path

from . import config, guard, normalize
from .ingest import DataError

FILES = list(config.REQUIRED_COLUMNS)
REPORT_NAMES = ("run_report.json", "run_report.md")
FILE_NAMES = (*REPORT_NAMES, "reject_log.csv", "change_log.csv")
# These touch nearly every row and only change the format, so they are counted, not logged.
COUNTED_ONLY = ("drug_name_normalized", "timestamp_to_date")


def build(con, inputs: dict[str, dict], today: date) -> dict:
    counts = {(rule, file): n for rule, file, n in con.execute(
        "SELECT rule, file, count(*) FROM row_log GROUP BY rule, file").fetchall()}
    return {
        "run_date": today.isoformat(),
        "inputs": {f"{name}.csv": {"sha256": info["sha256"], "rows": info["rows"]}
                   for name, info in inputs.items()},
        "files": {name: _reconcile(con, name, inputs[name]["rows"], counts) for name in FILES},
        "rules": [_rule_entry(rule, counts) for rule in config.RULES],
        "blanks_kept": {name: _blanks(con, name) for name in FILES},
        "drug_codes_named_by_text_rule": _list(con, """
            SELECT DISTINCT code FROM drug_names WHERE NOT reviewed ORDER BY code"""),
        "lab_codes_not_in_lookup": _list(con, """
            SELECT DISTINCT code FROM observations WHERE value_number IS NOT NULL
            AND code NOT IN (SELECT code FROM lab_units) ORDER BY code"""),
    }


def _reconcile(con, name: str, rows_in: int, counts: dict) -> dict:
    """Kept comes from the clean table and removals from the log, so a lost row shows up."""
    def removed(action):
        return sum(counts.get((rule, name), 0) for rule in normalize.REMOVE[name]
                   if config.SEVERITY_ACTION[config.RULES[rule].severity] == action)

    result = {
        "rows_in": rows_in,
        "kept": con.execute(f"SELECT count(*) FROM {name}").fetchone()[0],
        "rejected": removed(config.REJECT),
        "quarantined": removed(config.QUARANTINE),
        "duplicates_removed": counts.get(("exact_duplicate", name), 0),
    }
    if rows_in != sum(result.values()) - rows_in:
        raise DataError(f"{name}.csv does not reconcile: {result}")
    return result


def _rule_entry(rule: str, counts: dict) -> dict:
    severity, why = config.RULES[rule]
    rows = {name: counts.get((rule, name), 0) for name in FILES
            if rule == "exact_duplicate" or rule in normalize.REMOVE[name] or rule in normalize.MARK[name]}
    return {"rule": rule, "severity": severity, "action": action(rule), "why": why,
            "rows": rows, "total": sum(rows.values())}


def action(rule: str) -> str:
    if rule == "exact_duplicate":
        return "remove extra copy"
    return config.SEVERITY_ACTION[config.RULES[rule].severity]


def _blanks(con, name: str) -> dict[str, str]:
    """Blank values left blank in kept rows, as they were in the source."""
    columns = [c for c in config.REQUIRED_COLUMNS[name]]
    tests = ", ".join(f'count(*) FILTER ("{column}" IS NULL)' for column in columns)
    values = con.execute(f"SELECT {tests} FROM judged_{name} WHERE removed_by IS NULL").fetchone()
    # In the patients file a row is a person, so exact counts of similar size could reveal a few people.
    return {column: about(n) if name == "patients" else f"{n:,}" for column, n in zip(columns, values) if n}


def about(n: int) -> str:
    """A count of people that has not been through the guard: rounded to the nearest 10."""
    if 0 < n < config.MIN_COUNT:
        return f"fewer than {config.MIN_COUNT}"
    return f"about {round(n, -1):,}" if n else "0"


def _list(con, sql: str) -> list[str]:
    return [row[0] for row in con.execute(sql).fetchall()]


def write(report: dict, folder: Path) -> None:
    (folder / "run_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (folder / "run_report.md").write_text(as_text(report), encoding="utf-8")


def write_logs(con, folder: Path) -> None:
    removing = {"exact_duplicate"}.union(*normalize.REMOVE.values())
    changing = set(config.RULES) - removing - set(COUNTED_ONLY)
    _write_log(con, folder / "reject_log.csv", removing)
    _write_log(con, folder / "change_log.csv", changing)


def _write_log(con, path: Path, rules: set[str]) -> None:
    """File, row number, rule, reason, action. No raw values and no original IDs."""
    con.execute("CREATE OR REPLACE TEMP TABLE log_rules (rule VARCHAR, reason VARCHAR, action VARCHAR)")
    con.executemany("INSERT INTO log_rules VALUES (?, ?, ?)",
                    [(rule, config.RULES[rule].why, action(rule)) for rule in sorted(rules)])
    target = str(path).replace("'", "''")
    con.execute(f"""COPY (SELECT file, row_number, rule, reason, action
                          FROM row_log JOIN log_rules USING (rule)
                          ORDER BY file, row_number, rule) TO '{target}' (HEADER, DELIMITER ',')""")


def as_text(report: dict) -> str:
    lines = [f"# Run report, {report['run_date']}", "", "## Rows per file", "",
             "| File | Rows in | Kept | Rejected | Quarantined | Duplicates removed |",
             "|---|---:|---:|---:|---:|---:|"]
    for name, row in report["files"].items():
        lines.append(f"| {name} | " + " | ".join(f"{n:,}" for n in row.values()) + " |")
    lines += ["", "Every file reconciles: rows in = kept + rejected + quarantined + duplicates removed.",
              "", "## Rows per rule", "",
              "| Rule | Severity | Action | " + " | ".join(FILES) + " | Total |",
              "|---|---|---|" + "---:|" * (len(FILES) + 1)]
    for rule in report["rules"]:
        cells = [f"{rule['rows'][f]:,}" if f in rule["rows"] else "n/a" for f in FILES]
        lines.append(f"| {rule['rule']} | {rule['severity']} | {rule['action']} | "
                     + " | ".join(cells) + f" | {rule['total']:,} |")
    lines += ["", "A removed row is counted once, under the first rule it breaks.",
              "", "## Blank values kept as blank", ""]
    for name, blanks in report["blanks_kept"].items():
        lines.append(f"- {name}: " + (", ".join(f"{c} {n}" for c, n in blanks.items()) or "none"))
    lines += ["", "## Codes to review", "",
              "- Drug codes named by the text rule: " + (", ".join(report["drug_codes_named_by_text_rule"]) or "none"),
              "- Numeric lab codes not in the lookup: " + (", ".join(report["lab_codes_not_in_lookup"]) or "none"),
              "", "## Input files", ""]
    for name, info in report["inputs"].items():
        lines.append(f"- {name}: {info['rows']:,} rows, SHA-256 `{info['sha256']}`")
    return "\n".join(lines + _privacy_text(report)) + "\n"


def _privacy_text(report: dict) -> list[str]:
    asked, kept = report["research_question"], report["private_store"]
    hidden = sum(kept["record_dates_left_out_at_90_plus"].values())
    lines = ["", "## Research question, from the private store", "", asked["question"], "",
             f"- Answer: {asked['answer']}",
             f"- pandas finds the same patients: {'yes' if asked['pandas_finds_the_same_patients'] else 'NO'}",
             "", "```", *guard.funnel_lines(asked["funnel"]), "```",
             "", "## Privacy", "",
             f"- Birth dates left out (90 or over in the records, or today, {report['run_date']}, if no "
             f"death is recorded): {kept['birth_dates_left_out']}",
             f"- Record dates replaced by day order (at age 90 or over): {hidden:,}"]
    if "leak_scan" in report:
        scan = report["leak_scan"]
        words = ", ".join(f"{place} {n}" for place, n in scan["possible_name_words"].items()) or "none"
        lines += [f"- Leak scan: {sum(scan['leaks'].values())} leaks. Searched {scan['places_scanned']} places "
                  f"for {scan['values_searched_for']:,} original values",
                  f"- Ordinary words that are also someone's name, for review: {words}"]
    return lines
