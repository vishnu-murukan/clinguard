# ClinGuard

Turns four raw patient CSV files into one clean, private dataset, and lets researchers
count patients without seeing individuals.

## Setup

You need Git and Python 3.11 to 3.14. On macOS and Linux, type `python3` in place of `python` in the
first block.

```
git clone https://github.com/vishnu-murukan/clinguard.git
cd clinguard
python -m venv .venv
```

Turn the environment on, in every new terminal. On Windows:

```
.venv\Scripts\activate
```

If PowerShell says that running scripts is disabled, run `Set-ExecutionPolicy -Scope Process Bypass` first. It
lasts until you close the window. On macOS and Linux:

```
source .venv/bin/activate
```

Then install the pinned packages and run the tests. The tests take a few minutes and use only made-up data:

```
python -m pip install -r requirements.txt
python -m pytest
```

## Run

Run every command from the project folder. Put quotes around a path that has spaces.

```
python -m clinguard run --data PATH_TO_FOLDER --out out
```

`PATH_TO_FOLDER` must hold `patients.csv`, `conditions.csv`, `medications.csv` and
`observations.csv`. Columns can be in any order, and extra columns are ignored. The supplied data takes a few seconds and about 1.6 GB of memory.

| Output | What it holds |
|---|---|
| `private.duckdb` | The private dataset: made-up IDs, shifted dates, grouped ages |
| `run_report.md`, `run_report.json` | Checksums, rows per file and rule, the answer, the leak scan. Totals only |
| `reject_log.csv` | Every removed row: file, row number, rule, reason, action |
| `change_log.csv` | Every kept row that was flagged or had its unit fixed |
| `attack_report.md` | Written by the `attack` command, below |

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

## Ask a question

```
python -m clinguard question --file questions/hypertension_lisinopril.json
```

A question is a small JSON file. Every filter is optional:

| Field | Meaning |
|---|---|
| `question` | The question in words (required) |
| `diagnosis_code` | SNOMED code, diagnosed on any date |
| `drug` | Generic name. Combinations count too |
| `min_age` | Completed years on the first date of that drug, 0 to 90 |
| `lab_code`, `lab_unit`, `lab_above` | LOINC code, its unit, and a value the result must be strictly above |
| `lab_timing` | `after_first_drug_date` (a later day) or `any_time` (the default) |

## Query API

```
python -m clinguard serve
```

It runs at `http://127.0.0.1:8000`, on this computer only. Try it in the browser at `/docs`.

| Endpoint | Returns |
|---|---|
| `POST /count` | One count. The body is the same filters, without `question` |
| `GET /research-question` | The default question, its rules and its step-by-step funnel |
| `GET /quality` | Rows in, kept and removed, per file and rule |

A count that could describe fewer than 10 patients is refused. That includes counts that differ from
an earlier answer by 1 to 9 patients, so the order of your questions matters. To see how many
answers are remembered, or to forget them:

```
python -m clinguard history
python -m clinguard history --clear
```

## Test it with bad and changed input

```
python -m clinguard badinputs --data PATH_TO_FOLDER
python -m clinguard metamorphic --data PATH_TO_FOLDER
```

`badinputs` adds six bad rows to a small sample and asks two bad queries, then shows what was expected and
what happened. `metamorphic` changes a sample in five ways that should not matter, such as shuffling the
rows, and checks that the same patients are found.

Both use a temporary folder, key and history, which are deleted at the end. Your own store
and history are not touched. Both exit with an error code if anything fails.

## Attack it

```
python -m clinguard attack --data PATH_TO_FOLDER
```

This plays a dishonest researcher against the real API on a temporary sample, with the guard off and then on. It
prints the result of each attack and saves it as `attack_report.md` in the output folder. One attack is a
known limit of the guard and is expected to get through. The command exits with an error code if
any other attack does.

## Demo with another question

The guard may refuse a question that is too close to one already answered. To show such a question
in a demo, build a separate store that releases it first:

```
python -m clinguard demo --data PATH_TO_FOLDER --file QUESTION.json
python -m clinguard serve --out out-demo
```

The demo store has a new key and its own empty history, and the guard works as usual. Never give the same
person answers from both the demo and the main store: the two histories do not know about each other.

Data: Coherent Data Set, MITRE, CC BY 4.0. It is not included in this repository.
