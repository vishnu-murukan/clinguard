# ClinGuard

ClinGuard turns four raw patient CSV files into one clean, private dataset. Researchers can count patients, but
never see a record.

- It cleans dates, units, drug names and repeated rows, and logs every row it removes.
- It protects patients with made-up IDs, shifted dates and grouped ages.
- It refuses any count that could describe fewer than 10 patients.
- It checks its own work with separate pandas code, a leak scan, bad inputs and privacy attacks.

Built for the Dumroo Hackathon 2026, Problem 3. All patients in the data are synthetic.

| Read this | For |
|---|---|
| [ONE_PAGER.md](ONE_PAGER.md) ([PDF](ONE_PAGER.pdf)) | The design, answer and limits on one page |
| [DEMO.md](DEMO.md) | A 3-minute demo |
| [DESIGN.md](DESIGN.md) | The reasons behind each decision |
| [AI_LOG.md](AI_LOG.md) | How AI was used, and what it got wrong |

## 1. Setup

You need Git and Python 3.11 to 3.14.

**Windows (PowerShell)**

```
git clone https://github.com/vishnu-murukan/clinguard.git
cd clinguard
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

If PowerShell says that running scripts is disabled, run `Set-ExecutionPolicy -Scope Process Bypass`, then activate
again. It lasts until you close the window.

**macOS and Linux**

```
git clone https://github.com/vishnu-murukan/clinguard.git
cd clinguard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

In every new terminal, go to the project folder and activate the environment again.

## 2. Get the data

The data is not in this repository. Download the zip from the link in the hackathon brief and unzip it. You get a
folder with these four files:

`patients.csv`, `conditions.csv`, `medications.csv`, `observations.csv`

Any other folder with the same files and columns works too. Columns can be in any order, and extra ones are ignored.

## 3. Run it

```
python -m clinguard run --data PATH_TO_FOLDER --out out
```

This one command cleans the data, builds the private dataset, answers the research question, checks
the answer with pandas and scans for leaks. On the supplied data it takes about 10 to 20 seconds on a laptop and uses
1.6 GB of memory. Put quotes around a path that has spaces.

| File in `out` | What it holds |
|---|---|
| `private.duckdb` | The private dataset |
| `run_report.md`, `run_report.json` | Rows per file and rule, the answer and the leak scan, as totals only |
| `reject_log.csv` | Every removed row: file, row number, rule, reason, action |
| `change_log.csv` | Every kept row that was flagged or had its unit fixed |
| `attack_report.md`, `attack_report.json` | Written by the `attack` command |

- The output folder must be empty or hold only earlier results. Nothing is written if the leak scan finds a leak.
- Row number 1 is the first row under the header.
- The first run makes a random secret key in `.clinguard/secret.key`, which git ignores. Keep it private. A new key means
  new made-up IDs and dates.
- The files in `out` are for the person running the pipeline. Researchers should only get counts.

## 4. Open the dashboard

```
python -m clinguard serve
```

Run the pipeline first, then open `http://127.0.0.1:8000`. The dashboard works on this computer only and needs no
internet. Run `attack` too, or the Privacy page says "Not run".

| Page | Shows |
|---|---|
| Overview | The patient field: one dot per patient. Click Run to play the steps to the answer. Also row totals and the checks |
| Query | A form that counts patients through the guard, and a report to download |
| Data Quality | Where the rows of each file went, and rows by rule |
| Privacy | Leaks found, the minimum count and every attack result |

Run and Play attacks start the animations, as often as you like. If your system is set to reduce motion, the pages show the
final state instead.

The guard remembers every new query, as it does in the API.

A Download report button appears on the Query page after an answer. It saves one HTML page that prints on 1 to 2 A4 pages: the
question, rules and codes, count, steps, data quality, privacy checks, and how to get the same result again.

- A refused question has no report.
- A step the dashboard does not show says "Not shown", because counting it would release something new.
- The pipeline checks only the default question with pandas. Any other question says "Not checked".
- The server remembers answered questions until it stops. After a restart, count again before downloading.

## 5. Other commands

Each one starts with `python -m clinguard`.

| Command | What it does |
|---|---|
| `verify --data PATH_TO_FOLDER` | Finds the patients three ways: SQL before date shifting, SQL after it, and pandas on the raw files |
| `question --file questions/hypertension_lisinopril.json` | Answers a question file, with its rules and steps |
| `serve` | Starts the dashboard and the query API. API page: `http://127.0.0.1:8000/docs` (this page needs internet) |
| `badinputs --data PATH_TO_FOLDER` | Tries six bad rows and two bad queries |
| `metamorphic --data PATH_TO_FOLDER` | Changes the input in five ways that should not change the answer |
| `attack --data PATH_TO_FOLDER` | Attacks the API with the guard off, then on. One attack is a known limit and gets through |
| `history` | Shows how many answers the guard remembers. Add `--clear` to forget them |
| `demo --data PATH_TO_FOLDER --file QUESTION.json` | Builds a separate store in `out-demo` that releases another question first |

`badinputs`, `metamorphic` and `attack` use a small temporary sample with its own key and history, deleted at the end.
Checks that fail exit with an error code.

## 6. Ask your own question

Copy `questions/default.json` and edit it. No code changes are needed. Every filter is optional:

| Field | Meaning |
|---|---|
| `question` | The question in words (required) |
| `diagnosis_code` | SNOMED code, diagnosed on any date |
| `drug` | Generic name. Combinations count too |
| `min_age` | Completed years on the first date of that drug, 0 to 90 |
| `lab_code`, `lab_unit`, `lab_above` | LOINC code, its unit, and a value the result must be strictly above |
| `lab_timing` | `after_first_drug_date` (a later day) or `any_time` (the default) |

The guard also refuses a count that is within 1 to 9 patients of an earlier answer, so the order of questions matters.
To show such a question, use `demo`, then add `--out out-demo` to `question`, `verify` or `serve`. Never give the same
person answers from both stores, because the two histories do not know about each other.

**API**

| Endpoint | Returns |
|---|---|
| `POST /count` | One count. The body uses the same filters, without `question` |
| `GET /research-question` | The default question, its rules and its steps |
| `GET /quality` | Rows in, kept and removed, per file and rule |

## 7. Run the tests

```
python -m pytest
```

This takes a few minutes and uses only made-up data. GitHub Actions runs the same tests on Windows, macOS and Linux.

## 8. Project layout

```
clinguard/
  __main__.py                 command line
  config.py                   codes, units, limits and rules, in one place
  pipeline.py                 runs the steps in order
  ingest.py                   reads the CSV files
  normalize.py, drugs.py      cleaning rules and generic drug names
  privacy.py, store.py        made-up IDs, date shifting, private database
  leakscan.py                 searches every output for original values
  question.py, query.py       question files, and finding the patients
  guard.py, api.py            small-count guard and query API
  dashboard.py, static/       dashboard page, with one script for each page
  research_report.py          the report to download
  report.py, verify.py        run report, and the separate pandas check
  sample.py, badinputs.py, metamorphic.py, attack.py    self-checks on a sample
  lookups/                    lab units, drug names and dropdown names
questions/                    research questions as JSON
tests/
```

## Limits

ClinGuard lowers the risk of identifying a patient but does not remove it. The guard compares answers two at a time, so
several counts combined can still reveal a small group. See [DESIGN.md](DESIGN.md).

## Credit

Data: [Coherent Data Set](https://registry.opendata.aws/synthea-coherent-data/), MITRE,
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
