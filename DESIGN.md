# Design notes

Rules and numbers live in `clinguard/config.py`. The one-page summary comes in phase 8.

## Unit labels that are wrong in the source

| Test | Written | What the values show | Rule |
|---|---|---|---|
| Globulin `10834-0` | `g/L` | 2.0 to 3.5: already g/dL | Correct the label, keep the value |
| Total protein `2885-2` | `g/dL` | One group at 6 to 8.5, another at 60 to 80, nothing between | From 20 up, treat as g/L and divide by 10 |

Check on total protein: albumin + globulin from the same blood draw averages about 7.25,
and the high group averages 70.08. That fits 7.0 g/dL, not 70.
