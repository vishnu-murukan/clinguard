# ClinGuard

Turns four raw patient CSV files into one clean, private dataset, and lets researchers
count patients without seeing individuals.

**Status:** in progress. The commands are listed but not built yet.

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

Data: Coherent Data Set, MITRE, CC BY 4.0. It is not included in this repository.
