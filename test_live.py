#!/usr/bin/env python3
"""End-to-end test: real HTTP against a running tracker instance.

  python3 test_live.py                      # against localhost:8095
  python3 test_live.py https://mcgg-tracker.luizz.my.id

Covers session setup, manual pairing, OCR on synthetic result screens, and the
6-observation certainty lock. Asserts zero false-certainty.
"""
import io
import sys

import requests
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]

DUMP_MINE = ["C6", "C2", "C4", "C5", "C3", "C1", "C7"]
DUMP_OTHERS = [
    ["C2", "C4"], ["C6", "C4"], ["C6", "C2"],
    ["C6", "C3", "C2", "C1"], ["C6", "C5", "C2", "C7"], ["C7", "C6", "C3", "C4"],
    ["C3", "C2", "C5", "C4"],
]


def font(size):
    for p in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def result_screen(me, opp, others):
    """Synthetic MCGG result screen: my row shows me VS opponent."""
    W, H = 1080, 1920
    im = Image.new("RGB", (W, H), (18, 22, 30))
    d = ImageDraw.Draw(im)
    fb, fs = font(72), font(44)
    d.text((W // 2 - 260, 120), "BATTLE RESULT", font=fb, fill=(230, 235, 245))
    y = 640
    d.text((120, y), "PLAYER", font=fs, fill=(150, 160, 180))
    d.text((520, y), me, font=fb, fill=(235, 240, 250))
    d.text((760, y), "VS", font=fs, fill=(200, 120, 120))
    d.text((840, y), opp, font=fb, fill=(235, 240, 250))
    y += 220
    for n in others:
        d.text((120, y), "PLAYER", font=fs, fill=(150, 160, 180))
        d.text((520, y), n, font=fb, fill=(210, 215, 230))
        y += 150
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def main():
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8095").rstrip("/")
    token = "selftest-live"
    players = ["S"] + [f"C{i}" for i in range(1, 8)]
    fails = 0

    r = requests.post(f"{base}/api/session", json={"token": token, "players": players},
                      timeout=30).json()
    assert r["ok"], r
    print("session created, ready:", r["state"]["ready"])

    # manual pairing path
    r = requests.post(f"{base}/api/pair", params={"token": token},
                      data={"pairs": "S-C6, C6-C4"}, timeout=30).json()
    assert r["ok"], r
    print("manual pair recorded:", r["recorded"])

    # reset then drive purely through OCR screenshots
    requests.post(f"{base}/api/session", json={"token": token, "players": players}, timeout=30)
    expected_conf = [None, None, None, None, None, None, 1.0]
    for i, (opp, others) in enumerate(zip(DUMP_MINE, DUMP_OTHERS)):
        img = result_screen("S", opp, others)
        r = requests.post(f"{base}/api/shot", params={"token": token},
                          files={"image": ("s.png", img, "image/png")}, timeout=90).json()
        if not r.get("ok"):
            print(f"  stage {i}: shot failed {r.get('error')}")
            fails += 1
            continue
        rec = r.get("recorded")
        reason = r["ocr"]["reason"]
        nxt = (r.get("state") or {}).get("next") or {}
        good = rec and rec["opponent"] == opp
        if not good:
            fails += 1
        conf = nxt.get("confidence")
        print(f"  stage {i}: ocr->{rec['opponent'] if rec else None:4s} "
              f"actual={opp:4s} [{reason}] next={nxt.get('opponent')} "
              f"conf={conf} {'OK' if good else 'MISMATCH'}")

    st = requests.get(f"{base}/api/state", params={"token": token}, timeout=30).json()["state"]
    print("\nobserved:", st["obs_count"], "/", st["target_obs"])
    certain = [s for s in st["schedule"] if s[2] >= 0.999]
    print("schedule rows:", len(st["schedule"]), "| certain rows:", len(certain))
    print("next:", st.get("next"))

    # no false certainty: every 100% row must belong to the real schedule
    real = {"I-1": "C6", "I-2": "C2", "I-3": "C4", "II-1": "C5", "II-2": "C3",
            "II-3": "C1", "II-4": "C7", "II-5": "C6", "III-1": "C2", "III-2": "C4",
            "III-3": "C5", "III-4": "C3", "III-5": "C1"}
    bad = [(lab, opp) for lab, opp, c in certain if lab in real and real[lab] != opp]
    print("false-certainty rows:", bad)
    if bad:
        fails += len(bad)

    print("\nFAILURES:", fails)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
