# ClinGuard: count patients without seeing them

Dumroo Hackathon 2026, Problem 3. Data: Coherent Data Set, MITRE, CC BY 4.0 (synthetic patients).

**Question:** how many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?

**Answer: 66 patients.** SQL before date shifting, SQL after it, and separate pandas code on the raw files all find the same patients.

**Design.** One command reads four CSV files as text, cleans them, builds a private DuckDB store, answers the question and scans for leaks. Researchers get counts through a guarded API. Questions are small JSON files, so a new one needs no code. A dashboard shows the answer, a query form, data quality and attack results, through the same guard. Each answer can be downloaded as a printable report.

## Main data rules

| Problem in the data | What the pipeline does | Rows |
|---|---|---:|
| Exact repeats | Keep one copy | 1,249 |
| Heart traces (ECG) | Leave out: may identify a person | 2,144 |
| Globulin says g/L, but values are already g/dL | Fix the label only | 12,773 |
| Total protein says g/dL, but 60 to 80 is really g/L | Divide by 10 | 12,773 |
| Dates and timestamps mixed | Keep the date as written, no time zone change | 1,848,226 |
| Blank STOP date | Keep, and leave blank (ongoing or unknown) | 33,826 |
| STOP before START | Keep the row, blank the STOP | 70 |
| Dated after death / unusual lab value | Keep and flag | 2,206 / 4,827 |
| Drug names | Use the generic name | 371,210 |

Unknown patients, impossible dates and records before birth are rejected. The supplied data had none. Every removed row is logged with a reason, and the totals add up for each file.

## Privacy

- **Made-up IDs:** a keyed hash (HMAC-SHA256) replaces names, addresses and all ID numbers. Location is dropped.
- **Date shifting:** each patient's dates all move by the same 1 to 365 days, so gaps and the answer stay the same.
- **Ages 90+:** shown as one group, with no birth date and only the order of days.
- **Minimum count of 10:** smaller groups are refused, and so are counts that leave out 1 to 9 patients.

**Several queries that together reveal one person.** The guard remembers the set of patients behind each answer and refuses a new one that differs from any earlier one by 1 to 9 people. **What still gets through:** attack 6 combines four counts that are far apart and isolates a group under 10, because the guard compares answers only two at a time. **In production:** check combinations of answers, limit queries per user, use fixed age and lab groups, and add random noise (differential privacy).

## My own feature: a privacy attack simulator

It plays a dishonest researcher, with the guard off and then on. The guard stops narrow filters, subtraction, tiny cutoff steps and repeated overlaps. ID guessing and SQL injection fail even with it off. Claude (chat) suggested the idea during planning, building on the brief's question about combined queries. I chose to include it.

## Limits, and what was left out

- The risk is lower, not zero. The store still has one row per patient, so only its operator should hold it.
- The guard also refuses some honest questions, and there are no user accounts.
- Left out: a fix for attack 6 (the brief asks for an explanation, not code).

## AI log (full version in AI_LOG.md)

- **Used for:** Claude (chat) compared the problems, wrote the plan, drafted prompts and rechecked results. Claude Code wrote the code, tests and documents. I approved each phase.
- **Got wrong:** the plan missed the total protein problem. A test for two requests at once passed with the lock removed. The first attack 6 was too weak and looked blocked.
- **I changed or rejected:** limited the protein rule to one lab code, and rejected rewriting the git history, a last-minute fix for attack 6, and a what-if preview that could help an attacker. I first rejected a dashboard, then added one.
