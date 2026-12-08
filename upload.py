#!/usr/bin/env python3
"""Screenshot uploader for the MCGG live tracker.

Runs on the phone (Termux) or next to it. Watches a folder of screenshots and
POSTs each new one to the tracker, which OCRs it server side.

  python3 upload.py --token TOKEN
  python3 upload.py --token TOKEN --url https://mcgg.luizz.my.id
  python3 upload.py --token TOKEN --dir /sdcard/DCIM/Screenshots
  python3 upload.py --token TOKEN --once path/to/shot.png     # single file

Two capture modes:
  watch  (default) polls the screenshot folder. Works everywhere, manual shutter.
  adb              pipes `adb exec-out screencap -p` straight to the server. Needs
                   wireless debugging, no files on disk.
"""
import argparse
import hashlib
import io
import os
import subprocess
import sys
import time

try:
    import requests
except ImportError:
    sys.exit("need requests: pip install requests")

DEFAULT_DIRS = [
    "/sdcard/DCIM/Screenshots",
    "/sdcard/Pictures/Screenshots",
    "/storage/emulated/0/DCIM/Screenshots",
    os.path.expanduser("~/storage/pictures/Screenshots"),
]
SEEN = {}


def shot_hash(data):
    return hashlib.sha1(data).hexdigest()[:16]


def post(url, token, data, filename="shot.png", timeout=45):
    try:
        r = requests.post(f"{url}/api/shot",
                          params={"token": token},
                          files={"image": (filename, data, "image/png")},
                          timeout=timeout)
        j = r.json()
    except Exception as exc:
        print(f"  upload failed: {exc}")
        return None
    if not j.get("ok"):
        print(f"  error: {j.get('error')}")
        return None
    ocr = j.get("ocr") or {}
    rec = j.get("recorded")
    st = j.get("state") or {}
    if rec:
        nxt = st.get("next") or {}
        line = f"  recorded {rec['stage']}: vs {rec['opponent']}"
        if j.get("corrected"):
            line += "  [corrected by model]"
        print(line)
        if nxt:
            pct = round(nxt.get("confidence", 0) * 100)
            print(f"  NEXT {nxt.get('stage')}: {nxt.get('opponent')}  {pct}%"
                  f"  ({nxt.get('models')} models)")
    else:
        print(f"  no name matched. OCR saw: {ocr.get('found')}"
              f"  raw: {(ocr.get('raw_head') or '')[:90]!r}")
    return j


def resolve_dir(explicit):
    if explicit:
        return explicit if os.path.isdir(explicit) else None
    for d in DEFAULT_DIRS:
        if os.path.isdir(d):
            return d
    return None


def watch(url, token, folder, interval):
    print(f"watching {folder} every {interval}s  -> {url}")
    # mark existing shots as seen so we do not replay old ones
    now = time.time()
    for fn in os.listdir(folder):
        p = os.path.join(folder, fn)
        if os.path.isfile(p) and now - os.path.getmtime(p) > 60:
            try:
                with open(p, "rb") as fh:
                    SEEN[shot_hash(fh.read())] = True
            except OSError:
                pass
    print(f"  {len(SEEN)} old shots ignored, waiting for new ones")
    while True:
        try:
            files = [os.path.join(folder, f) for f in os.listdir(folder)]
            files = [p for p in files if os.path.isfile(p)
                     and p.lower().endswith((".png", ".jpg", ".jpeg"))]
            files.sort(key=os.path.getmtime)
            for p in files[-40:]:
                try:
                    with open(p, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                h = shot_hash(data)
                if h in SEEN:
                    continue
                SEEN[h] = True
                print(f"new shot: {os.path.basename(p)}")
                post(url, token, data, os.path.basename(p))
        except Exception as exc:
            print(f"  watch error: {exc}")
        time.sleep(interval)


def adb_loop(url, token, interval):
    print(f"piping adb screencap every {interval}s -> {url}")
    while True:
        try:
            p = subprocess.run(["adb", "exec-out", "screencap", "-p"],
                               capture_output=True, timeout=20)
            if p.returncode != 0 or not p.stdout:
                print(f"  adb error rc={p.returncode} {p.stderr[:120]!r}")
            else:
                data = p.stdout
                h = shot_hash(data)
                if h not in SEEN:
                    SEEN[h] = True
                    post(url, token, data)
        except FileNotFoundError:
            sys.exit("adb not found in PATH")
        except subprocess.TimeoutExpired:
            print("  adb timeout")
        time.sleep(interval)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--url", default="https://mcgg.luizz.my.id")
    ap.add_argument("--dir", default=None, help="screenshot folder")
    ap.add_argument("--once", default=None, help="upload one file and exit")
    ap.add_argument("--adb", action="store_true", help="pipe adb screencap instead")
    ap.add_argument("--interval", type=float, default=3.0)
    args = ap.parse_args()
    url = args.url.rstrip("/")

    if args.once:
        with open(args.once, "rb") as fh:
            post(url, args.token, fh.read(), os.path.basename(args.once))
        return

    if args.adb:
        adb_loop(url, args.token, args.interval)
        return

    folder = resolve_dir(args.dir)
    if not folder:
        print("no screenshot folder found. pass --dir, or --adb, or --once FILE")
        print("searched:", ", ".join(DEFAULT_DIRS))
        sys.exit(1)
    watch(url, args.token, folder, args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nstopped")
