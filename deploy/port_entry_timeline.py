#!/usr/bin/env python3
"""Port PR #61 (97f2420, Glimmer) entry timeline to deployed tree.

Session hunks apply as-is; server perception-text anchors drifted
in the deployed tree, so those two inserts are anchor-based here.
Note: stream key client_area_messages_4_1 is never populated by
the PR (server text reads .get(..., 0)); timeline itself is in
player status. Flagged to Glimmer 2026-12-12.

Usage: port_entry_timeline.py <dir-with-session.py-and-server.py>
"""
import os
import sys


def replace_count(text, old, new, name, want):
    n = text.count(old)
    if n != want:
        raise SystemExit(
            "port %s: anchor occurs %d times, want %d"
            % (name, n, want))
    return text.replace(old, new)


INIT_OLD = """        self.current_area = None
        self.client_area_messages = 0
"""
INIT_NEW = """        self.current_area = None
        self.client_area_messages = 0
        # Entry timeline witness (2026-12-12, PR #61):
        # ordered (4, 1) receipts / (4, 3) answers /
        # first (54, 2) tick, so a limbo entry reads
        # seat-side as never-arrived vs pre-answer
        # receipt vs answers-not-committing.
        self.entry_timeline = deque(maxlen=64)
        self.first_stream_tick_at = None
"""


def patch_session(text):
    text = replace_count(text, INIT_OLD, INIT_NEW, "init", 2)
    text = replace_count(
        text,
        """                with self._state_lock:
                    self.stream_ticks += 1
""",
        """                with self._state_lock:
                    self.stream_ticks += 1
                    if self.first_stream_tick_at is None:
                        self.first_stream_tick_at = time.time()
                        self.entry_timeline.append({
                            "at": self.first_stream_tick_at,
                            "kind": "first_tick_54_2",
                            "answers": self.area_loaded_answers,
                            "client_area_messages":
                                self.client_area_messages})
""", "first-tick", 1)
    text = replace_count(
        text,
        """            parsed = parse_client_area(
                payload[off + 7:off + total])
            with self._state_lock:
                self.client_area_messages += 1
                if parsed is not None:
                    parsed["received_at"] = time.time()
""",
        """            parsed = parse_client_area(
                payload[off + 7:off + total])
            now = time.time()
            with self._state_lock:
                self.client_area_messages += 1
                self.entry_timeline.append({
                    "at": now,
                    "kind": "client_area_4_1",
                    "resref": (parsed or {}).get("resref"),
                    "parsed": parsed is not None,
                    "answers_before": self.area_loaded_answers,
                    "area_loaded_sent": self._area_loaded_sent,
                    "ticks": self.stream_ticks})
                if parsed is not None:
                    parsed["received_at"] = now
""", "client-area", 1)
    text = replace_count(
        text,
        "                self._answer_area_loaded()\n"
        "            if (maj, mino) == (0x11, 0x02)",
        "                self._answer_area_loaded(\n"
        "                    source=\"post_entry_4_1\")\n"
        "            if (maj, mino) == (0x11, 0x02)",
        "post-entry-answer", 1)
    text = replace_count(
        text,
        """    def _answer_area_loaded(self):""",
        """    def _answer_area_loaded(self, source="manual"):""",
        "answer-sig", 1)
    text = replace_count(
        text,
        """        self._area_loaded_sent = True
        self.area_loaded_answers += 1
        self._raw_queue.put(AREA_LOADED)
""",
        """        self._area_loaded_sent = True
        self.area_loaded_answers += 1
        self.entry_timeline.append({
            "at": time.time(),
            "kind": "area_loaded_4_3",
            "source": source,
            "answers": self.area_loaded_answers,
            "client_area_messages":
                self.client_area_messages,
            "ticks": self.stream_ticks})
        self._raw_queue.put(AREA_LOADED)
""", "answer-body", 1)
    text = replace_count(
        text,
        "            self._area_loaded_due_at = None\n"
        "            self._answer_area_loaded()\n",
        "            self._area_loaded_due_at = None\n"
        "            self._answer_area_loaded(source=\"scheduled\")\n",
        "scheduled", 1)
    text = replace_count(
        text,
        "                self.area_loaded_retries += 1\n"
        "                self._answer_area_loaded()\n",
        "                self.area_loaded_retries += 1\n"
        "                self._answer_area_loaded(source=\"retry\")\n",
        "retry", 1)
    text = replace_count(
        text,
        """        st["area_loaded_retries"] = self.area_loaded_retries
""",
        """        st["area_loaded_retries"] = self.area_loaded_retries
        st["stream_ticks"] = self.stream_ticks
        _now = time.time()
        st["first_stream_tick_age_s"] = (
            round(_now - self.first_stream_tick_at, 1)
            if self.first_stream_tick_at else None)
        st["entry_timeline"] = [
            {**e, "age_s": round(_now - e["at"], 1)}
            for e in self.entry_timeline]
""", "status", 1)
    return text


def patch_server(text):
    old = """        f"(5, 1) object messages="
        f"{snap['stream'].get('object_messages_5_1', 0)}, "
"""
    new = old + """        f"(4, 1) client-area messages="
        f"{snap['stream'].get('client_area_messages_4_1', 0)}, "
"""
    text = replace_count(text, old, new, "perception-text", 2)
    # PR #61 puts entry_timeline in the status dict only;
    # tool_player_status never renders it, so no seat can
    # read it. Render it (2026-12-12, Saskia).
    text = replace_count(
        text,
        """                 f"{st['chats_heard']} (player_chat)")
    if st.get("seat_events"):
        lines.append(_seat_events_line(st["seat_events"]))
""",
        """                 f"{st['chats_heard']} (player_chat)")
    if st.get("entry_timeline") is not None:
        lines.append(
            "Entry timeline: ticks=%s first_tick_age_s=%s"
            % (st.get("stream_ticks"),
               st.get("first_stream_tick_age_s")))
        for e in st["entry_timeline"]:
            lines.append("  %s" % (e,))
    if st.get("seat_events"):
        lines.append(_seat_events_line(st["seat_events"]))
""", "status-render", 1)
    return text


def main():
    d = sys.argv[1]
    for name, fn in (("session.py", patch_session),
                     ("server.py", patch_server)):
        path = os.path.join(d, name)
        with open(path) as f:
            text = f.read()
        if "entry_timeline" in text and name == "session.py":
            raise SystemExit("session.py already ported")
        out = fn(text)
        compile(out, path, "exec")
        with open(path, "w") as f:
            f.write(out)
        print("ported", path)


if __name__ == "__main__":
    main()
