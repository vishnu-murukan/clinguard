# Design notes

Rules and numbers live in `clinguard/config.py`. The one-page summary is `ONE_PAGER.md`.

## Unit labels that are wrong in the source

| Test | Written | What the values show | Rule |
|---|---|---|---|
| Globulin `10834-0` | `g/L` | 2.0 to 3.5: already g/dL | Correct the label, keep the value |
| Total protein `2885-2` | `g/dL` | One group at 6 to 8.5, another at 60 to 80, nothing between | From 20 up, treat as g/L and divide by 10 |

Check on total protein: albumin + globulin from the same blood draw averages about 7.25,
and the high group averages 70.08. That fits 7.0 g/dL, not 70.

## Cleaning decisions

- **Each row has one outcome.** A removed row is counted once, under the first rule it breaks,
  so the totals add up. Kept comes from the clean table and removals come from the log, so a
  lost row would stop the run.
- **Exact duplicates go first**, on the full original row. After timestamps are cut to dates,
  two real tests on one day could look the same.
- **Conflicting patient rows** (one ID, different details) are set aside, not guessed at. Their
  records then count as unknown patient. The supplied data has none.
- **An impossible STOP or death date** is blanked and flagged. The record itself is still useful.
- **A lab missing from the unit lookup** is kept only if the file gives it a single unit.
- **Unusual values are flagged, never removed.** The limits in `config.py` are my own wide limits,
  not a clinical standard. 4,547 HbA1c results under 3% are flagged; they are very low for a
  real patient but do not affect an "above 5.7" question.
- **Raw rows stay in memory** during a run, and spilling to disk is turned off. The one exception is the
  small sample used by the test commands, described below. Removed rows are not copied
  anywhere: the log's file and row number point back to the source.
- **Not carried into the clean tables:** costs, location, birthplace and ZIP. No question needs them.

## Answering the question independently

- The pandas version imports nothing from the project, and a test checks that. It matches drugs by
  a word in the raw description, works out age differently and has its own HbA1c conversion.
- It compares the sets of patients, because two different groups can have the same size.
- **Limit:** it does not know brand names or the globulin and total protein fixes, so it cannot
  confirm a question that depends on those. Such a question would normally show up as a mismatch.
- Someone born on 29 February turns 18 on 1 March in a year without a 29 February.
- `verify` shows its count through the same guard as the API, and shows none if the versions differ.

## Privacy

- **Made-up IDs** are HMAC-SHA256 with a random secret key. A plain hash is not enough: there are
  only a billion possible SSNs, so anyone could hash them all and look a person up.
- **Each kind of value has its own label** (`PAT-`, `ENC-`, `SSN-` and so on), which is part of the hash.
  First, last and maiden names become one ID, so common first names do not stand out.
- **Dropped completely:** city, state, county, ZIP, coordinates, birthplace, name prefix and all costs.
- **Date shifting:** one shift per patient, 1 to 365 days either way, on every date in all four files.
- **Age 90 and over** is stored as 90, and the birth date is left out. That is not enough alone: an
  age of 80 on one record and a date 15 years later on another still give 95. So records at 90
  or over keep no date, only the order of the days (`day_after_90`). "On a later day" can still be
  answered exactly. The cost is that researchers cannot measure time gaps at that age.
- **The number of blank birth dates depends on the run date.** A living patient who would be 90 or over
  today has no birth date in the store, even if their last record was at 80. So a later run on
  the same files can blank more birth dates. The run report shows the date used. Answers do not
  change, because they use the stored ages.
- **Counts of people outside the guard are rounded** to the nearest 10 in the run report: blank fields in the
  patients file, and blank birth dates. Two exact counts of similar size could reveal a few people.
  Counts of rows are exact.
- **No link back:** the store has no row numbers and is sorted by made-up ID.
- **Files appear in the output folder only after the leak scan passes.** Until then they wait in a
  subfolder that is always removed at the end.

## Leak scan

- Searches every text column, log and report for every original ID, SSN, licence, passport, full
  name, address and the secret key, including inside longer text. One leak fails the run.
- The store is read through DuckDB, because its file is compressed and a plain search would miss text.
- Single names that are also ordinary words, such as White, are counted and reported, not failed.
- **Limits:** it finds values as written, in any letter case, and names with or without their digits.
  It would miss a misspelled name or an SSN without dashes. IDs shorter than 6 characters are
  only reported as possible matches.

## What the private store does not promise

The store is still about single people. Someone who knew several facts about a patient, such as rare
diagnoses and the gaps between them, might recognise them. So the file is for the data operator,
and researchers only get counts.

## The small-count guard

All counts of patients go through one class in `guard.py`: the API, the `question` and `verify`
commands, the funnel and the run report. A count is refused if any of these is true:

1. It is under 10, including 0.
2. It leaves out 1 to 9 patients of the whole dataset.
3. Its set of patients differs by 1 to 9 people from any set released before.

