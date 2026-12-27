# ClinGuard: build plan

**Privacy-preserving clinical research platform.** From messy patient records to trustworthy research counts.

Dumroo Hackathon 2026, Problem 3. Starts 27 Dec 7:00 PM IST, ends 28 Dec 7:00 PM IST.

## Rules for the AI assistant

- Read this whole file first. Build one phase at a time, then stop and show the phase's check results.
- Commit and push after each phase that passes.
- Never hardcode a patient ID, an expected answer or a data path in code, tests or docs. The judges may run this on different patients.
- Never commit data, the database, the secret key or output folders. Set up `.gitignore` before the first commit.
- Never print or log raw patient values: names, addresses, SSNs, or original IDs of any kind.
- Keep modules small and simple. I must be able to explain and change every file live.
- Must work on Windows, macOS and Linux. No Bash-only scripts.
- After each phase, add to `AI_LOG.md`: what AI did, what it got wrong, what I changed or rejected. Record only things that really happened.

## 1. Goal

Turn four raw CSV files into one clean, private dataset, and let researchers count patients without seeing individuals. It must answer:

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?

Exact definitions:

| Term | Rule |
|---|---|
| Type 2 diabetes | SNOMED `44054006`, diagnosed on any date |
| First metformin date | Earliest START date of any metformin row |
| Age | Completed years on that date, 18 or over |
| HbA1c | LOINC `4548-4`, in %, strictly above 5.7 |
| After | A strictly later calendar day, not the same day |
| Dates | As written in the files, with no time zone conversion |

## 2. Stack

Python 3.11+, DuckDB, FastAPI, pytest, and pandas for the independent check only. No cloud services, no LLM calls and no API keys.

One command:

```
python -m clinguard run --data PATH_TO_FOLDER --out out
```

Others: `serve`, `question --file FILE`, `verify`, `badinputs`, `attack`. Streamlit is added only if the optional dashboard is built.

## 3. What the data really contains

Measured on the supplied files. Use these to design rules, and never as constants in code.

| Finding | Consequence |
|---|---|
| patients and conditions use `YYYY-MM-DD`; medications and observations use `YYYY-MM-DDTHH:MM:SSZ` | Take the first 10 characters as the date, after validating the full value. Casting to a time zone type on a laptop set to IST can move late-evening records to the next day |
| observations has 1,249 surplus exact-duplicate rows; the other files have none | Remove duplicates using the **full original row, before** cutting timestamps to dates |
| A few patient-days have more than one HbA1c row, some with different values, even after exact duplicates are removed | Do not deduplicate on patient + code + date |
| 70 medication rows have STOP before START | Keep the row, blank the STOP, count it |
| STOP is blank on 22,007 conditions and 11,819 medications | Means ongoing or unknown. Keep |
| ENCOUNTER is blank on 69,531 observations | Keep |
| UNITS is blank on 51,831 observations, all of type text | Normal. A numeric row without a unit is quarantined |
| 2,081 observations and 141 medications are dated after death | Mostly death certificates. Keep and flag |
| No unknown patients, and no records before birth | Still check, because another folder may have them |
| A few SSNs appear on more than one patient ID | Never use SSN to identify or merge patients |
| Drug names vary in case (`amLODIPine`, `Amlodipine`), and include brands, strengths and forms | Needs generic name rules |
| Observation 29303009 is an ECG trace of up to about 25,000 characters | Exclude from the private store as possibly identifying, and log the reason |
| Creatinine `38483-4` reaches 89.2 mg/dL, but the values run on from normal with no gap | Not a unit mix-up. Keep, and flag the extreme values |

Five lab tests have mixed units, and a sixth has one unit label but two scales:

| LOINC | Test | Units found | Rule |
|---|---|---|---|
| 6768-6, 1742-6, 1920-8 | ALP, ALT, AST | `U/L`, `[iU]/L` | Same unit under two names. Relabel as `U/L` |
| 33914-3 | eGFR | `mL/min`, `mL/min/{1.73_m2}` | Use the 1.73 label because this LOINC code is defined that way. Do not change values. State the assumption |
| 10834-0 | Globulin | `g/L` (12,773 rows, 2.0 to 3.5), `g/dL` (10 rows, 2.4 to 4.0) | **Trap.** The `g/L` values are already on the g/dL scale, so the label looks wrong. Dividing by 10 would corrupt them. Correct the label only when the value is plausible as g/dL; otherwise convert |
| 2885-2 only | Total protein | `g/dL` on every row, but 12,773 rows hold 60 to 80 and 1,811 hold 6.0 to 8.5, with nothing between | **Reverse trap.** The high values are really g/L. Albumin plus globulin from the same blood draws averages about 7.25, which fits 7.0 g/dL and not 70. Divide values of 20 or more by 10. Never apply this to another code |

## 4. Design

```
CSV folder -> ingest -> normalize -> privatize -> private store -> guarded query API
                 |          |                                         |
                 +----------+--> reject log + rule report             +--> audit log
```

