#!/usr/bin/env python3
"""MCGG live predictor - receives screenshots from your phone, runs OCR, replies with next opponent.

POST /shot   multipart image  + form: token, players(json), stage(int)
             -> runs OCR to find the opponent name on the result screen
POST /pair   form: token, stage(int), pairs("A-B,C-D")   manual override
GET  /state  ?token=
GET  /       the tracking console (mobile friendly)

Sessions are keyed by token so several devices can run at once.
"""
import io
import json
import os
import re
import threading
import time
from itertools import permutations

from flask import Flask, jsonify, request, send_from_directory

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = Flask(__name__)

SLOTS = "ABCDEFGH"
T = [
    [("A", "B"), ("E", "F"), ("G", "H"), ("C", "D")],
    [("A", "C"), ("B", "D"), ("E", "G"), ("F", "H")],
    [("A", "D"), ("B", "C"), ("E", "H"), ("F", "G")],
    [("A", "E"), ("B", "F"), ("C", "G"), ("D", "H")],
    [("A", "F"), ("B", "E"), ("C", "H"), ("D", "G")],
    [("A", "G"), ("B", "H"), ("C", "E"), ("D", "F")],
    [("A", "H"), ("B", "G"), ("C", "F"), ("D", "E")],
]
LABELS = ["I-1", "I-2", "I-3", "II-1", "II-2", "II-3", "II-4", "II-5",
          "III-1", "III-2", "III-3", "III-4", "III-5", "IV-1", "IV-2",
          "IV-3", "IV-4", "IV-5", "V-1", "V-2", "V-3", "V-4", "V-5",
          "VI-1", "VI-2", "VI-3", "VI-4", "VI-5", "VII-1", "VII-2",
          "VII-3", "VII-4", "VII-5"]

ALL_PERMS = list(permutations(SLOTS))

_lock = threading.Lock()
_sessions = {}
_CACHE = {}

# how many observations before the answer is forced; measured on real dump
TARGET_OBS = 6


def _factor(idx):
    return T[idx % 7]


def _candidates(players, obs):
    """obs: {stage_idx: opponent_name} - my own opponent only."""
    res = []
    for perm in ALL_PERMS:
        m = dict(zip(players, perm))
        inv = {v: k for k, v in m.items()}
        ok = True
        for idx_s, opp in obs.items():
            got = None
            for a, b in _factor(idx_s):
                if inv[a] == players[0]:
                    got = inv[b]
                elif inv[b] == players[0]:
                    got = inv[a]
            if got != opp:
                ok = False
                break
        if ok:
            res.append(m)
    return res


def _predict(players, obs, idx):
    """Opponent vote distribution at stage idx."""
    cands = _candidates(players, obs)
    if not cands:
        return None, 0, {}
    votes = {}
    for m in cands:
        inv = {v: k for k, v in m.items()}
        for a, b in _factor(idx):
            if inv[a] == players[0]:
                votes[inv[b]] = votes.get(inv[b], 0) + 1
            elif inv[b] == players[0]:
                votes[inv[a]] = votes.get(inv[a], 0) + 1
    if not votes:
        return None, len(cands), {}
    top = max(votes, key=votes.get)
    return top, len(cands), votes


def _session(token):
    s = _sessions.get(token)
    if s is None:
        s = {"players": [], "me": "", "obs": {}, "created": time.time(),
             "last_ocr": None, "last_raw": ""}
        _sessions[token] = s
    return s


def _norm(x):
    return re.sub(r"[^a-z0-9]", "", x.lower())


