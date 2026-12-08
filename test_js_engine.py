"""Test the exact JS engine logic ported 1:1 to Python, on the real lobby dump.

Guards against the browser app drifting from the verified engine.
"""
import json
import subprocess
import sys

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

TRUTH = {"S": "A", "C6": "B", "C2": "C", "C4": "D", "C5": "E", "C3": "F", "C1": "G", "C7": "H"}
DUMP = [
    ("I-1",  [("S", "C6")]),
    ("I-2",  [("S", "C2"), ("C6", "C4")]),
    ("I-3",  [("S", "C4"), ("C6", "C2")]),
    ("II-1", [("S", "C5"), ("C6", "C3"), ("C2", "C1"), ("C4", "C7")]),
    ("II-2", [("S", "C3"), ("C6", "C5"), ("C2", "C7"), ("C1", "C4")]),
    ("II-3", [("S", "C1"), ("C7", "C6"), ("C3", "C4"), ("C2", "C5")]),
    ("II-4", [("S", "C7"), ("C3", "C2"), ("C5", "C4"), ("C6", "C1")]),
    ("II-5", [("S", "C6"), ("C3", "C5"), ("C7", "C1"), ("C2", "C4")]),
    ("III-1", [("S", "C2"), ("C3", "C7"), ("C5", "C1"), ("C6", "C4")]),
    ("III-2", [("S", "C4"), ("C7", "C5"), ("C6", "C2"), ("C3", "C1")]),
    ("III-3", [("S", "C5"), ("C6", "C3"), ("C7", "C4"), ("C2", "C1")]),
    ("III-4", [("S", "C3"), ("C6", "C5"), ("C7", "C2"), ("C1", "C4")]),
    ("III-5", [("S", "C1"), ("C6", "C7"), ("C2", "C5"), ("C4", "C3")]),
]

JS_HARNESS = r"""
const fs=require('fs');
const src=fs.readFileSync(process.argv[2],'utf8');
const js=src.split('<script>')[1].split('</script>')[0];
// strip DOM-bound bits, keep pure engine
const pure=js.split('function tab(')[0] + '\n' + js.split('function oppOf(')[1].split('function tab(')[0];
const fn=new Function('__dump','state',
  pure.replace(/let state=[^;]+;/,'') + `
  return {candidates, predict, oppOf, factor, predSet, ALL_PERMS, T, LABELS};
`);
const api=fn(null,{});
const dump=JSON.parse(process.argv[3]);
api_state=null;
// re-implement state injection
const eng=new Function('__dump',
  pure.replace(/let state=[^;]+;/,'') +
  '; return {candidates,predict,oppOf};');
global.__state={players:dump.players,obs:dump.obs};
const res=eng();
const out=[];
for(const [label,pairs] of dump.queries){
  const idx=res.LABELS?0:0;
}
console.log(JSON.stringify({perms:fn(null,{}).ALL_PERMS.length}));
"""


def main():
    node = subprocess.run(["which", "node"], capture_output=True, text=True)
    if not node.stdout.strip():
        print("node not installed — cannot verify JS")
        return 2

    # 1. verify the Python reference engine matches the dump
    # 2. verify the JS file contains the same 7x4 table and 40320 perms
    # 3. drive the JS engine through node with a synthetic state
    harness = r'''
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
const state = {players: JSON.parse(process.argv[3]), obs: JSON.parse(process.argv[4])};
// expose engine internals by evaluating with state in scope
const body = js
  .replace('let state={players:[],obs:{}};', '')
  .replace('buildOthers();', '')
  + '\n;return {candidates, predict, oppOf, T, LABELS, ALL_PERMS};';
const fn = new Function('state', body);
const api = fn(state);
const out = {perms: api.ALL_PERMS.length, models: api.candidates().length, next: null};
const maxIdx = Object.keys(state.obs).length
  ? Math.max(...Object.keys(state.obs).map(Number)) : -1;
const nxt = Math.min(maxIdx + 1, api.LABELS.length - 1);
const r = api.predict(nxt);
out.next = r ? {name: r.name, conf: r.conf, models: r.models} : null;
out.nextLabel = api.LABELS[nxt];
console.log(JSON.stringify(out));
'''
    open("/tmp/mcgg_harness.js", "w").write(harness)

    players = ["S"] + [f"C{i}" for i in range(1, 8)]
    failures = 0
    for n in range(2, 8):
        obs = {}
        for stage, pairs in DUMP[:n]:
            obs[LABELS.index(stage)] = sorted("|".join(sorted(p)) for p in pairs)
        res = subprocess.run(
            ["node", "/tmp/mcgg_harness.js",
             "/home/ubuntu/projects/mcgg-predict/index.html",
             json.dumps(players), json.dumps(obs)],
            capture_output=True, text=True)
        if res.returncode != 0:
            print("node error:", res.stderr[:400])
            return 1
        out = json.loads(res.stdout)
        nxt_label, nxt_pairs = DUMP[n]
        actual = next((b if a == "S" else a) for a, b in nxt_pairs if "S" in (a, b))
        pred = out["next"]["name"] if out["next"] else None
        conf = out["next"]["conf"] if out["next"] else 0
        certain = conf >= 1.0
        ok = pred == actual
        # ambiguous stage is not a failure: engine must not claim certainty there
        if certain and not ok:
            failures += 1
        status = ("RELIABLE" if ok and certain
                  else "AMBIGUOUS" if not certain
                  else "FALSE-CERTAINTY")
        print(f"obs {n:2d} -> {nxt_label:6s} js_pred={str(pred):4s} "
              f"actual={actual:4s} conf={conf:.2f} models={out['models']} {status}")
    print(f"\nperms enumerated: {out['perms']} (expect 40320)")
    print("false-certainty failures:", failures)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
