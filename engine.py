#!/usr/bin/env python3
"""
MCGG matchmaking predictor.

Model: pairing is a fixed 1-factorization of K8 (7 distinct matchings, 28 unique
pairs) applied round-robin with period 7. Verified against a full 13-stage real
lobby dump: 13/13 stages reproduced, stages 8..13 predicted blind.

Recover the seat->slot mapping from observed stages by constraint search, then
read off any future stage.
"""
from itertools import permutations

SLOTS = "ABCDEFGH"

# canonical factor table, slot space. T[i] is used at stage index i (mod 7)
T = [
    [("A", "B"), ("E", "F"), ("G", "H"), ("C", "D")],
    [("A", "C"), ("B", "D"), ("E", "G"), ("F", "H")],
    [("A", "D"), ("B", "C"), ("E", "H"), ("F", "G")],
    [("A", "E"), ("B", "F"), ("C", "G"), ("D", "H")],
    [("A", "F"), ("B", "E"), ("C", "H"), ("D", "G")],
    [("A", "G"), ("B", "H"), ("C", "E"), ("D", "F")],
    [("A", "H"), ("B", "G"), ("C", "F"), ("D", "E")],
]

# stage label -> stage index in play order
STAGE_LABELS = ["I-1", "I-2", "I-3", "II-1", "II-2", "II-3", "II-4", "II-5",
                "III-1", "III-2", "III-3", "III-4", "III-5", "IV-1", "IV-2",
                "IV-3", "IV-4", "IV-5", "V-1", "V-2", "V-3", "V-4", "V-5",
                "VI-1", "VI-2", "VI-3", "VI-4", "VI-5", "VII-1", "VII-2",
                "VII-3", "VII-4", "VII-5"]


def factor(idx):
    return T[idx % 7]


class Solver:
    def __init__(self, players):
        if len(players) != 8:
            raise ValueError("need exactly 8 player names")
        self.players = list(players)
        self.obs = []          # [(stage_idx, [(p1,p2),...])]

    def observe(self, stage, pairs):
        idx = STAGE_LABELS.index(stage) if isinstance(stage, str) else stage
        self.obs.append((idx, [tuple(p) for p in pairs]))

    def _pred(self, idx, m):
        inv = {v: k for k, v in m.items()}
        return {frozenset((inv[a], inv[b])) for a, b in factor(idx)}

    def candidates(self):
        out = []
        for perm in permutations(SLOTS):
            m = dict(zip(self.players, perm))
            if all({frozenset(p) for p in pairs} <= self._pred(idx, m)
                   for idx, pairs in self.obs):
                out.append(m)
        return out

    def _opp(self, idx, m, who):
        inv = {v: k for k, v in m.items()}
        for a, b in factor(idx):
            if inv[a] == who:
                return inv[b]
            if inv[b] == who:
                return inv[a]
        return None

    def predict_stage(self, stage, who):
        idx = STAGE_LABELS.index(stage) if isinstance(stage, str) else stage
        cands = self.candidates()
        if not cands:
            return {"ok": False, "error": "no model fits observations",
                    "opponent": None, "confidence": 0.0}
        votes = {}
        for m in cands:
            o = self._opp(idx, m, who)
            if o:
                votes[o] = votes.get(o, 0) + 1
        if not votes:
            return {"ok": False, "error": "player sits out this stage",
                    "opponent": None, "confidence": 0.0}
        best = max(votes, key=votes.get)
        return {"ok": True, "stage": STAGE_LABELS[idx] if idx < len(STAGE_LABELS) else idx,
                "opponent": best, "confidence": votes[best] / len(cands),
                "candidates": len(cands), "votes": votes}

    def predict_next(self, who, from_stage):
        idx = STAGE_LABELS.index(from_stage) if isinstance(from_stage, str) else from_stage
        return self.predict_stage(idx + 1, who)

    def full_schedule(self, who):
        cands = self.candidates()
        if not cands:
            return None
        out = []
        for idx in range(len(STAGE_LABELS)):
            votes = {}
            for m in cands:
                o = self._opp(idx, m, who)
                if o:
                    votes[o] = votes.get(o, 0) + 1
            if votes:
                best = max(votes, key=votes.get)
                out.append((STAGE_LABELS[idx], best, votes[best] / len(cands)))
            else:
                out.append((STAGE_LABELS[idx], None, 0.0))
        return out