def _ocr_rows(img_bytes, wanted):
    """OCR the result screen and return token boxes grouped into visual rows.

    Result screens list several players at once, so "name appears in image" is not
    the same as "name is my opponent". Geometry is what disambiguates: we return the
    rows and let the caller match my own name against its neighbour.
    """
    import pytesseract
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    w, h = img.size
    crop = img.crop((0, int(h * 0.10), w, int(h * 0.96)))
    g = ImageOps.autocontrast(ImageOps.grayscale(crop))
    if max(g.size) < 1600:
        sc = 1600 / max(g.size)
        g = g.resize((int(g.width * sc), int(g.height * sc)))

    d = pytesseract.image_to_data(g, config="--psm 6",
                                  output_type=pytesseract.Output.DICT)

    # group words into lines by (block, par, line) then by y proximity
    lines = {}
    for i, txt in enumerate(d["text"]):
        t = txt.strip()
        if not t:
            continue
        try:
            conf = int(float(d["conf"][i]))
        except (ValueError, TypeError):
            conf = 0
        if conf < 25:
            continue
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        lines.setdefault(key, []).append(
            {"t": t, "x": d["left"][i], "y": d["top"][i],
             "w": d["width"][i], "h": d["height"][i], "conf": conf})

    rows = []
    for key, words in lines.items():
        words.sort(key=lambda x: x["x"])
        rows.append({"y": min(x["y"] for x in words),
                     "h": max(x["h"] for x in words),
                     "text": " ".join(x["t"] for x in words),
                     "words": words})
    rows.sort(key=lambda r: r["y"])

    # fuzzy match wanted names inside each row, keep x position
    hits = []
    for ri, row in enumerate(rows):
        blob = _norm(row["text"])
        for name in wanted:
            k = _norm(name)
            if not k:
                continue
            if k in blob:
                # x of the token that carries the name, else row start
                xs = [wd["x"] for wd in row["words"] if k in _norm(wd["t"])]
                hits.append({"name": name, "row": ri,
                             "x": xs[0] if xs else row["words"][0]["x"],
                             "y": row["y"]})
    return rows, hits, " | ".join(r["text"] for r in rows)[:400]


def _pick_opponent(hits, my_name, others, guess, votes):
    """Choose the opponent from OCR hits.

    Priority:
      1. row-neighbour of my own name (result screens pair players on one row)
      2. the single unambiguous hit
      3. the hit the model predicts
    Returns (choice, reason).
    """
    if not hits:
        return None, "no names recognised"

    mine = [h for h in hits if h["name"] == my_name]
    found_others = [h for h in hits if h["name"] != my_name]

    if mine:
        my = mine[0]
        same_row = [h for h in found_others if h["row"] == my["row"]]
        if same_row:
            # nearest horizontally
            same_row.sort(key=lambda h: abs(h["x"] - my["x"]))
            return same_row[0]["name"], "same row as me"
        # adjacent row, small vertical gap
        close = [h for h in found_others if abs(h["row"] - my["row"]) <= 1]
        if len(close) == 1:
            return close[0]["name"], "row next to mine"

    names = [h["name"] for h in found_others]
    uniq = list(dict.fromkeys(names))
    if len(uniq) == 1:
        return uniq[0], "only one other name"
    if guess and guess in uniq:
        return guess, "model-expected"
    if votes:
        ranked = [n for n in uniq if votes.get(n)]
        if ranked:
            top = max(ranked, key=lambda n: votes[n])
            return top, "highest model vote"
    return None, f"ambiguous: {uniq}"


def _state_payload(token):
    s = _session(token)
    me = s["me"] or (s["players"][0] if s["players"] else "")
    players = s["players"]
    obs = {int(k): v for k, v in s["obs"].items()}

    next_idx = max(obs) + 1 if obs else 0
    out = {"me": me, "players": players, "obs": {LABELS[k]: v for k, v in sorted(obs.items())},
           "target_obs": TARGET_OBS, "obs_count": len(obs)}
    if not players:
        out["ready"] = False
        out["hint"] = "set the 8 player names first"
        return out

    out["ready"] = True
    if next_idx < len(LABELS):
        name, nmodels, votes = _predict(players, obs, next_idx)
        if name:
            conf = votes[name] / nmodels
            out["next"] = {"stage": LABELS[next_idx], "opponent": name,
                           "confidence": round(conf, 4), "models": nmodels,
                           "votes": votes}
            out["certain"] = conf >= 0.999
        else:
            out["next"] = None
            out["error"] = ("no model fits the observations" if nmodels == 0
                            else "you sit out the next stage")

    sched = []
    for i in range(len(LABELS)):
        nm, nmodels, votes = _predict(players, obs, i)
        if nm:
            sched.append([LABELS[i], nm, round(votes[nm] / nmodels, 3)])
        else:
            sched.append([LABELS[i], None, 0.0])
    out["schedule"] = sched
    return out


@app.after_request
def _no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
def index():
    return send_from_directory(BASE, "index.html")


@app.get("/tracker")
def tracker():
    return send_from_directory(BASE, "tracker.html")


