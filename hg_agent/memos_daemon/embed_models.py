"""The multilingual search model: which files, how they get onto the phone, and what its scores mean.

multilingual-e5-small reads Telugu and English, and finds a note in one from a question in the
other. Used as it comes it made this app worse: it scores nearly every pair of notes above 0.7, so
every cut-off here (0.45 to link two notes, 0.20 for Ask) let everything through, and a Telugu
question sat closer to any Telugu note than to the English note that answers it.

Both come from one thing: every text shares a large offset that says "this is a note" or "this is
Telugu", not what it is about. Measured once on neutral sentences (tools/calibrate_embed.py) and
taken away, unrelated notes score about 0, as they did with MiniLM, and the two languages line up.
On evalkit/notebook.json the right note is in the first five for 98% of questions (MiniLM: 56%).

The tokenizer knows 100 languages and takes 300 MB; pieces in scripts these notes don't use are
dropped, which changes nothing for the ones they do, and brings it to about 110 MB.
"""
import hashlib
import json
import os
import re
import urllib.request

from .logging_setup import log

E5 = "multilingual-e5-small"
MODELS = {E5: {
    "repo": "Xenova/multilingual-e5-small", "rev": "761b726dd34fb83930e26aab4e9ac3899aa1fa78", "mb": 135,
    # what is on the server, what it is called here, and exactly what it must be
    "files": (("onnx/model_quantized.onnx", "model.onnx", "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193"),
              ("tokenizer.json", "tokenizer.full.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39")),
    "torch": "intfloat/multilingual-e5-small",
}}
CENTRES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "embed_centres.json")
_TELUGU = re.compile("[\u0c00-\u0c7f]")
_LETTER = re.compile("[^\\W\\d_]|[\u0c00-\u0c7f]")


def canonical(name: str) -> str:
    """The name this app uses: "intfloat/multilingual-e5-small" (the old docs) is the same model."""
    short = (name or "").strip().rstrip("/").split("/")[-1].lower()
    return short if short in MODELS else (name or "").strip()


def ready(name: str, folder: str) -> bool:
    """All there, trimmed tokenizer included, so it loads without the network."""
    return name in MODELS and all(os.path.exists(os.path.join(folder, f)) for f in ("model.onnx", "tokenizer.json", "pieces.json"))


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(name: str, folder: str, opener=urllib.request.urlopen, stop=lambda: False) -> None:
    """Download what is missing, check it is exactly the files this was measured with, and trim the
    tokenizer. A broken-off download goes on from where it stopped. Raises when it can't."""
    m = MODELS[name]
    os.makedirs(folder, exist_ok=True)
    for remote, local, sha in m["files"]:
        dst = os.path.join(folder, local)
        if os.path.exists(dst) or (local == "tokenizer.full.json" and os.path.exists(os.path.join(folder, "pieces.json"))):
            continue
        part = dst + ".part"
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have and _sha(part) == sha:             # all of it came, and then something stopped
            os.replace(part, dst)
            continue
        req = urllib.request.Request(f"https://huggingface.co/{m['repo']}/resolve/{m['rev']}/{remote}",
                                     headers={"Range": f"bytes={have}-"} if have else {})
        with opener(req, timeout=60) as r, open(part, "ab" if have and getattr(r, "status", 200) == 206 else "wb") as f:
            while b := r.read(1 << 18):
                f.write(b)
                if stop():
                    raise RuntimeError("stopped")
        got = _sha(part)
        if got != sha:
            os.remove(part)
            raise RuntimeError(f"{remote} is not the expected file (sha256 {got[:12]}…)")
        os.replace(part, dst)
    if not ready(name, folder):
        trim_tokenizer(folder)


def _used(c: str) -> bool:
    """Latin, the Indian scripts, punctuation, symbols and emoji."""
    o = ord(c)
    return o < 0x100 or 0x900 <= o < 0xE00 or 0x2000 <= o < 0x2C00 or 0xFE00 <= o < 0xFE10 or o >= 0x1F000


def trim_tokenizer(folder: str) -> None:
    """tokenizer.full.json → tokenizer.json with only the pieces that can match these scripts, and
    pieces.json, the model's own number for each. The splitting of such text is unchanged: a dropped
    piece holds a character the text doesn't."""
    full = os.path.join(folder, "tokenizer.full.json")
    with open(full, encoding="utf-8") as f:
        t = json.load(f)
    vocab = t["model"]["vocab"]
    keep = [i for i, (piece, _) in enumerate(vocab) if i < 4 or all(map(_used, piece))]     # 0-3: <s> <pad> </s> <unk>
    t["model"]["vocab"] = [vocab[i] for i in keep]
    t["added_tokens"] = [a for a in t["added_tokens"] if a["id"] < 4]
    for name, obj in (("tokenizer.json", t), ("pieces.json", keep)):
        tmp = os.path.join(folder, name + ".part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, os.path.join(folder, name))
    os.remove(full)


def telugu_share(text: str) -> float:
    n = len(_LETTER.findall(text or ""))
    return len(_TELUGU.findall(text or "")) / n if n else 0.0


class Centres:
    """The shared offsets of one model, for questions and for notes, in English and in Telugu."""
    def __init__(self, d: dict):
        import numpy as np
        self.version = d["version"]
        self._full = {k: d[k]["telugu_share"] for k in ("query", "passage")}
        self._c = {k: {lang: np.asarray(d[k][lang], dtype=np.float32) for lang in ("en", "te")} for k in ("query", "passage")}

    @staticmethod
    def of(name: str):
        try:
            with open(CENTRES, encoding="utf-8") as f:
                return Centres(json.load(f)[name])
        except (OSError, KeyError):
            return None

    def apply(self, vec, text: str, kind: str):
        """`vec` with the offset of its language and kind taken away, unit length again. A text in
        both languages gets a share of each."""
        import numpy as np
        kind = "query" if kind == "query" else "passage"
        te = min(1.0, telugu_share(text) / self._full[kind])
        v = np.asarray(vec, dtype=np.float32) - (1 - te) * self._c[kind]["en"] - te * self._c[kind]["te"]
        n = float(np.linalg.norm(v))
        if n < 1e-6:
            log.debug("embeddings: a text with nothing of its own")
            return np.asarray(vec, dtype=np.float32)
        return v / n


_TAGS = ("home bank travel family work health shopping reading repair school money music garden food office friends "
         "weather exam temple ideas").split()


def _as_note(i: int, all_: list) -> str:
    """Sentence i laid out as a note is indexed: title, tags, then two sentences."""
    return "\n".join((" ".join(all_[i].rstrip(".").split()[:4]), f"{_TAGS[i % 20]} {_TAGS[(i * 7 + 3) % 20]}",
                      f"{all_[i]} {all_[(i + 17) % len(all_)]}"))


def offsets(encode, data: dict, version: str) -> dict:
    """What Centres takes away, measured for one model: the average of everyday sentences that are the
    same in English and Telugu (tools/calibration.json), as notes and as questions."""
    import numpy as np
    out = {"version": version}
    for kind, key in (("passage", "notes"), ("query", "questions")):
        texts = {lang: [p[n] for p in data[key]] for n, lang in enumerate(("en", "te"))}
        if kind == "passage":
            texts = {lang: [_as_note(i, t) for i in range(len(t))] for lang, t in texts.items()}
        out[kind] = {"telugu_share": round(float(np.mean([telugu_share(t) for t in texts["te"]])), 3),
                     **{lang: [round(float(x), 5) for x in np.mean([encode(t, kind=kind) for t in ts], axis=0)]
                        for lang, ts in texts.items()}}
    return out