```
clinguard/
  __main__.py     command line
  config.py       codes, units, thresholds: all rules in one place
  ingest.py       read CSVs as text, add row numbers, check columns
  normalize.py    dates, duplicates, blanks, units, patient checks
  drugs.py        generic drug names
  pipeline.py     runs the steps in order
  privacy.py      made-up IDs, date shifting, age grouping
  leakscan.py     searches every output for original values
  store.py        writes the private DuckDB file
  query.py        cohort logic
  guard.py        small-count guard and query history
  api.py          FastAPI endpoints
  question.py     loads a question file and explains the result
  report.py       run report: lineage, rule counts, checks
  verify.py       independent pandas check
  sample.py       small temporary sample for the tests below
  badinputs.py    makes bad test data and runs it
  metamorphic.py  changes the input and compares the answers
  attack.py       privacy attack simulator
questions/        research questions as small JSON files
tests/
README.md  DESIGN.md  AI_LOG.md
```

### Ingestion

- Read every column as text, so nothing is silently converted.
- Fail clearly if a file or a required column is missing.
- Tag every row with its source file and row number.
- Reject log fields: file, row number, rule, reason, action. **No raw values and no original IDs.**
- Reconcile each file: `rows in = rows kept + rejected + quarantined + duplicates removed`. Stop with an error if it doesn't balance.

### Normalization

- Report rows affected for every rule, including rules that affected 0 rows.
- Give every rule one severity:

| Severity | Response | Rules |
|---|---|---|
| Critical | Reject | Impossible or blank required date, date before birth, unknown patient, non-numeric value in a numeric row |
| High | Quarantine: kept aside, never queried | Unknown or missing unit on a numeric lab, ECG traces |
| Medium | Keep and flag | STOP before START, dated after death, dated after the run date, unusual but possible lab value |
| Low | Fix and log | Exact duplicate, unit label, drug name, date format |

- Never reject a lab value just for being unusual. Flag it.
- Future dates are flagged, not rejected, so results don't depend on the day the pipeline runs.
- HbA1c in mmol/mol: convert with `% = 0.09148 x value + 2.152`, then round to 2 decimals. Without rounding, a converted 5.7 can land a hair above 5.7 and wrongly count.
- Drug names: map the RxNorm code to a generic name in a reviewed lookup file (161 codes in this data). Unseen codes use a text rule that strips strength, form and brand, and are listed in the report. Combination drugs keep all ingredients, so a metformin combination still counts as metformin.
- Compute age in completed years at each record **before** date shifting.

### Run report and lineage

Each run writes one `run_report.json` and a readable summary:

- Input file names, SHA-256 checksums and row counts.
- Each step in order, with the rule, its severity and rows affected.
- Kept, rejected, quarantined and duplicate totals for each file.
- Leak scan result, and whether SQL and pandas agree.

It holds totals only. The reject log, which has row numbers, is for the data operator and is never served by the API or dashboard.

### Privacy

- Made-up IDs use HMAC-SHA256 with a random secret created on first run. The secret lives outside `out/` and is gitignored. A plain hash is not acceptable: SSNs are easy to guess and test.
- Replace patient, encounter and payer IDs, SSN, driver's licence, passport, names and address. Use a different label for each type.
- Drop latitude, longitude, birthplace, ZIP, city and county. Drop state too. Group ages of 90 and over, leave out those patients' birth dates, and keep only the order of days for records at that age.
- Date shifting: one non-zero whole-day shift per patient, derived from the secret, applied to every date in all four files, including birth, death and STOP dates.
- Use the stored age for age rules. Recalculating from shifted dates can change an age by a year near a birthday because of leap years.
- Leak scan: search every output for all original IDs, SSNs, licences, passports and full names. Any hit fails the run. Report short or common names that also occur as ordinary words separately, rather than hiding them.

### Query API

- `POST /count`: filters by diagnosis, drug, lab value and age, with optional "after first drug date". Returns only a count.
- `GET /research-question`: the challenge question, using the same query code.
- `GET /quality`: rows in, kept and removed per rule.
- Any count from 0 to 9 returns the same refusal, "fewer than 10", without the number.
- Also refuse if the excluded group is 1 to 9 people, since subtracting from the total would reveal it.
- Accept only known fields through a typed schema. Use parameterised SQL and never accept raw SQL.
- No endpoint returns records, IDs or dates.

### Question files and explanations

A research question is a small JSON file: drug, diagnosis code, minimum age, lab code, cutoff and the timing rule. The metformin question is the default. The final call includes a new research question, so this lets me answer one by editing a file instead of code.

Each answer comes with a plain explanation of the codes, date rule and cutoff, plus a step-by-step cohort funnel.

**The funnel can leak.** If one step has 100 patients and the next has 95, it reveals a group of 5. Send every step through the small-count guard, and also hide any step that differs from the previous visible step by 1 to 9 patients. Show only "hidden" instead, because the reason would be a clue.

