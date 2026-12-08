# MCGG Opponent Predictor

Predicts your next opponent in Magic Chess: Go Go (8-player lobby).

Live: https://mcgg.luizz.my.id/

## What was reverse engineered

Not the game binary. The **pairing schedule**, from a real 13-stage lobby dump
(`ALUR MATCH.xlsx`, tsalis-dev/magicchess-predict).

Findings, each verified programmatically:

1. **An 8-player lobby has 28 possible pairings** (`C(8,2)`).
2. Stages `II-1 .. III-2` form a perfect **1-factorization of K8** — 7 disjoint
   perfect matchings covering all 28 pairs exactly once.
3. **That block repeats with period 7.** Confirmed by exact repeats in the dump:
   - `II-1` == `III-3`
   - `II-2` == `III-4`
   - `II-3` == `III-5`
4. Your opponent sequence is a fixed 7-cycle. In the dump: `C6, C2, C4, C5, C3, C1, C7`
   then repeat.
5. It is **not** classic circle-method rotation. All `7!` starting orders tested —
   none reproduce the observed factors. Hence the factor table is stored explicitly
   rather than derived.

## The inference part

The table is in abstract slot space (`A`..`H`). Which player sits in which slot is
unknown at match start. The engine enumerates all `8! = 40320` seat assignments and
keeps only those consistent with every observed pair.

Constraint collapse, measured on the real dump:

| stages observed | surviving seat assignments | next opponent |
|---|---|---|
| 1 | 5760 | ambiguous |
| 2 | 192 | certain |
| 3 | 192 | ambiguous (byes) |
| 4 | 8 | certain |
| 5–7 | 8 | certain |

After **4 stages** the answer is certain — 8 survivors, all agreeing. Stages 8–13 of
the dump were predicted blind and matched reality 6/6.

Low confidence is surfaced honestly, never hidden behind a guess.

## Files

```
engine.py          reference engine + solver (Python)
mcgg.py            CLI: `selftest` / `run` (interactive)
index.html         browser app (what runs at the URL)
test_js_engine.py  drives the real JS engine via node against the dump
```

## Verify

```bash
cd /home/ubuntu/projects/mcgg-predict
python3 mcgg.py selftest        # 13/13 stages reproduced
python3 test_js_engine.py       # JS engine vs dump, 0 false-certainty
```

## Caveat

The period-7 structure is verified on one 8-player lobby. Eliminations shift which
players remain; record the stage after a wipe and certainty returns. If Moonton changes
the schedule the model will report "no model fits" rather than mislead — re-derive the
factor table from a fresh dump and update `T` in both `engine.py` and `index.html`.

Deployed via Caddy: `mcgg.luizz.my.id` → `file_server` at `/srv/mcgg`.
Edits to `index.html` must be copied to `/srv/mcgg/index.html` to go live.


---

# Auto-connect (live capture)

`https://mcgg-tracker.luizz.my.id/tracker` — phone-friendly live console.
Screenshots go in, next opponent comes out. OCR runs on the server.

## Why the phone pushes

Pairing only exists on the phone screen. The VPS sits behind NAT and cannot reach
your device, so the phone is the sender. One-way HTTP POST, nothing to punch through.

## Setup (once)

1. Open `https://mcgg-tracker.luizz.my.id/tracker` → **Setup** tab.
2. Pick a session token (any secret string). Use the same token on the uploader.
3. Enter your IGN + the 7 other names, exactly as shown in the game HUD.
4. Save players.

## Running the uploader

**Option A — screenshot folder (works on any phone, no root, no ADB)**

```bash
pip install requests
python3 upload.py --token YOURTOKEN --url https://mcgg-tracker.luizz.my.id
```

Watches `DCIM/Screenshots` (and the usual variants) and uploads each new shot.
Press the shutter on the result screen each stage. Old shots are skipped on start.

**Option B — ADB pipe (no files on disk)**

```bash
python3 upload.py --token YOURTOKEN --url https://mcgg-tracker.luizz.my.id --adb
```

Pipes `adb exec-out screencap -p` straight to the server. Needs wireless debugging
on the phone and `adb` reachable. No screenshots saved.

**Option C — manual, zero install**

Type the pair line in the tracker's Manual entry box: `S-C6`. Same result, one
keystroke per stage. This is also the fallback when OCR misreads.

## What the OCR actually does

Result screens list several players at once, so "the name is somewhere in the image"
is the wrong test — that picked the wrong player every time in testing. The server
instead OCRs word boxes, groups them into visual rows, finds **your** name, and takes
the neighbour on the same row (then the adjacent row, then the model's expected name).

Commit rules, in order:

| evidence | action |
|---|---|
| opponent on same row as you | auto-commit |
| exactly one other name recognised | auto-commit |
| OCR pick equals model prediction | auto-commit |
| anything else | **not** committed — read shown, you pick |

A wrong auto-commit is worse than no commit, so ambiguous reads never write.

## Certainty

Only your own opponent per stage is needed — not all 8 pairings. Constraint collapse
with one name per stage:

| stages | models | next opponent |
|---|---|---|
| 1 | 5760 | ambiguous |
| 3 | 192 | ambiguous |
| 5 | 16 | 50% |
| **6** | **8** | **100% locked** |

Locked at 6 stages, then every remaining stage is certain.

## Deploy

```bash
sudo systemctl restart mcgg-tracker     # gunicorn on 127.0.0.1:8095
```

Caddy: `mcgg-tracker.luizz.my.id` → `127.0.0.1:8095`.
Unit file in `deploy/mcgg-tracker.service`.

## Verify

```bash
python3 test_live.py https://mcgg-tracker.luizz.my.id   # 7 stages, 0 failures
```

Asserts zero false-certainty: every 100% row must match the real schedule.

## Limits worth knowing

- OCR needs real screenshots to calibrate. Synthetic screens are tested; if MCGG uses
  a font or layout the OCR misreads, the tracker shows the raw read instead of
  committing, and Manual entry still works. Tune `_ocr_rows` (crop, `--psm`, whitelist)
  against one real screenshot if accuracy is poor.
- Auto-capture mid-match would need accessibility/service hooks on the phone; the
  folder watcher plus a shutter press is one tap and needs no special permissions.
