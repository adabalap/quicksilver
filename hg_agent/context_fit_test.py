#!/usr/bin/env python3
"""Ask and Write always fit the model's context window.

20 Dec: 'Write a blog post from my notes on Fedora' failed: Medha said "The
prompt is 4329 tokens; this model accepts 4096" (HTTP 400,
context_length_exceeded) for the plan and again for the fallback, and the
request ended in an error. Causes: the agent didn't recognise that error
code as an overflow; the budget ignored what each section prompt adds; the
token estimate ran low; and the first note was kept whole however long.

Here a stand-in Medha counts tokens more harshly than the agent's estimate
and answers exactly as the real one does when a prompt is too long. Nothing
here loads a model.

    python context_fit_test.py
"""
import os, sys, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from memos_daemon.engine import GemmaEngine
from memos_daemon import medha_engine as me

LIMIT = 4096

def harsh_tokens(text: str) -> int:
    # Harsher than the agent's own estimate (it measures ~2.5 characters per
    # token for these shell notes): 2.2, so every estimate runs low, as it did
    # on 20 Dec. The fix must survive its own estimate being wrong.
    return int(len(text) / 2.2) + 1

class FakeMedha(GemmaEngine):
    """Rejects any prompt over LIMIT with Medha's real wording; otherwise answers."""
    def __init__(self):
        self._cfg = {}; self._max_context = LIMIT
        self.calls, self.rejected = [], 0
    def _generate(self, messages, prompt, cap=None):
        sys_text = messages[0]["content"][0]["text"]
        n = harsh_tokens(sys_text) + harsh_tokens(prompt)
        self.calls.append(n)
        if n > LIMIT:
            self.rejected += 1
            r = types.SimpleNamespace(status_code=400, text=(
                '{"error":"The prompt is %d tokens; this model accepts %d. Send fewer messages, or shorter ones.",'
                '"code":"context_length_exceeded"}' % (n, LIMIT)))
            r.json = lambda: {"error": f"The prompt is {n} tokens; this model accepts {LIMIT}.",
                              "code": "context_length_exceeded"}
            raise me._overflow(r)
        if "Plan the document" in prompt:
            return "TITLE: Fedora on the phone\n- Why Fedora\n- The proot setup\n- What broke\n- What I'd do again"
        if "Write the complete document" in prompt:
            return "# Fedora\n\nA whole post."
        return "A section about it, citing [1]."

FEDORA = ("sudo dnf install -y python3-pip git; proot-distro login fedora --user adabalap -- bash -lc "
          "'cd ~/sandbox && ./run.sh' # 2026-11-22T10:11:12Z  OPENBLAS_CORETYPE=ARMV8 ") * 40
notes = [{"id": f"n{i}", "title": f"Fedora log {i}", "text": FEDORA} for i in range(14)]

print("\n▸ Medha's 'too long' is recognised, with its numbers")
r = types.SimpleNamespace(status_code=400, text='{"error":"The prompt is 4329 tokens; this model accepts 4096. Send fewer","code":"context_length_exceeded"}')
r.json = lambda: {"error": "The prompt is 4329 tokens; this model accepts 4096.", "code": "context_length_exceeded"}
ov = me._overflow(r)
check("HTTP 400 context_length_exceeded is an overflow", isinstance(ov, me.ContextOverflow))
check("…carrying 4329 and 4096", ov and (ov.tokens, ov.limit) == (4329, 4096), str(ov and (ov.tokens, ov.limit)))
r2 = types.SimpleNamespace(status_code=413, text="too long"); r2.json = lambda: {}
check("the older HTTP 413 still is", isinstance(me._overflow(r2), me.ContextOverflow))
r3 = types.SimpleNamespace(status_code=400, text='{"error":"bad","code":"bad_request"}'); r3.json = lambda: {"error": "bad", "code": "bad_request"}
check("another 400 is not", me._overflow(r3) is None)
check("enrichment's own trim-and-retry also sees it as an overflow", GemmaEngine._is_token_overflow(ov))