### My own feature: privacy attack simulator

`python -m clinguard attack` plays a dishonest researcher against the API:

1. Very narrow filters that match one person.
2. Subtraction: count group A, then A minus one person.
3. Threshold stepping: move the lab cutoff in tiny steps.
4. Overlapping queries repeated to isolate one person.
5. Guessing IDs and injecting SQL.
6. The known limit: combining counts that are each 10 or more apart.

The defence keeps the patient sets behind released counts, and refuses a new query that differs from a released one by 1 to 9 people. The report shows each attack with the defence off, then on. "Off" exists only inside the simulator, and is never an API setting.

Query history survives an API restart. It must hold the actual sets of made-up patient IDs, in a private file the API never serves. A hash or fingerprint of a set can only show that two sets are identical, not that they differ by one person. Clear the history when a new dataset is loaded.

Be honest about limits: colluding users, separate accounts and long query combinations can still leak, and refusals themselves reveal a little. In production I would add per-user budgets, fixed cohort categories and differential privacy noise.

## 5. Bad input tests

`python -m clinguard badinputs` makes these from a small sample, runs them, and prints input, expected response and actual response.

| # | Bad input | Expected response |
|---|---|---|
| 1 | HbA1c of 53 mmol/mol | Converted to about 7.0%, and logged |
| 2 | HbA1c in an unknown unit | Quarantined |
| 3 | Date of 2020-02-30 | Rejected |
| 4 | Record for an unknown patient | Rejected, with no original ID in the log |
| 5 | Exact repeated row | One copy kept |
| 6 | Lab dated before birth | Rejected |
| 7 | Query built to single out one patient | Refused |
| 8 | Two queries that differ by one person | Second one refused |

## 6. Phases

| Phase | Time (IST) | Build | Done when |
|---|---|---|---|
| 0 | 7:30 to 8 PM | Repo, `.gitignore`, skeleton, config | First push; no data in git |
| 1 | 8 to 10 PM | Ingest, normalize, severities, run report | Every file reconciles; every rule has a count |
| 2 | 10 to 11 PM | Research question in SQL and separately in pandas from the raw CSVs | Both answers match |
| 3 | 11 PM to 1 AM | Made-up IDs, date shift, leak scan | Answer unchanged after shifting; 0 leaks |
| Sleep | 1 to 7 AM | | |
| 4 | 7 to 9 AM | Query API, guard, question files, safe funnel | 9 refused, 10 allowed; no funnel step leaks |
| 5 | 9 to 10:15 AM | Bad input tests and metamorphic tests | All pass |
| 6 | 10:15 to 11:30 AM | Attack simulator | Before and after report works |
| 7 | 11:30 AM to 12:30 PM | Fresh clone, second dataset, cleanup | One command works on both |
| 8 | 12:30 to 2:30 PM | README, one-pager, demo | All submission items ready |
| Submit | **2:30 PM** | Early bonus ends at 3 PM | Submitted |
| Buffer | 3 to 7 PM | Bug fixes, call practice, optional dashboard, if updates are allowed | Final push by 6:30 PM |

**Optional dashboard.** One read-only Streamlit page showing `run_report.json`, the guarded answer and the attack results. Start it only when Phases 0 to 8 are done. No points are listed for a UI.

If time runs short, cut in this order: dashboard, threshold stepping attack, `/quality` endpoint. Never cut reconciliation, the leak scan, the bad input tests or the one-pager.

## 7. Tests that matter

- HbA1c on the same day as first metformin does not count; the next day does.
- HbA1c of exactly 5.7 does not count.
- A patient turning 18 on the first metformin date counts; one day younger does not.
- `2020-01-01T23:30:00Z` stays 2020-01-01 on a machine set to IST.
- Two different HbA1c results on one day are both kept.
- Same secret gives the same made-up IDs; a different secret gives different ones.
- The gap in days between a patient's events is the same after shifting.
- Second dataset: take a random subset of patients, give them new IDs, and check that SQL and pandas still agree.

### Metamorphic tests

Change the input in a way that should not matter, then check that the answer stays the same. These need no hardcoded answer, so they work on any dataset.

| Change | Expected |
|---|---|
| Shuffle the rows of all four files | Same answer and same clean data, ignoring row numbers |
| Add exact duplicate observations | Same answer; duplicate count rises by that number |
| Use a new secret | IDs and date shifts change; answer does not |
| Rewrite HbA1c values in mmol/mol | Same answer |
| Turn date shifting on or off | Same answer |

## 8. What to submit

- Repo with setup instructions and the one command. No data.
- Demo of about 3 minutes: run the pipeline, answer the question two ways, show the same answer after shifting, run the bad inputs, run the attack.
- One page: design, limits, what was left out and why, how repeated queries are handled, and the AI log.
- Describe lineage and metamorphic testing as known ideas applied here, not as inventions. Judges may ask.
- Credit: Coherent Data Set, MITRE, CC BY 4.0.
