#!/usr/bin/env python3
"""MCGG opponent predictor - CLI.

  mcgg.py run                     interactive session
  mcgg.py selftest                verify engine against known lobby dump
"""
import sys
from engine import Solver, STAGE_LABELS

REAL = {"S": "A", "C6": "B", "C2": "C", "C4": "D", "C5": "E", "C3": "F", "C1": "G", "C7": "H"}
DUMP = [
    ("I-1",  [("S", "C6")]),
    ("I-2",  [("S", "C2"), ("C6", "C4")]),
    ("I-3",  [("S", "C4"), ("C6", "C2")]),
    ("II-1", [("S", "C5"), ("C6", "C3"), ("C2", "C1"), ("C4", "C7")]),
    ("II-2", [("S", "C3"), ("C6", "C5"), ("C2", "C7"), ("C1", "C4")]),
    ("II-3", [("S", "C1"), ("C7", "C6"), ("C3", "C4"), ("C2", "C5")]),
    ("II-4", [("S", "C7"), ("C3", "C2"), ("C5", "C4"), ("C6", "C1")]),
    ("II-5", [("S", "C6"), ("C3", "C5"), ("C7", "C1"), ("C2", "C4")]),
    ("III-1",[("S", "C2"), ("C3", "C7"), ("C5", "C1"), ("C6", "C4")]),
    ("III-2",[("S", "C4"), ("C7", "C5"), ("C6", "C2"), ("C3", "C1")]),
    ("III-3",[("S", "C5"), ("C6", "C3"), ("C7", "C4"), ("C2", "C1")]),
    ("III-4",[("S", "C3"), ("C6", "C5"), ("C7", "C2"), ("C1", "C4")]),
    ("III-5",[("S", "C1"), ("C6", "C7"), ("C2", "C5"), ("C4", "C3")]),
]


def selftest():
    players = ["S"] + [f"C{i}" for i in range(1, 8)]
    s = Solver(players)
    for stage, pairs in DUMP:
        s.observe(stage, pairs)
    cands = s.candidates()
    print(f"seat assignments consistent with all 13 stages: {len(cands)}")
    ok = True
    for stage, pairs in DUMP:
        idx = STAGE_LABELS.index(stage)
        real = {frozenset(p) for p in pairs}
        pred = s._pred(idx, REAL)
        if not real <= pred:
            ok = False
            print(f"FAIL {stage}")
    print("reproduces all 13 stages:", ok)

    print("\nblind prediction (only first N stages seen):")
    for n in range(2, 8):
        s2 = Solver(players)
        for stage, pairs in DUMP[:n]:
            s2.observe(stage, pairs)
        nxt = DUMP[n]
        res = s2.predict_stage(nxt[0], "S")
        actual = next((b if a == "S" else a) for a, b in nxt[1] if "S" in (a, b))
        flag = "OK" if res.get("opponent") == actual else "WRONG"
        print(f"  after {n:2d} stages -> {nxt[0]:6s} pred={res.get('opponent'):4s} "
              f"actual={actual:4s} conf={res.get('confidence', 0):.2f} {flag}")


def interactive():
    print("8 player names, comma separated. put YOUR name first.")
    names = [x.strip() for x in input("players: ").split(",") if x.strip()]
    if len(names) != 8:
        print("need exactly 8")
        return
    me = names[0]
    s = Solver(names)

    print("\nFor each stage: 'skip' to move on, or pairs like: A-B, C-D, E-F, G-H")
    print("You only need stages up to III-2 for full confidence.\n")

    idx = 0
    while idx < len(STAGE_LABELS):
        stage = STAGE_LABELS[idx]
        hint = s.predict_stage(idx, me)
        line = f"[{stage}]"
        if hint.get("ok") and s.obs:
            line += f" predicted opponent: {hint['opponent']} ({hint['confidence']*100:.0f}%)"
        print(line)
        raw = input("  pairs> ").strip()
        if raw.lower() in ("q", "quit", "exit"):
            break
        if raw.lower() in ("s", "skip"):
            s.observe(stage, [])
        else:
            pairs = []
            for chunk in raw.replace(";", ",").split(","):
                chunk = chunk.strip()
                if "-" in chunk:
                    a, b = [x.strip() for x in chunk.split("-", 1)]
                    if a and b:
                        pairs.append((a, b))
            s.observe(stage, pairs)
        nxt = s.predict_stage(idx + 1, me)
        if nxt.get("ok"):
            print(f"  -> NEXT ({nxt['stage']}): {nxt['opponent']}  "
                  f"[{nxt['confidence']*100:.0f}% over {nxt['candidates']} models]")
            if nxt["confidence"] < 1.0:
                alt = {k: v for k, v in nxt["votes"].items() if k != nxt["opponent"]}
                print(f"     other possibilities: {alt}")
        elif nxt.get("error"):
            print(f"  -> {nxt['error']}")
        idx += 1

    print("\nfull schedule from current observations:")
    sched = s.full_schedule(me)
    if sched:
        for st, opp, conf in sched:
            mark = "" if conf == 1.0 else f"  ({conf*100:.0f}%)"
            print(f"  {st:6s} vs {opp or '-':4s}{mark}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    selftest() if cmd == "selftest" else interactive()
