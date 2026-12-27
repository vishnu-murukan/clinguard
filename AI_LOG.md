# AI log

An AI coding assistant was used throughout. Only things that really happened are recorded here.

## Phase 0: setup and config

**What AI did**
- Re-measured the data findings in the build plan before writing any rules.
- Wrote `.gitignore`, the config, the command line skeleton and the first tests.

**What the check turned up**
- The plan missed a unit problem: 12,773 total protein rows are labelled `g/dL` but hold
  g/L values (60 to 80). Added a conversion rule.
- The plan counts 19 patient-days with more than one HbA1c row. That is right for the raw
  file; after exact duplicates are removed it is 18, and on 7 of them the values differ.

**What AI got wrong**
- Nothing found yet in this phase.

**What I changed or rejected**
- Accepted the protein, HbA1c and creatinine findings. Limited the protein rule to LOINC 2885-2.

## Phase 1: ingest, normalize, run report

**What AI did**
- Wrote the ingest, cleaning, drug name and report code, and tests using invented patients.
- Recounted duplicates, ECG traces, protein conversions and STOP before START in plain Python
  from the raw files. The row numbers matched the pipeline's logs exactly.

**What AI got wrong**
- The first drug name rule read `MG/ACTUAT` as a second ingredient, so four inhaler and spray
  drugs got names like "actuat metered dose inhaler / albuterol". Reading through all 161 names
  showed it. Fixed, with a test.
- It blamed slow tests on loading lookup tables one row at a time and rewrote that part. The
  tests barely got faster. Profiling showed no slow step: each test runs a whole pipeline.

**What the check turned up**
- 2,065 observations are flagged as after death, not the plan's 2,081. The other 16 are ECG
  traces, which are quarantined first.

**What I changed or rejected**
- (to be filled in by me)
