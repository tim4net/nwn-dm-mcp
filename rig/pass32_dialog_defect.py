#!/usr/bin/env python3
"""Pass 32: dialog-defect window analysis (desk-only, read-only).

Questions:
  (1) Did the (6,0x08) Dialog open regress on the bridge-consumer
      module? Evidence: celie_dialog_0205.json (12:13 CT, module
      18385232, byte-identical builder to the 02:23 success).
  (2) Is the consumer-heartbeat suspect viable? The poller only
      touches Celie when a row for her is pending; check every
      bridge row processed inside each probe watch window.
  (3) Is the 15:45 Use re-test independent evidence? Check its
      window for Celie-directed rows (speak row 258 is the known
      confound).

Runs on xps-1 (read-only): witnesses in ~/tapwork, DB copied to
/tmp before querying. Prints a verdict table.
"""
import json
import shutil
import sqlite3

TAP = "/home/saskia/tapwork"
DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
DBCOPY = "/tmp/pass32-db.sqlite3"

shutil.copy(DB, DBCOPY)
con = sqlite3.connect(DBCOPY)
con.row_factory = sqlite3.Row


def rows_in_window(t0, t1):
    return con.execute(
        "SELECT id, actor_tag, action, target_tag, status, created_at,"
        " sent_at FROM bridge_action_queue"
        " WHERE sent_at >= ? AND sent_at <= ? ORDER BY id",
        (t0, t1)).fetchall()


def show_witness(path):
    d = json.load(open(path))
    print("----", path, "phase:", d.get("phase"))
    for st in d.get("steps", []):
        if "inspect" in st:
            print("  inspect row:", st["inspect"].get("id"),
                  "celie_oid:", st.get("celie_oid"),
                  "result:", (st["inspect"] or {}).get("result"))
        if "dialog_witness" in st:
            w = st["dialog_witness"]
            print("  dialog_witness opened:", w.get("opened"),
                  "elapsed_s:", w.get("elapsed_s"),
                  "kinds:", w.get("kinds"))
        if "kinds_delta" in st:
            print("  kinds_delta:", st.get("kinds_delta"),
                  "texts:", st.get("texts"))
    return d


print("== (6,0x08) probe, 12:13 CT, module 18385232 ==")
show_witness(TAP + "/celie_dialog_0205.json")
print("== Use re-test, 15:45 CT, module 457f72b5 ==")
show_witness(TAP + "/celie_use_1535.json")

print("== bridge rows in the 12:13 probe window (18:11-18:14 UTC) ==")
for r in rows_in_window("2026-12-08 18:11:00", "2026-12-08 18:14:00"):
    print("  #%d actor=%r action=%s target=%r status=%s sent=%s"
          % (r["id"], r["actor_tag"], r["action"], r["target_tag"],
             r["status"], r["sent_at"]))
print("== bridge rows in the 15:45 re-test window (21:42-21:44 UTC) ==")
for r in rows_in_window("2026-12-08 21:42:00", "2026-12-08 21:44:00"):
    print("  #%d actor=%r action=%s target=%r status=%s sent=%s"
          % (r["id"], r["actor_tag"], r["action"], r["target_tag"],
             r["status"], r["sent_at"]))
print("== pending rows right now ==")
pend = con.execute(
    "SELECT id, actor_tag, action FROM bridge_action_queue"
    " WHERE status = 'pending' ORDER BY id").fetchall()
print("  pending:", len(pend), [dict(r) for r in pend])
print("VERDICT-TABLE-READY")
