# ClinGuard

Turns four raw patient CSV files into one clean, private dataset, and lets researchers
count patients without seeing individuals.

**Status:** in progress. The pipeline, private store and leak scan work. The query API is not built yet.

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
| `private.duckdb` | The private dataset: made-up IDs, shifted dates, grouped ages |
| `run_report.md`, `run_report.json` | Checksums, rows per file and rule, the answer, the leak scan. Totals only |
| `reject_log.csv` | Every removed row: file, row number, rule, reason, action |
| `change_log.csv` | Every kept row that was flagged or had its unit fixed |

The output folder must be empty or hold only earlier results. Nothing is written to it unless the
leak scan finds no leak.

The first run creates a random secret key in `.clinguard/secret.key`, in the project folder and
ignored by git. Keep it private and keep it safe: a new key means new made-up IDs and dates.

Row number 1 is the first row under the header. The logs hold no patient values or original
IDs, but they are for the data operator only.

## Check the answer three ways

```
python -m clinguard verify --data PATH_TO_FOLDER --out out
```

This answers `questions/default.json` with SQL before date shifting, with SQL on the private store,
and with separate pandas code on the raw files. It then checks that all three found the same patients. It
prints counts only, and exits with an error code if they differ. Use `--file` for another
question file.

Data: Coherent Data Set, MITRE, CC BY 4.0. It is not included in this repository.
