import json, sys
since = sys.argv[1] if len(sys.argv) > 1 else "2026-12-07T06:58:00+00:00"
for name in ["saskia", "glimmer", "tharivol", "eltharion"]:
    path = "/home/saskia/discord-gateway/events/%s.jsonl" % name
    try:
        f = open(path)
    except OSError as e:
        print(name, "ERR", e)
        continue
    for line in f:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        ts = ev.get("timestamp", "")
        if ts < since:
            continue
        author = (ev.get("author") or {}).get("username", "?")
        ch = ev.get("channel_id", "?")
        content = (ev.get("content") or "").replace("\n", " | ")[:500]
        mid = ev.get("id", "?")
        print("%s %s ch=%s id=%s :: %s" % (ts, author, ch, mid, content))
    f.close()
