#!/usr/bin/env python3
"""Port: player_follow loop (2026-12-12).

No server follow verb exists (associate-command gate
pin 2026-12-11); follow rides DriveControl slices
toward the (5,1) object-stream position. Adds
session.follow_drive + tool_player_follow_drive + registry entry.
Usage: port_player_follow.py <dir-with-session/server.py>
Patches in place; every anchor must occur exactly once.
"""
import os, sys

FOLLOW = '    def follow_drive(self, object_id, area_oid=None,\n               timeout=120.0, stop_radius=2.0,\n               slice_s=10.0, max_target_age_s=30.0):\n        """Follow a perceived creature by driving at its\n        latest perceived position in slices.\n\n        There is no server follow-a-party-member verb\n        (desk pin 2026-12-11: the (6, 0x1B) associate\n        command gate refuses non-associates, so the\n        queued-action stall reading was wrong - nothing\n        ever queued). Follow therefore rides DriveControl:\n        read the target position from the (5, 1) object\n        stream, drive_to it, re-read, repeat until within\n        stop_radius of the freshest perceived position,\n        the target goes stale/lost, a drive slice gets\n        stuck, or timeout. The stream is event-driven, so\n        a stationary target position can be old yet true;\n        max_target_age_s bounds how old a position may be\n        before follow reports target-lost instead of\n        driving at a ghost. Returns outcome one of\n        arrived / stuck / target-lost / timeout /\n        unverifiable, plus slices and last positions."""\n        self._check_in_world("follow")\n        t0 = time.time()\n        slices = 0\n        last_target = None\n        last_end = None\n        while time.time() - t0 < timeout:\n            entry = None\n            for e in self.object_stream_snapshot():\n                if e.get("object_id") == object_id \\\n                        and e.get("position"):\n                    entry = e\n                    break\n            if entry is None \\\n                    or entry.get("age_s", 0) \\\n                    > max_target_age_s:\n                return {"outcome": "target-lost",\n                        "object_id": object_id,\n                        "target": last_target,\n                        "end": last_end, "slices": slices,\n                        "elapsed_s":\n                            round(time.time() - t0, 1)}\n            tx, ty = entry["position"][0], \\\n                entry["position"][1]\n            last_target = (tx, ty)\n            remaining = timeout - (time.time() - t0)\n            res = self.drive_to(\n                tx, ty, area_oid=area_oid,\n                timeout=min(slice_s, remaining),\n                arrive_radius=stop_radius)\n            slices += 1\n            last_end = res.get("end")\n            if res["outcome"] == "arrived":\n                # Arrived at the perceived spot; one fresh\n                # read decides whether the target is still\n                # there (arrived) or moved on (keep going).\n                fresh = None\n                for e in self.object_stream_snapshot():\n                    if e.get("object_id") == object_id \\\n                            and e.get("position"):\n                        fresh = e\n                        break\n                if fresh is None or last_end is None \\\n                        or _dist2d(\n                            last_end,\n                            (fresh["position"][0],\n                             fresh["position"][1],\n                             0.0)) <= stop_radius:\n                    return {"outcome": "arrived",\n                            "object_id": object_id,\n                            "target": last_target,\n                            "end": last_end,\n                            "slices": slices,\n                            "elapsed_s":\n                                round(time.time() - t0, 1)}\n                continue\n            if res["outcome"] in ("stuck",\n                                  "unverifiable"):\n                return {"outcome": res["outcome"],\n                        "object_id": object_id,\n                        "target": last_target,\n                        "end": last_end, "slices": slices,\n                        "elapsed_s":\n                            round(time.time() - t0, 1)}\n            # slice timeout: target may have moved; loop\n            # re-reads its position and drives again.\n        return {"outcome": "timeout",\n                "object_id": object_id,\n                "target": last_target, "end": last_end,\n                "slices": slices,\n                "elapsed_s": round(time.time() - t0, 1)}\n\n'
TOOL = 'def tool_player_follow_drive(args):\n    try:\n        object_id = int(args.get("object_id"))\n    except (TypeError, ValueError):\n        raise ToolError("player_follow_drive needs integer "\n                        "\'object_id\' (the roster/object "\n                        "stream id to follow)")\n    kwargs = {}\n    if args.get("area_oid") is not None:\n        try:\n            kwargs["area_oid"] = int(args["area_oid"])\n        except (TypeError, ValueError):\n            raise ToolError("player_follow_drive area_oid "\n                            "must be an integer")\n    for key in ("timeout", "stop_radius"):\n        if args.get(key) is not None:\n            kwargs[key] = float(args[key])\n    try:\n        res = CTX.player.follow_drive(object_id, **kwargs)\n    except SessionError as e:\n        raise ToolError(str(e))\n    return _text(\n        f"Follow outcome: {res[\'outcome\']} "\n        f"(target 0x{res[\'object_id\']:x} last perceived "\n        f"at {res[\'target\']}, end {res[\'end\']}, "\n        f"{res[\'slices\']} drive slices, "\n        f"{res[\'elapsed_s\']} s). No server follow verb "\n        "exists (associate-command gate, desk pin "\n        "2026-12-11); this rides DriveControl slices "\n        "toward the (5,1) object-stream position. "\n        "target-lost means no fresh perceived position; "\n        "stuck means a drive slice stopped locomoting.")\n\n\n'
ENTRY = '    {\n        "name": "player_follow_drive",\n        "description": "Follow a perceived creature by "\n                       "driving at its latest (5,1) "\n                       "object-stream position in "\n                       "DriveControl slices until within "\n                       "\'stop_radius\' (default 2 m), the "\n                       "target position goes stale, a "\n                       "slice gets stuck, or \'timeout\' "\n                       "(default 120 s). There is no "\n                       "server follow verb (associate-"\n                       "command gate refuses non-"\n                       "associates, desk pin 2026-12-11); "\n                       "this is the client-side loop over "\n                       "player_drive. \'object_id\' is the "\n                       "roster/object-stream id; "\n                       "\'area_oid\' as in player_drive "\n                       "(deployed seats resolve it from "\n                       "the (4,1) header when omitted).",\n        "inputSchema": {\n            "type": "object",\n            "properties": {\n                "object_id": {"type": "integer"},\n                "area_oid": {"type": "integer"},\n                "timeout": {"type": "number"},\n                "stop_radius": {"type": "number"},\n            },\n            "required": ["object_id"],\n        },\n        "handler": tool_player_follow_drive,\n    },\n'
ANCHOR = '    {\n        "name": "player_invite"'


def replace_once(text, old, new, name):
    n = text.count(old)
    if n != 1:
        raise SystemExit(
            "port %s: anchor occurs %d times, want 1"
            % (name, n))
    return text.replace(old, new)


def main():
    d = sys.argv[1]
    sp = os.path.join(d, "session.py")
    text = open(sp).read()
    if "def follow_drive(self" in text:
        raise SystemExit("session.follow_drive already present")
    text = replace_once(
        text, "    def _record_levelup",
        FOLLOW + "    def _record_levelup",
        "session.follow_drive")
    open(sp, "w").write(text)
    vp = os.path.join(d, "server.py")
    text = open(vp).read()
    if "tool_player_follow_drive" in text:
        raise SystemExit("tool_player_follow_drive already present")
    text = replace_once(
        text, "def tool_player_drive_abort",
        TOOL + "def tool_player_drive_abort", "tool")
    text = replace_once(text, ANCHOR, ENTRY + ANCHOR,
                        "registry")
    open(vp, "w").write(text)
    print("PORT-OK")


if __name__ == "__main__":
    main()