@app.post("/api/session")
def api_session():
    data = request.get_json(silent=True) or {}
    token = str(data.get("token") or "").strip()
    players = [str(p).strip() for p in (data.get("players") or []) if str(p).strip()]
    if not token:
        return jsonify({"ok": False, "error": "token required"}), 400
    if players and len(players) != 8:
        return jsonify({"ok": False, "error": "need exactly 8 players"}), 400
    with _lock:
        s = _session(token)
        if players:
            s["players"] = players
            s["me"] = players[0]
            s["obs"] = {}
        payload = _state_payload(token)
    return jsonify({"ok": True, "state": payload})


@app.get("/api/state")
def api_state():
    token = (request.args.get("token") or "").strip()
    if not token:
        return jsonify({"ok": False, "error": "token required"}), 400
    with _lock:
        return jsonify({"ok": True, "state": _state_payload(token)})


@app.post("/api/pair")
def api_pair():
    token = (request.args.get("token") or request.form.get("token") or "").strip()
    if not token:
        return jsonify({"ok": False, "error": "token required"}), 400
    raw = request.form.get("pairs") or ""
    try:
        stage = int(request.args.get("stage") or request.form.get("stage") or -1)
    except ValueError:
        stage = -1
    with _lock:
        s = _session(token)
        if not s["players"]:
            return jsonify({"ok": False, "error": "set players first"}), 400
        if stage < 0:
            stage = max((int(k) for k in s["obs"]), default=-1) + 1
        names = s["players"]
        pairs = []
        for chunk in re.split(r"[;,]", raw):
            chunk = chunk.strip()
            if not chunk:
                continue
            for sep in ("-", "vs", "VS", "|"):
                if sep in chunk:
                    a, b = [x.strip() for x in chunk.split(sep, 1)]
                    if a in names and b in names and a != b:
                        pairs.append((a, b))
                    break
        mine = None
        for a, b in pairs:
            if a == names[0]:
                mine = b
            elif b == names[0]:
                mine = a
        if mine is None:
            return jsonify({"ok": False, "error": "no pair contains you"}), 400
        s["obs"][str(stage)] = mine
        payload = _state_payload(token)
    return jsonify({"ok": True, "recorded": {"stage": LABELS[stage], "opponent": mine}, "state": payload})


@app.post("/api/shot")
def api_shot():
    token = (request.args.get("token") or request.form.get("token") or "").strip()
    if not token:
        return jsonify({"ok": False, "error": "token required"}), 400
    f = request.files.get("image")
    if f is None:
        return jsonify({"ok": False, "error": "image required"}), 400
    img = f.read()
    if not img:
        return jsonify({"ok": False, "error": "empty image"}), 400

    with _lock:
        s = _session(token)
        players = list(s["players"])
        if not players:
            return jsonify({"ok": False, "error": "set players first"}), 400
        stage = max((int(k) for k in s["obs"]), default=-1) + 1
        if stage >= len(LABELS):
            return jsonify({"ok": False, "error": "match complete"}), 400
        me = players[0]
        others = players[1:]

    try:
        rows, hits, raw = _ocr_rows(img, players)
    except Exception as exc:
        return jsonify({"ok": False, "error": f"ocr failed: {exc}"}), 500

    with _lock:
        s = _session(token)
        s["last_raw"] = raw
        obs = {int(k): v for k, v in s["obs"].items()}
        guess, nmodels, votes = _predict(players, obs, stage)

        # auto-commit only when the read is trustworthy
        choice, reason = _pick_opponent(hits, me, others, guess, votes)
        auto = reason in ("same row as me", "row next to mine", "only one other name")
        if choice and auto:
            s["obs"][str(stage)] = choice
        elif choice and guess and choice == guess and votes.get(choice):
            s["obs"][str(stage)] = choice
            auto = True
            reason = (reason or "") + " + model-expected"

        recorded_opp = s["obs"].get(str(stage)) if auto else None
        s["last_ocr"] = {"stage": LABELS[stage], "reason": reason,
                         "choice": choice, "auto": auto}
        payload = _state_payload(token)

    candidates = list(dict.fromkeys(h["name"] for h in hits if h["name"] != me))
    return jsonify({"ok": True,
                    "ocr": {"rows": [r["text"] for r in rows][:14],
                            "found": [h["name"] for h in hits],
                            "stage": LABELS[stage], "reason": reason,
                            "raw_head": raw[:200]},
                    "candidates": candidates,
                    "recorded": ({"stage": LABELS[stage], "opponent": recorded_opp}
                                 if recorded_opp else None),
                    "needs_pick": None if auto else stage,
                    "state": payload})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8095, debug=False)
