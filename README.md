# ClinGuard

Turns four raw patient CSV files into one clean, private dataset, and lets researchers
count patients without seeing individuals.

**Status:** in progress. `run` cleans the data and writes the run report, and
`verify` answers the research question two ways. The private store and query API are not built yet.

## Setup (Python 3.11+)

```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS and Linux
python -m pip install -r requirements.txt
python -m pytest
```

## Run

```
python -m clinguard run --data PATH_TO_FOLDER --out out
```

`PATH_TO_FOLDER` must hold `patients.csv`, `conditions.csv`, `medications.csv` and
`observations.csv`. The supplied data takes a few seconds and about 1.6 GB of memory.

| Output | What it holds |
|---|---|
| `run_report.md`, `run_report.json` | Checksums, rows per file, rows per rule. Totals only |
| `reject_log.csv` | Every removed row: file, row number, rule, reason, action |
| `change_log.csv` | Every kept row that was flagged or had its unit fixed |

Row number 1 is the first row under the header. The logs hold no patient values or original
IDs, but they are for the data operator only.

## Check the answer two ways

```
python -m clinguard verify --data PATH_TO_FOLDER
```

This answers `questions/default.json` with SQL on the cleaned data and with separate pandas code on
the raw files, then checks that both found the same patients. It prints counts only, and exits
with an error code if the two differ. Use `--file` for another question file.

Data: Coherent Data Set, MITRE, CC BY 4.0. It is not included in this repository.