- **Sets, not sizes.** Two groups of 100 can differ by one person. Only the sets show that, so the
  history keeps sets of made-up IDs in `.clinguard/history.sqlite`, which the API never serves.
- **One refusal text.** It does not say which rule was broken, because that would be a clue.
- **Check and save under one lock,** so two requests at the same moment cannot both get through.
- **The default question goes first** on a new store, with its funnel. Otherwise a similar query could
  block it. Its answer is released before its steps.
- **The history belongs to a store.** The same files and key give the same store, so running the pipeline
  again does not clear it. New data or a new key starts an empty history. The only other way is
  `history --clear` on this computer.
- **A hidden funnel step** says only "hidden".
- **`/quality` counts rows, not patients.** It hides 1 to 9 rows removed, and then hides `kept` too,
  because subtracting would show the number.

**What it costs.** Honest questions get refused too. After one cutoff is answered, a slightly different
cutoff may not be. The order of questions changes what is answered.

**What can still leak.** The attack simulator gets through this way, see below. Several people sharing answers are covered, since the history is shared. But a long
series of overlapping counts, each 10 or more apart, can still be combined to work out a small group.
Two stores of the same patients, such as a demo and the main one, can be compared with each other.
A refusal also says a little: that something is under 10. In production I would add a query budget for
each user, fixed age and lab categories, and random noise (differential privacy).

## Bad input and metamorphic tests

- **Real code, temporary data.** Both commands use the real pipeline and the real guard on a sample. The
  sample holds raw rows, so it goes in the system's temporary folder, never inside a git
  repository, and is deleted even if a test breaks. A power cut could leave it behind.
- **Each check shows it is a fair test.** The query for one person is first confirmed to match exactly one
  patient. The second of the two similar queries is first shown to be allowed when asked alone.
- **Metamorphic testing is a known idea,** applied here: when the right answer is unknown, change the input in
  a way that should not matter and check that the answer stays the same. The patients found are compared by their
  original IDs, in memory only, not just the counts.
- **Limit:** these tests can only find mistakes that show up when the input changes. A rule that is wrong in
  the same way every time would pass, which is why the pandas check exists too.

## Demo stores

The store file records whether it is a demo and which question is released first. The program picks
the key and history from that, so a store cannot be paired with the wrong history by mistake. A demo
never overwrites the main store, and there is no setting that turns the guard off.

## Dashboard

- **No way around the guard.** The page gets patient counts only from `/research-question` and `/count`. A refusal shows
  one word, "Refused", and the page never reads the reason.
- **Two extra addresses** give it names for the dropdowns and the results of the checks. They pass on named fields only,
  so a new field in a report does not appear by accident.
- **Dropdown names are a fixed list,** not read from the store. A list made from the patients would show which
  rare conditions exist. The cost is that a code outside the list can only be asked through the API or a question file.
- **The patient field is a drawing of released counts.** It gets only step names and counts from `/research-question`.
  Which dots stay is random, so no dot is a certain patient. A hidden step says "Hidden" and moves no dots, because the
  number of dots leaving would show the count. Above 20,000 patients, each dot stands for an equal share.
- **Attack animations show saved results.** They play what `attack` wrote. They do not run an attack.
- **The downloaded report adds no patient counts.** The server makes one only for a question `/count` has already
  answered, and asks the guard again first. Refused and never-asked questions get the same reply, and nothing is run.
  Middle steps appear only if the Overview page shows them, because each new step would release another count.
- **The report says only what was checked.** The pandas result is saved for the default question only, so any other
  question says "Not checked". Data checksums are of whole files and describe no patient.
- **Row totals hidden by `/quality` stay hidden.** If any part of a sum is hidden, the whole sum is.
- **Values are added as text,** and the browser is told to refuse inline scripts and other sites.
- **Limit:** opening `/docs`, the page FastAPI makes, loads its files from the internet. The dashboard does not.

## My own feature: the attack simulator

AI suggested the idea during planning, building on the brief's question about several queries that together reveal one
person. I chose to include it. The attacks are known ones from work on statistical databases, not inventions.

- **Fair attackers.** They send real requests to the real API code and see only its replies. They know public code
  lists and which drug treats which condition. The true data is used only to score them.
- **Strict scoring.** Besides the attacker's own claim, every pair of released answers is checked against
  the true data, in case the guard slipped and the attacker did not notice.
- **"Guard off" exists only inside `attack.py`.** No API, config or command setting can turn it off.
- **ID guessing and SQL injection fail with the guard off too.** Typed fields and SQL parameters stop them, so the
  report does not credit the guard.
- **The known limit gets through.** Take everyone with a condition, subtract those on its usual drug and those with a
  high lab, and add back those with both. That gives the people with neither, which can be a small group even when
  all four counts are far apart. The guard compares answers two at a time, so it cannot see this.
- **How to fix it.** Check whether the new answer and all earlier ones can be combined into a small group. That gets
  slow as the history grows, so a real service would add a query budget for each user, fixed categories in place of
  free cutoffs, and random noise.
