# AI log

I used Claude (chat) to compare the problems, write PLAN.md, draft the prompts for each phase and recheck results
against the raw data. I used Claude Code to write the code, tests and documents. I approved each phase before the next.

Only things that really happened are recorded here. Below, "AI" means Claude Code unless it says otherwise.

## Phase 0: setup and config

**What AI did**
- Re-measured the data findings in the build plan before writing any rules.
- Wrote `.gitignore`, the config, the command line skeleton and the first tests.

**What the check turned up**
- The plan missed a unit problem: 12,773 total protein rows are labelled `g/dL` but hold
  g/L values (60 to 80). A conversion rule was added.
- The plan's count of patient-days with more than one HbA1c row was right for the raw file, but
  drops slightly once exact duplicates are removed. Some of those days have different values.

**What AI got wrong**
- The plan, written by Claude (chat), missed the total protein unit problem. Claude Code found it, and a separate check
  confirmed it.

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
  showed it. It is fixed and has a test.
- It blamed slow tests on loading lookup tables one row at a time and rewrote that part. The
  tests barely got faster. Profiling showed there was no slow step, because each test runs a whole pipeline.

**What the check turned up**
- 2,065 observations are flagged as after death, not the plan's 2,081. The other 16 are ECG
  traces, which are quarantined first.

**What I changed or rejected**
- Row totals were checked separately against the raw files.
- Accepted, including the three rules the AI added beyond the plan: blank required field,
  conflicting patient rows, and impossible STOP or death date.

## Phase 2: the research question, two ways

**What AI did**
- Wrote the SQL and pandas versions, the question file and the boundary tests. Each test runs
  through both versions.
- Broke the code on purpose in six ways, such as counting the same day or using a time zone. The
  tests caught all six.
- Compared the two versions on five other questions. The patient sets matched each time.

**What AI got wrong**
- Nothing found in this phase.

**What I changed or rejected**
- Approved, suggested by Claude (chat): compare the sets of patients, not just the counts.
- Moved my call practice notes out of the repo. Rejected rewriting the git history to remove the old copy.

## Phase 3: made-up IDs, date shifting, leak scan

**What AI did**
- Wrote the privacy step, the private store, the leak scan and tests that plant fake leaks.
- Pointed out that leaving out a birth date does not hide an age over 90, because other ages and dates
  give it away. Replaced dates at 90 or over with the order of the days.
- Checked the outputs for leaks a second way, with code that does not use the project's scanner.
- Broke the privacy code on purpose in seven ways. The tests caught all seven.

**What AI got wrong**
- The first leak scan let DuckDB guess the format of the log files. It crashed on a planted leak with
  odd quoting. Now a strict CSV reader is used, and extra fields are scanned too.

**What I changed or rejected**
- Approved, suggested by Claude (chat): leave out the birth dates of patients aged 90 or over.
- Accepted the stricter rule for records at 90 or over.
- A separate recount gave 525 patients instead of 675. It showed that the number depends on the run date: 675 also
  includes living patients who would be 90 or over today.

## Phase 4: query API, guard, question files, funnel

**What AI did**
- Wrote the guard, history, API, question command and funnel, and their tests.
- Showed "hidden" with no reason on funnel steps, where the plan had "hidden: small difference".
- Kept a separate history for each store, so running the pipeline again cannot be used to clear it.
- Broke the guard on purpose in nine ways. The tests caught eight at first, and all nine after a fix.

**What AI got wrong**
- Three of its new API tests failed at first. The guard was right and the made-up test data was wrong: a
  group was refused because the default funnel had already shown almost the same people.
- Its test for two requests at the same moment still passed with the lock removed, because the two never
  really overlapped. The test now forces them to.
- It expected one database thread per test to fix slow parallel tests. Measured, it helped by about a
  quarter for one run and not visibly for the whole suite.

**What I changed or rejected**
- Approved, suggested by Claude (chat): one guard for the API, the command and the funnel, with the default question
  released first.
- Approved, suggested by Claude (chat): document the effect of the run date on blank birth dates.

## Phase 5: bad input and metamorphic tests

**What AI did**
- Wrote both commands, the temporary sample, the demo store and tests that prove a failure is reported.
- Added checks that the bad queries are fair: one really matches a single patient, and the other is
  allowed when asked alone.

**What AI got wrong**
- The path of the secret key was fixed when the program loaded, so two tests read the real key instead of
  a temporary one. They only read it. The tests failed and showed the mistake, which is fixed.
- Its first "small" sample had 396,150 observations, because patients with diabetes have long records. It
  tried running tests side by side first, which did not help. A profile showed the size was the problem.

