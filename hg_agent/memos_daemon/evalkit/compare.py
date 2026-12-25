"""hg_agent compare-search: the agent's search model beside Medha's, on this phone.

Both read the same made-up notes (notebook.json and golden.json, English and Telugu; none of
yours) and answer the same questions and drafts. It changes nothing: no index, no setting.

Fair to both. The agent's model comes with offsets measured for it, Medha's doesn't, so they
are measured here in the same way and Medha's is judged by whichever of the two does better.
And no score is compared between models, only what each puts first: 0.4 from one means nothing
to the other.

What decides is where the right note lands, question by question. A difference counts only when
it is larger than chance would make it, and a model that is worse in one language doesn't win.
"""
import argparse
import json
import math
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CALIBRATION = HERE.parents[1] / "tools" / "calibration.json"
MISTAKES = 0.05                     # "before it is wrong this often": one text in twenty
GROUPS = (("English", "en"), ("Telugu", "te"), ("across languages", "across"))


class Stopped(Exception):
    pass


class Side:
    """One model: reads texts once, remembers them, and knows how long it took."""
    def __init__(self, emb, name: str):
        self.emb, self.name, self.offsets = emb, name, None
        self._raw, self.ms = {}, {"query": [], "passage": []}

    def encode(self, text: str, kind: str = "passage"):
        import numpy as np
        k = (kind, text)
        if k not in self._raw:
            t = time.perf_counter()
            v = self.emb.encode(text, kind=kind)
            if v is None:
                raise Stopped(f"{self.name} stopped answering after {len(self._raw)} texts")
            self.ms[kind].append((time.perf_counter() - t) * 1000)
            self._raw[k] = np.asarray(v, dtype=np.float32)
        return self._raw[k]

    def vec(self, text: str, kind: str = "passage"):
        v = self.encode(text, kind)
        return v if self.offsets is None else self.offsets.apply(v, text, kind)


def as_indexed(n: dict) -> str:
    """A note as the agent embeds it (qs_client._embed_text)."""
    from ..qs_client import QuicksilverClient
    return QuicksilverClient._embed_text(n.get("title", ""), n.get("tags") or [], n.get("summary", ""), n["body"])


def tasks(suites: list, drafts: list) -> list:
    """[{text, right: set of note indexes, group, what, notes: which corpus}]; right is empty where
    there is nothing to find. Questions that lean on an earlier one are left out: alone they mean nothing."""
    out = []
    for c, s in enumerate(suites):
        at = {n["id"]: i for i, n in enumerate(s["notes"])}
        for q in s["questions"]:
            if q["kind"] in ("answer", "abstain"):
                out.append({"text": q["q"], "right": {at[i] for i in q["expect"]} if q["kind"] == "answer" else set(),
                            "group": "across" if "→" in q["lang"] else q["lang"], "what": "question", "notes": c})
    title = {n["title"]: i for i, n in enumerate(suites[0]["notes"])}
    from ..embed_models import telugu_share
    for d in drafts:
        right = {title[t] for t in d["notes"]}
        te = telugu_share(d["text"]) > 0.5
        same = any((telugu_share(suites[0]["notes"][i]["body"]) > 0.5) == te for i in right)
        out.append({"text": d["text"], "right": right, "what": "draft", "notes": 0,
                    "group": ("te" if te else "en") if same or not right else "across"})
    return out


def look(side: Side, suites: list, todo: list) -> list:
    """For each task: where the right note lands (1 = first; None: nothing to find) and how sure the first one is."""
    import numpy as np
    notes = [np.stack([side.vec(as_indexed(n)) for n in s["notes"]]) for s in suites]
    out = []
    for t in todo:
        s = notes[t["notes"]] @ side.vec(t["text"], "query")
        order = np.argsort(-s, kind="stable")
        rank = next(i for i, n in enumerate(order, 1) if int(n) in t["right"]) if t["right"] else None
        out.append({"rank": rank, "top": round(float(s[order[0]]), 4)})
    return out


def before_mistakes(todo: list, seen: list, what: str) -> int:
    """How many right notes it shows, surest first, before it has been wrong MISTAKES of the time.
    Wrong is another note, or any note where there is none: this is what a cut-off can make of it."""
    rows = sorted(((r["top"], r["rank"] == 1) for t, r in zip(todo, seen) if t["what"] == what), key=lambda x: (-x[0], x[1]))
    allowed, right, wrong = max(1, round(MISTAKES * len(rows))), 0, 0
    for _, ok in rows:
        if ok:
            right += 1
        elif (wrong := wrong + 1) > allowed:
            break
    return right


def card(todo: list, seen: list, side: Side) -> dict:
    ranks = lambda **w: [r["rank"] for t, r in zip(todo, seen) if t["right"] and all(t[k] == v for k, v in w.items())]
    share = lambda rs, n: (sum(r <= n for r in rs), len(rs))
    c = {what: {"first": share(ranks(what=what), 1), "five": share(ranks(what=what), 5), "sure": before_mistakes(todo, seen, what)}
         for what in ("question", "draft")}
    c["groups"] = {g: share(ranks(group=g), 1) for _, g in GROUPS}
    c["ms"] = {k: round(statistics.median(v), 1) for k, v in side.ms.items() if v}
    return c


