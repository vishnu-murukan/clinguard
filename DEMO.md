# Demo script: 3 minutes

Replace `PATH_TO_FOLDER` with your data folder. The times are from one Windows laptop.

## Before the demo

1. Open a terminal in the project folder, make the text large, and activate the environment:
   `.venv\Scripts\activate` on Windows, or `source .venv/bin/activate` on macOS and Linux.
2. Run these once, because they are too slow to run live:

| Command | Time | Expected |
|---|---|---|
| `python -m pytest` | A few minutes | 279 passed |
| `python -m clinguard metamorphic --data PATH_TO_FOLDER` | 25 to 50 s | 5 of 5 passed |
| `python -m clinguard attack --data PATH_TO_FOLDER` | About 30 s | 5 of 5 blocked, known limit got through |

3. Do one practice run of the live commands below. Repeating the same question is always allowed.
4. In a second terminal, activate the environment, run `python -m clinguard serve` and open `http://127.0.0.1:8000`. Check
   that the Privacy page shows the attacks.

## Live

### 0:00 Introduction (20 s)

**Say:** "ClinGuard turns messy patient records into one private dataset. Researchers can count patients, but never see
one. All the patients here are synthetic."

### 0:20 Run the pipeline (45 s, the command takes 11 to 16 s)

```
python -m clinguard run --data PATH_TO_FOLDER --out out
```

**Say while it runs:** "One command reads the four files, cleans them, makes the private dataset, answers the question
and scans for leaks."

**Expected, near the end:** `Answer: 66`, `pandas finds the same patients: yes`, `Leak scan: 0 leaks`.

**Say, scrolling up to the rules table:** "Every rule shows how many rows it touched. Total protein was labelled grams per
decilitre, but 12,773 values were really per litre, so we divide those by 10. For globulin only the label was wrong, so
dividing would have broken it."

**Show:** reload the dashboard's Overview page and click **Run**. The dots play the steps for about 8 seconds and end at the
same answer. Click **Run** to play it again.

### 1:05 Same answer, three ways (30 s, the command takes 7 to 13 s)

```
python -m clinguard verify --data PATH_TO_FOLDER --out out
```

**Expected:** 66 on all three lines, and `Same set of patients: yes`.

**Say:** "This is SQL before date shifting, SQL after it, and separate pandas code on the raw files. It compares the
patients, not just the number. Shifting does not change the answer, because all of a patient's dates move together."

### 1:35 Bad inputs (35 s, the command takes about 6 s)

```
python -m clinguard badinputs --data PATH_TO_FOLDER
```

**Expected:** `8 of 8 passed`.

**Say:** "This tries six bad rows and two bad queries. An impossible date is rejected. An unknown unit is set aside. A query built to
find one patient is refused. So is a second query that differs from the first by one person."

### 2:10 Attacks (40 s)

Show the dashboard's Privacy page and click **Play attacks**. The full text is in `out/attack_report.md`.

**Expected:** five attacks `Blocked`, and `Combined counts` in red as `Got through`.

**Say:** "This acts as a dishonest researcher, with the guard off and then on. Five attacks are blocked. ID guessing and SQL
injection fail even without the guard, so it gets no credit for those. The last one, attack 6, gets through. It combines
four counts that are far apart, and the guard compares only two at a time. In production I would check combinations,
limit queries per user and add random noise."

### 2:50 Close (10 s)

**Say:** "This lowers the risk but does not remove it, and the attack report shows where it still fails."

## If there is time, or if asked: the report (20 s)

On the Query page, click **Count patients**, then **Download report**, and open the file.

**Expected:** 66 patients, all five steps, `Pandas check: Match`, the command, the code version and the data checksums.

**Say:** "This is one page to print or share. It has what the dashboard already shows, plus what you need to run it
again. A refused question gets no report, and a question pandas has not checked says so."

## If something goes wrong

| Problem | Do this |
|---|---|
| The dashboard says Unavailable | Run the pipeline, then click Retry |
| The button says Report unavailable | Click Count patients again, then Download report |
| The Privacy page says Not run | Run the `attack` command, then reload |
| `No module named ...` | Activate the environment again |
| `the data folder is missing: ...` | Point to the folder that holds the four CSV files |
| `the output folder holds ... file(s) this program did not make` | Use a new folder, such as `--out out2`, in both commands |
| A new question is refused | See section 6 of the README, about `demo` |