**What I changed or rejected**
- Approved, suggested by Claude (chat): a safe demo store with another first question, without bypassing the guard.
- Approved, suggested by Claude (chat): compare the sets of patients in the metamorphic tests, not just the counts.
- Decided not to publish two close counts together.

## Phase 6: privacy attack simulator

**What AI did**
- Wrote six attacks that use only what a researcher can send and see, and scoring with the true data.
- Kept "guard off" as a class inside the simulator, so the API has no such setting.
- Searched the docs and outputs for counts that together reveal a small group.

**What AI got wrong**
- Its first run said SQL injection got through. It had used `%` as an attack, which is the correct unit for HbA1c,
  so it was a normal question. The scoring also forgot to check that the group was small. Both are fixed.
- Its first attacker for the known weakness failed, and the report said BLOCKED. A check against the true data
  showed the weakness was reachable and the attacker was just poor. With sensible targets it gets through.
- The run report showed exact blank counts for the patients file, and two were only a few people apart. Counts of
  people that do not go through the guard are now rounded to the nearest 10.
- This log and the plan gave exact small counts of patient-days. They are now described in words.

**What I changed or rejected**
- Chose to include the simulator, which Claude (chat) suggested during planning.
- Approved, suggested by Claude (chat): attack and report the known weakness instead of hiding it.
- Approved, suggested by Claude (chat): the check of docs and outputs that found the last two problems above.

## Phase 7: fresh clone, second dataset and cleanup

**What AI did**
- Followed the README in a new clone, then ran every command on a random subset with new IDs and names.
- Pinned every package, and added GitHub Actions for Windows, macOS and Linux.
- Added tests for odd folders and data, split long functions, and searched the git history for data and keys.

**What AI got wrong**
- The README said Python 3.11, but the numpy version in use needs 3.12. Python 3.11 now gets an older numpy.
- The README had no clone step, put the Windows and macOS commands in one block, and did not say what to do when
  PowerShell blocks scripts.
- File and database errors could still show a stack trace. They now give a one-line message. A database message can
  quote patient data, so only the kind of error is shown.
- Its own test for "guard off" searched the help text for words, and failed when the help was reworded. It now
  checks the exact list of options.

**What I changed or rejected**
- Kept attack 6 as a documented limit instead of adding a fix now.
- Approved, suggested by Claude (chat): test a second dataset, the edge cases and three systems.

## Phase 8: submission documents

**What AI did**
- Wrote the README, the one-pager and the demo script, and finished this log from my answers.

**What AI got wrong**
- It had written in `DESIGN.md` that the simulator idea came from security testing, without asking me. This is corrected.
- This log said "I asked for" about things that Claude (chat) had suggested and I had approved. This is corrected.

**What I changed or rejected**
- Rejected fixing attack 6 at the last minute.
- Rejected building a dashboard at this point. I changed this later, see Phase 9.

## Phase 9: dashboard

**What AI did**
- Built the four pages in plain HTML, CSS and JavaScript, served by the existing API, and wrote their tests.
- Opened the page in a real browser, compared every number with the reports, and typed HTML and SQL into the fields.

**What AI got wrong**
- The first "By file" table was too wide for its panel. The browser check found it, and it is fixed.

**What I changed or rejected**
- Changed my earlier decision and had the dashboard built, on a separate branch.
- Required every patient count to go through the guard, and attack 6 to be shown in red.

### Dark redesign

**What AI did**
- Rebuilt the look of the four pages, and wrote the patient field and attack animations in plain JavaScript.
- Checked in a real browser: numbers against the reports, hidden steps, reduced motion, a narrow screen and drawing speed.

**What AI got wrong**
- The word "Refused" first overlapped the shield. A screenshot showed it, and it is fixed.
- A table for screen readers made the Data Quality page too wide on a phone. The browser check found it, and it is fixed.

**What I changed or rejected**
- Replaced my earlier light style with a dark one, on a separate branch.
- Chose the patient field, and required that a hidden step must not move the dots.

## Phase 10: research report

The idea was suggested by AI, and I chose it.

**What AI did**
- Added the report, its button on the Query page and its tests.
- Saw that the middle steps of a new question would release new counts, so the report says "Not shown" for them.
- Downloaded real reports in a browser, printed them and ran the leak scan on them.

**What AI got wrong**
- The first commands in a report for a new question left out the pipeline run they depend on. This is fixed.
- One new test used a group too close to another one, and the guard refused it. The guard was right, so the test was
  changed.

**What I changed or rejected**
- Rejected a what-if preview and a privacy observatory, because they could help an attacker find small groups.
- Required "Not checked" for questions pandas has not checked, and no report for refused questions.
