#!/usr/bin/env python3
"""#360 residual: cast/rest/memorize settle + witness
binding and manual AreaLoaded attribution.

Pins:
  - invalid cast/SLA refused before any settle sleep;
  - future settle anchor waits at most the settle cap,
    waited_s is measured;
  - disconnect or reconnect (generation change) during
    the settle queues nothing and names the refusal;
  - rest/memorize/unmemorize return queued receipts with
    generation + queue-time server-text seq;
  - server witnesses baseline at queue time by seq
    (text during settle does not witness, identical
    repeat text does), unrelated text named unbound,
    rest match pinned (forest does not witness);
  - manual AreaLoaded writes a timeline record, does
    not satisfy the scheduled-entry gate, scheduled
    answer still fires;
  - unmemorize builder ValueError renders ToolError and
    carries the same unbound-text watch as memorize.

Run: python3 tests/test_cast_rest_360_residual.py
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp import server, session as session_mod  # noqa: E402
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402


CHECKS = 0


def check(cond, msg=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg or "check %d failed" % CHECKS)


def bare():
    s = PlayerSession()
    s.state = "in-world"
    return s


def queue_empty(s):
    return s._raw_queue.qsize() == 0


class Stub:
    """Seq-carrying stub: receipt seq is queue-time mark."""
    def __init__(self):
        self.texts = []          # list of (seq, text)
        self.receipt_seq = 0
        self.error = None
        self.after = None
        self.calls = []

    def _receipt(self):
        if self.error is not None:
            raise self.error
        if self.after is not None:
            self.texts = self.after
        return {"queued": True, "generation": 1,
                "queued_at": time.time(),
                "server_text_seq": self.receipt_seq,
                "waited_s": 0.0, "age_s": 30.0}

    def cast_spell(self, *a, **k):
        self.calls.append(("cast_spell", a, k))
        return self._receipt()

    def cast_spell_like_ability(self, *a, **k):
        self.calls.append(("cast_spell_like_ability", a, k))
        return self._receipt()

    def memorize_spell(self, *a, **k):
        self.calls.append(("memorize_spell", a, k))
        return self._receipt()

    def unmemorize_spell(self, *a, **k):
        self.calls.append(("unmemorize_spell", a, k))
        return self._receipt()

    def rest(self):
        return self._receipt()

    def perception_snapshot(self):
        return {"server_texts": [
            {"text": t, "seq": n, "age_s": 0.1}
            for n, t in self.texts]}


def with_stub(fn):
    stub = Stub()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def main():
    old_cap = session_mod.CAST_SETTLE_SECONDS
    session_mod.CAST_SETTLE_SECONDS = 0.4
    try:
        # Invalid cast refused without sleeping.
        s = bare()
        s.in_world_at = time.time()
        t0 = time.time()
        try:
            s.cast_spell(0x42, 200)
        except ValueError as e:
            check(str(e) != "", "invalid cast message empty")
        else:
            raise AssertionError("invalid cast accepted")
        check(time.time() - t0 < 0.2, time.time() - t0)
        check(queue_empty(s))
        # Invalid SLA likewise refused before settle.
        t0 = time.time()
        try:
            s.cast_spell_like_ability(1, caster_level=256)
        except ValueError as e:
            check(str(e) != "", "invalid SLA message empty")
        else:
            raise AssertionError("invalid SLA accepted")
        check(time.time() - t0 < 0.2, time.time() - t0)
        check(queue_empty(s))

        # Future anchor: capped, measured wait.
        s = bare()
        s.in_world_at = time.time() + 100.0
        out = {}
        th = threading.Thread(
            target=lambda: out.update(s.cast_spell(0x42, 0)),
            daemon=True)
        t0 = time.time()
        th.start()
        th.join(3.0)
        check(not th.is_alive(), "future anchor parked cast")
        check(time.time() - t0 < 1.5)
        check(0.3 <= out["waited_s"] <= 0.5, out)
        check(out["age_s"] < 0, out)
        check(out["queued"] is True and "generation" in out)
        check("server_text_seq" in out and "queued_at" in out)

        # Disconnect during settle: nothing queued.
        s = bare()
        s.in_world_at = time.time()
        errs = []

        def do_cast():
            try:
                s.cast_spell(0x42, 0)
            except SessionError as e:
                errs.append(str(e))
        th = threading.Thread(target=do_cast, daemon=True)
        th.start()
        time.sleep(0.1)
        s.state = "disconnected"
        th.join(3.0)
        check(not th.is_alive(), "settle thread parked")
        check(errs and "settle" in errs[0], errs)
        check(queue_empty(s))

        # Reconnect during settle: generation change refuses.
        s = bare()
        s.in_world_at = time.time()
        errs = []
        th = threading.Thread(target=lambda: _cast_err(s, errs),
                              daemon=True)
        th.start()
        time.sleep(0.1)
        s._witness_generation = getattr(
            s, "_witness_generation", 0) + 1
        s.in_world_at = time.time()
        th.join(3.0)
        check(not th.is_alive(), "settle thread parked")
        check(errs and "settle" in errs[0], errs)
        check(queue_empty(s))

        # Uniform receipts.
        s = bare()
        s.server_messages_total = 7
        for receipt in (s.rest(), s.memorize_spell(1, 0),
                        s.unmemorize_spell(1, 0)):
            check(receipt["queued"] is True, receipt)
            check(receipt["server_text_seq"] == 7, receipt)
            check("generation" in receipt)
            check("queued_at" in receipt)
            check("waited_s" not in receipt, receipt)
            check("age_s" not in receipt, receipt)

        # Manual AreaLoaded: attributed, non-suppressing.
        s = bare()
        s.area_loaded_reanswer()
        check(s._area_loaded_sent is False)
        check(s.area_loaded_answers == 1)
        rec = list(s.entry_timeline)[-1]
        check(rec["source"] == "manual", rec)
        check(rec["satisfies_entry"] is False, rec)
        s._raw_queue.get_nowait()
        # Scheduled entry answer still fires after manual.
        s._area_loaded_due_at = time.time() - 1
        s.stream_ticks = 1
        s._tick(time.time())
        check(s._area_loaded_sent is True)
        check(s.area_loaded_answers == 2)
        rec = list(s.entry_timeline)[-1]
        check(rec["source"] == "scheduled", rec)
    finally:
        session_mod.CAST_SETTLE_SECONDS = old_cap

    # Server witnesses: queue-time seq baseline.
    def t_settle_text(stub):
        # Text seq 5 arrived during settle (receipt mark 5);
        # nothing after queue -> no witness, honest naming.
        stub.texts = [(5, "unrelated bark")]
        stub.receipt_seq = 5
        out = server.tool_player_cast(
            {"spell_id": 1, "timeout": 0.3})
        text = out["content"][0]["text"]
        check("unrelated bark" not in text, text)
        check("No new server text" in text, text)
    with_stub(t_settle_text)

    def t_duplicate_and_unbound(stub):
        stub.texts = [(1, "Feedback text")]
        stub.receipt_seq = 1
        stub.after = [(1, "Feedback text"),
                      (2, "Feedback text")]
        out = server.tool_player_cast(
            {"spell_id": 1, "timeout": 0.5})
        text = out["content"][0]["text"]
        check(text.count("Feedback text") >= 1, text)
        check("unbound" in text.lower(), text)
    with_stub(t_duplicate_and_unbound)

    def t_rest_pinned(stub):
        stub.texts = []
        stub.receipt_seq = 0
        stub.after = [(1, "You enter the forest"),
                      (2, "arrested development")]
        out = server.tool_player_rest({"timeout": 0.3})
        text = out["content"][0]["text"]
        check("No rest server text" in text, text)
        # Duplicate identical rest text after queue witnesses.
        stub.texts = [(1, "You have begun to rest")]
        stub.receipt_seq = 1
        stub.after = [(1, "You have begun to rest"),
                      (2, "You have begun to rest")]
        out = server.tool_player_rest({"timeout": 0.5})
        text = out["content"][0]["text"]
        check("Server witness" in text, text)
    with_stub(t_rest_pinned)

    def t_memorize(stub):
        stub.texts = []
        stub.receipt_seq = 0
        stub.after = [(1, "memorize text")]
        out = server.tool_player_memorize(
            {"spell_id": 1, "spell_slot": 0, "timeout": 0.5})
        text = out["content"][0]["text"]
        check("memorize text" in text, text)
        check(stub.calls and stub.calls[0][0] == "memorize_spell",
              stub.calls)
    with_stub(t_memorize)

    def t_unmemorize(stub):
        stub.error = ValueError("builder range")
        try:
            server.tool_player_unmemorize(
                {"spell_level": 1, "spell_slot": 0})
        except server.ToolError as e:
            check("builder range" in str(e), str(e))
        else:
            raise AssertionError("ValueError escaped")
        stub.error = None
        stub.texts = []
        stub.receipt_seq = 0
        stub.after = [(1, "some text")]
        out = server.tool_player_unmemorize(
            {"spell_level": 1, "spell_slot": 0,
             "timeout": 0.5})
        text = out["content"][0]["text"]
        check("some text" in text, text)
        check("unbound" in text.lower(), text)
    with_stub(t_unmemorize)

    print("test_cast_rest_360_residual: PASS (%d checks)" % CHECKS)
    return 0


def _cast_err(s, errs):
    try:
        s.cast_spell(0x42, 0)
    except SessionError as e:
        errs.append(str(e))


if __name__ == "__main__":
    sys.exit(main())
