#!/usr/bin/env python3
"""#355 deploy port scripts + run-stdio hardening.

Synthetic trees only; nothing deployed, no seat driven.
Run: python3 tests/test_deploy_port_355.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "deploy"))
import _portlib as PL  # noqa: E402


def refused(fn, needle):
    try:
        fn()
    except SystemExit as e:
        assert needle in str(e), (needle, e)
        return
    raise AssertionError("not refused: " + needle)


def main():
    # Class 1/2: named guards survive -O semantics (they are
    # not asserts); comment mention does not block, definition
    # and tool-table entry do.
    PL.require_absent("# tool_dm_perception planned\nx = 1\n",
                      "tool_dm_perception", "server.py")
    refused(lambda: PL.require_absent(
        "def tool_dm_perception(args):\n    pass\n",
        "tool_dm_perception", "server.py"), "already defines")
    refused(lambda: PL.require_absent(
        'TOOLS = [{"name": "dm_perception"}]\n',
        '"dm_perception"', "server.py"), "already")
    refused(lambda: PL.require_present(
        "x = 1\n", "playerupdate_body_len", "protocol.py",
        "run port_playerupdate_split.py first"),
        "run port_playerupdate_split.py first")

    # Class 2: marker in comment/string does not extract;
    # duplicate code marker refuses instead of first-match.
    src = ("# def tool_x(args): old\n"
           "def tool_x(args):\n    return 1\n\n"
           "def tool_y(args):\n    return 2\n")
    span = PL.extract_before(src, "def tool_x(args):",
                             "def tool_y(args):", "tool_x")
    assert "return 1" in span and "old" not in span
    refused(lambda: PL.extract_before(
        src + "\ndef tool_x(args):\n    return 3\n",
        "def tool_x(args):", "def tool_y(args):", "tool_x"),
        "occurs 2 times")
    out = PL.replace_once("# anchor()\nanchor()\n", "anchor()",
                          "done()", "anchor")
    assert out == "# anchor()\ndone()\n", out

    # Class 3: compile + span dependency validation.
    refused(lambda: PL.validate_outputs({"x.py": "def f(:\n"}),
            "does not compile")
    refused(lambda: PL.check_span_deps(
        "def helper():\n    pass\n"
        "def tool_x(args):\n    return helper()\n",
        "def tool_x(args):\n    return helper()\n",
        "def other():\n    pass\n", "tool_x"),
        "needs helper(s) helper")

    with tempfile.TemporaryDirectory() as td:
        deployed = os.path.join(td, "deployed")
        os.makedirs(deployed)
        for n in ("protocol.py", "session.py", "server.py"):
            with open(os.path.join(deployed, n), "w") as f:
                f.write("x = 1\n")
        # Class 4: out==in, symlinked out, non-empty out refused;
        # fresh out gets files + manifest with hashes.
        refused(lambda: PL.write_outputs(
            deployed, {"server.py": "x = 2\n"}, [deployed],
            "port_x.py"), "aliases input")
        link = os.path.join(td, "link")
        os.symlink(deployed, link)
        refused(lambda: PL.write_outputs(
            link, {"server.py": "x = 2\n"}, [deployed],
            "port_x.py"), "aliases input")
        stale = os.path.join(td, "stale")
        os.makedirs(stale)
        with open(os.path.join(stale, "old.py"), "w") as f:
            f.write("x = 0\n")
        refused(lambda: PL.write_outputs(
            stale, {"server.py": "x = 2\n"}, [deployed],
            "port_x.py"), "not empty")
        out_dir = os.path.join(td, "out")
        PL.write_outputs(out_dir, {"server.py": "x = 2\n"},
                         [deployed], "port_x.py")
        man = json.load(open(os.path.join(
            out_dir, "port-manifest.json")))
        assert man["script"] == "port_x.py"
        assert len(man["outputs"]["server.py"]) == 64
        assert any(k.endswith("deployed/server.py")
                   for k in man["inputs"]), man
        # Class 5/6: CLI + encoding.
        try:
            PL.parse_port_args("port_x.py", [deployed])
            raise AssertionError("missing arg accepted")
        except SystemExit as e:
            assert e.code == 2
        crlf = os.path.join(td, "crlf.py")
        with open(crlf, "wb") as f:
            f.write(b"x = 1\r\n")
        refused(lambda: PL.read_text(crlf), "CRLF")
        bad = os.path.join(td, "bad.py")
        with open(bad, "wb") as f:
            f.write(b"x = '\xff'\n")
        refused(lambda: PL.read_text(bad), "not valid utf-8")

        # Class 8: run-stdio strict env parsing. Point the
        # module at a stub via a copied deploy layout.
        layout = os.path.join(td, "tree")
        os.makedirs(os.path.join(layout, "deploy"))
        os.makedirs(os.path.join(layout, "src", "nwn_dm_mcp"))
        with open(os.path.join(layout, "src", "nwn_dm_mcp",
                               "__main__.py"), "w") as f:
            f.write("import os, sys\n"
                    "print(repr(os.environ.get('NWN_A')))\n"
                    "print(repr(os.environ.get('NWN_B')))\n"
                    "print(sys.argv[1:])\n")
        with open(os.path.join(layout, "src", "nwn_dm_mcp",
                               "__init__.py"), "w") as f:
            f.write("")
        script = os.path.join(layout, "deploy", "run-stdio.sh")
        with open(os.path.join(ROOT, "deploy",
                               "run-stdio.sh")) as f:
            body = f.read()
        with open(script, "w") as f:
            f.write(body)

        def run_stdio(env_bytes, args=()):
            env_file = os.path.join(td, "env")
            with open(env_file, "wb") as f:
                f.write(env_bytes)
            env = dict(os.environ, NWN_DM_ENV_FILE=env_file)
            return subprocess.run(
                ["bash", script] + list(args),
                capture_output=True, text=True, env=env)

        # No trailing newline + CRLF + quotes + spaces + args.
        r = run_stdio(b'NWN_A="a b"\r\n NWN_B=last',
                      ["--flag"])
        assert r.returncode == 0, r.stderr
        assert "'a b'" in r.stdout, r.stdout
        assert "'last'" in r.stdout, r.stdout
        assert "['--flag']" in r.stdout, r.stdout
        r = run_stdio(b"PYTHONPATH=/evil\n")
        assert r.returncode == 1 and "allowlist" in r.stderr
        r = run_stdio(b"NWN_A=1\nNWN_A=2\n")
        assert r.returncode == 1 and "duplicate" in r.stderr
        r = run_stdio(b"9BAD=1\n")
        assert r.returncode == 1 and "invalid key" in r.stderr

    # Every port script: no bare assert guard, no sys.argv,
    # --help exits 0 (argparse), missing args exit 2.
    import glob
    for path in sorted(glob.glob(os.path.join(
            ROOT, "deploy", "port_*.py"))):
        text = open(path).read()
        assert "\n    assert " not in text, path
        assert "sys.argv" not in text, path
        r = subprocess.run([sys.executable, "-O", path, "--help"],
                           capture_output=True, text=True)
        assert r.returncode == 0, (path, r.stderr)
        r = subprocess.run([sys.executable, "-O", path],
                           capture_output=True, text=True)
        assert r.returncode == 2, (path, r.returncode)

    # Double-port under -O: repo src already carries
    # dm_perception, so the port must refuse by name even
    # with asserts stripped, and write nothing.
    with tempfile.TemporaryDirectory() as td:
        out_dir = os.path.join(td, "out")
        r = subprocess.run(
            [sys.executable, "-O",
             os.path.join(ROOT, "deploy",
                          "port_dm_perception.py"),
             os.path.join(ROOT, "src", "nwn_dm_mcp"), out_dir],
            capture_output=True, text=True)
        assert r.returncode != 0, r.stdout
        assert "already" in (r.stdout + r.stderr), r.stderr
        assert not os.path.exists(out_dir)

    print("test_deploy_port_355: PASS")


if __name__ == "__main__":
    main()
