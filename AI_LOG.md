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
- (to be filled in by me)