print("\n▸ One very long note never overflows on its own")
e = FakeMedha()
one = e._fit_ask_context("q", [{"title": "Huge", "text": FEDORA * 6}])
check("the first note is trimmed to fit, not kept whole", len(one) < len(FEDORA * 6) and "[…]" in one, f"{len(one)} chars")
check("…and the whole prompt fits a 4096 model", harsh_tokens(one) + 400 < LIMIT, str(harsh_tokens(one)))

print("\n▸ Write from 14 long notes (the 20 Dec request)")
e = FakeMedha()
doc = e.write("Write a blog post from my notes on Fedora", notes)
check("a document comes back (no error)", doc.startswith("# Fedora on the phone") and doc.count("## ") == 4, doc[:120])
check("the prompts used most of the window (not starved)", max(n for n in e.calls if n <= LIMIT) > LIMIT * 0.7, str(e.calls))
check("Medha refused at most a couple of times along the way", e.rejected <= 2, f"{e.rejected} refusals in {len(e.calls)} calls")

print("\n▸ If Medha still says no, the notes shrink by its own numbers and it tries again")
class Stingy(FakeMedha):
    def _generate(self, messages, prompt, cap=None):
        global LIMIT
        old = LIMIT; LIMIT = 2600       # a model with a smaller window than configured
        try: return super()._generate(messages, prompt, cap)
        finally: LIMIT = old
e = Stingy()
doc = e.write("Write a blog post from my notes on Fedora", notes)
check("it trims and finishes, even though the configured window was wrong", doc.startswith("# Fedora"), doc[:80])
check("…after at least one refusal", e.rejected >= 1, str(e.rejected))
check("the shrink step follows Medha's ratio, within limits", 0.4 <= (lambda g: (setattr(g, "_last_overflow", (4329, 4096)), g._shrink_after_overflow(1.0))[1])(GemmaEngine.__new__(GemmaEngine)) <= 0.9)

print("\n▸ Ask gets the same backstop")
class AskStingy(Stingy): pass
e = AskStingy()
ans = e.ask("how did I set up proot?", notes)
check("Ask answers after trimming", bool(ans), repr(ans))

print("\n▸ A model that never fits gives up cleanly")
class Never(FakeMedha):
    def _generate(self, messages, prompt, cap=None):
        self.calls.append(0); self.rejected += 1
        r = types.SimpleNamespace(status_code=400, text='{"code":"context_length_exceeded","error":"The prompt is 9000 tokens; this model accepts 100."}')
        r.json = lambda: {"code": "context_length_exceeded"}
        raise me._overflow(r)
e = Never()
check("Write returns nothing after a bounded number of tries (no loop)", e.write("x", notes) == "" and len(e.calls) <= 3, str(len(e.calls)))

# 23 Dec: "what did I decide about the car" needs to know which note is newest.
dated = e._fit_ask_context("q", [{"title": "Car", "text": "Selling the Duster.", "date": "2026-11-20T10:00:00.000Z"},
                                 {"title": "Car plan", "text": "Keep it.", "date": "2025-12-01T10:00:00Z"},
                                 {"title": "Undated", "text": "x"}, {"title": "Bad", "text": "y", "date": "2026-13-01"}])
check("each note reaches the model with the date it was written", "### [1] Car (20 Nov 2026)" in dated
      and "### [2] Car plan (1 Dec 2025)" in dated, dated[:120])
check("a note without a usable date has no date (not a wrong one)", "### [3] Undated\n" in dated and "### [4] Bad\n" in dated)
import memos_daemon.prompt as _pr
check("the Ask rules ask for the gap and for the newest note", "Your notes don't say" in _pr.ASK_SYSTEM_PROMPT
      and "newest" in _pr.ASK_SYSTEM_PROMPT)

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
