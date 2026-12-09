"""Stream-watch probe: does the object stream EVER deliver static-NPC
entries (with positions) for a seated PC?

Seeds taptest3 at the Serpendoc house (Lydia + Malcolm, both static),
connects, and samples the full object-stream snapshot every 10 s for
90 s, logging every entry (oid/kind/position/name) plus current_area.
Settles whether a late snapshot can feed the position-matcher in
probe_density_sweep2.py. Read-only: no dialog, no Use, no quest
writes. Restores taptest3's row at the end.
"""
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")
os.environ.setdefault("HYDROGEN_LIB", "/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import PlayerSession, SessionError, _walk_messages  # noqa: E402

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/stream_watch.json"
LOG = "/tmp/probe-stream-watch.log"
ORIG = {"area_tag": "RiverthrowVillageSquare", "area_resref": "riverthrowvillag",
        "x": 33.8, "y": 98.0, "z": 0.0, "facing": 180.0}
SEED = {"area_tag": "SerpendocHousehold", "area_resref": "serpendochouseho",
        "x": 33.4, "y": 31.5, "z": 0.0, "facing": 270.0}  # ~1.4 m from Lydia


class CensusSession(PlayerSession):
    def __init__(self):
        super().__init__()
        self.census = []
        self.kind_counts = {}

    def _handle_data_payload(self, payload):
        now = time.time()
        for off, d, maj, mino, total in _walk_messages(payload):
            key = (maj, mino)
            self.kind_counts[key] = self.kind_counts.get(key, 0) + 1
            if key in ((0x36, 0x02),):
                continue
            self.census.append({
                "at": now, "dir": d, "major": maj, "minor": mino,
                "body": payload[off + 7:off + total].hex()})
        super()._handle_data_payload(payload)


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    with open(LOG, "a") as f:
        f.write(line + "\n")
    try:
        print(line, flush=True)
    except (BrokenPipeError, OSError):
        pass


def write_row(r):
    con = sqlite3.connect(DB)
    con.execute(
        "UPDATE arc1_player_location SET area_tag = ?, area_resref = ?,"
        " x = ?, y = ?, z = ?, facing = ? WHERE account = 'taptest3'",
        (r["area_tag"], r["area_resref"], r["x"], r["y"], r["z"],
         r["facing"]))
    con.commit()
    con.close()


def read_row():
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, z, facing"
        " FROM arc1_player_location WHERE account = 'taptest3'").fetchone()
    con.close()
    return {"area_tag": row[0], "area_resref": row[1], "x": row[2],
            "y": row[3], "z": row[4], "facing": row[5]}


def connect_a():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = CensusSession()
        try:
            st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA",
                           "", cdkey, flood, in_world_timeout=45.0,
                           character="legalplayer3")
        except SessionError as e:
            log("connect attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect attempt %d: %s %s"
            % (attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat after retries")


def main():
    out = {"seed": SEED, "samples": []}
    write_row(SEED)
    log("seeded taptest3 at SerpendocHousehold 33.4,31.5 (Lydia ~1.4 m away)")
    a = connect_a()
    t0 = time.time()
    try:
        for i in range(10):
            time.sleep(10)
            snap = a.object_stream_snapshot()
            entries = [{"oid": e.get("object_id"),
                        "oid_hex": hex(e["object_id"])
                        if e.get("object_id") is not None else None,
                        "kind": e.get("kind"), "name": e.get("name"),
                        "position": e.get("position")} for e in snap]
            cur = getattr(a, "current_area", None)
            sample = {"t": round(time.time() - t0, 1), "count": len(entries),
                      "entries": entries, "area": cur}
            out["samples"].append(sample)
            kinds = {}
            for e in entries:
                kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
            log("t=%ds entries=%d kinds=%s area=%s"
                % (sample["t"], len(entries), kinds, cur))
            for e in entries:
                log("    entry oid %s kind %s pos %s name %r"
                    % (e["oid_hex"], e["kind"], e["position"], e["name"]))
            with open(OUT, "w") as f:
                json.dump(out, f, indent=1, default=str)
    finally:
        try:
            a.disconnect()
        except Exception:
            pass
        log("disconnected; settling 75 s before restore")
        time.sleep(75)
        write_row(ORIG)
        time.sleep(10)
        final = read_row()
        log("final row: %s" % final)
        out["final_row"] = final
        out["row_restored"] = (final == ORIG)
        with open(OUT, "w") as f:
            json.dump(out, f, indent=1, default=str)
        log("DONE")


if __name__ == "__main__":
    main()