def verdict(todo: list, mine: list, theirs: list) -> dict:
    """Pairs: where does Medha's put the right note higher, where lower? Further down than tenth is the same as lost."""
    pairs = [(t["group"], min(a["rank"], 11), min(b["rank"], 11)) for t, a, b in zip(todo, mine, theirs) if t["right"]]
    count = lambda ps: (sum(b < a for _, a, b in ps), sum(b > a for _, a, b in ps))
    better, worse = count(pairs)
    clear = abs(better - worse) > 2 * math.sqrt(better + worse)          # about 1 in 20 by chance alone
    lost = [name for name, g in GROUPS if (lambda w, l: l - w >= 3)(*count([p for p in pairs if p[0] == g]))]
    sure = {w: (before_mistakes(todo, mine, w), before_mistakes(todo, theirs, w)) for w in ("question", "draft")}
    lost += [f"being sure about a {w}" for w, (a, b) in sure.items() if a - b >= 4]
    who = "medha" if clear and better > worse and not lost else "agent" if clear and worse > better else "neither"
    return {"better": better, "worse": worse, "of": len(pairs), "lost": lost, "wins": who}


def words(v: dict) -> str:
    d = f"Of {v['of']} texts, Medha's put the right note higher {v['better']} times and lower {v['worse']} times"
    if v["wins"] == "medha":
        return (f"{d}: Medha's is clearly better here. Nothing has been switched. Its own cut-offs must be set from the "
                "file below first, or Ask and the older note beside a draft would get worse, not better.")
    if v["wins"] == "agent":
        return f"{d}: the agent's is clearly better here. Keep it."
    if v["lost"] and v["better"] > v["worse"]:
        return f"{d}, but it is worse at: {', '.join(v['lost'])}. Keep the agent's."
    return f"{d}: too close to call. Keep the agent's; it works without Medha."


def table(a: dict, b: dict) -> str:
    of = lambda p: f"{p[0]}/{p[1]}"           # 50 columns: a phone held upright
    rows = [("", "agent's", "Medha's")]
    for what, name in (("question", "Questions"), ("draft", "Drafts")):
        rows += [(f"{name}: right one first", of(a[what]["first"]), of(b[what]["first"])),
                 ("  in the first five", of(a[what]["five"]), of(b[what]["five"])),
                 ("  before 1 in 20 is wrong", str(a[what]["sure"]), str(b[what]["sure"]))]
    rows += [(f"First, {name}", of(a["groups"][g]), of(b["groups"][g])) for name, g in GROUPS]
    rows += [("A question takes", f"{a['ms']['query']} ms", f"{b['ms']['query']} ms"), ("A note takes", f"{a['ms']['passage']} ms", f"{b['ms']['passage']} ms")]
    return "\n".join(f"{x:<30}{y:>10}{z:>10}" for x, y, z in rows)


def compare(agent, medha, suites: list, drafts: list, calibration: dict, say=print) -> dict:
    from ..embed_models import Centres, offsets
    todo = tasks(suites, drafts)
    mine, theirs = Side(agent, "The agent's model"), Side(medha, "Medha")
    say(f"The agent's model reads {sum(len(s['notes']) for s in suites)} notes and {len(todo)} questions and drafts …")
    a = look(mine, suites, todo)
    say("Medha's model reads the same …")
    plain = look(theirs, suites, todo)
    say("… and once more with its own offsets measured …")
    off = offsets(theirs.encode, calibration, "p1")
    theirs.offsets = Centres(off)
    tuned = look(theirs, suites, todo)
    found = lambda seen: sum(1 / r["rank"] for r in seen if r["rank"])
    use = found(tuned) >= found(plain)
    b = tuned if use else plain
    return {"agent": agent.tag, "medha": medha.tag, "dim": medha.dim, "calibrated": use, "date": time.strftime("%Y-%m-%d %H:%M"),
            "cards": {"agent": card(todo, a, mine), "medha": card(todo, b, theirs)}, "verdict": verdict(todo, a, b),
            "each": [{"text": t["text"], "what": t["what"], "group": t["group"], "agent": x, "medha": y, "medha_plain": z}
                     for t, x, y, z in zip(todo, a, b, plain)], "offsets": off}


def why_not(medha) -> str:
    w = medha.why or "Medha didn't answer"
    if "no embedding model" in w:
        return "Medha has no search model yet. In Medha: Settings, Meaning search, Download (Medha 0.35.0 or newer)."
    if "not reachable" in w:
        return f"{w}. Is Medha started?"
    return w


def run(cfg: dict, out: str = "", say=print) -> int:
    from ..embeddings import MedhaEmbedder, local_embedder
    medha = MedhaEmbedder(cfg.get("medha_url", ""), cfg.get("medha_token", ""), timeout=90)       # the first text also loads the model
    medha.on_miss = ""
    if not medha.available():
        say(why_not(medha)); return 2
    agent = local_embedder(cfg)
    if not agent.available():
        say("The agent's own model isn't available, so there is nothing to compare with."); return 2
    load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
    try:
        r = compare(agent, medha, [load(HERE / "notebook.json"), load(HERE / "golden.json")], load(HERE / "drafts.json")["drafts"], load(CALIBRATION), say)
    except Stopped as e:
        say(f"{e}. Nothing was decided; look at Medha and run it again."); return 2
    say(f"\nagent's: {r['agent']}\nMedha's: {r['medha']}{'' if r['calibrated'] else ' (as it comes; its offsets did not help)'}\n")
    say(table(r["cards"]["agent"], r["cards"]["medha"]))
    say("\n" + words(r["verdict"]))
    if out:
        Path(out).write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        say(f"\nThe details are in {out}. They hold test notes only, none of yours.")
    return 0


def main(argv=None) -> int:
    from ..config import CONFIG_PATH, load_config
    ap = argparse.ArgumentParser(prog="evalkit.compare", description=__doc__.split("\n\n")[0])
    ap.add_argument("--config"); ap.add_argument("--out", default=str(CONFIG_PATH.parent / "compare-search.json"))
    a = ap.parse_args(argv)
    return run(load_config(a.config), a.out)


if __name__ == "__main__":
    sys.exit(main())
