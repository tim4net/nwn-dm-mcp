#!/usr/bin/env python3
"""#417 deploy/port_*.py second residual: AST-bounded spans,
HEAD extraction smoke, pinned cast_settle source, named
prerequisites, guard coverage, post-port assertions, and
script/library version handshake. Synthetic trees only.
Run: python3 tests/test_deploy_port_417.py
"""
import glob
import importlib.util
import os
import shutil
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


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def main():
    session = read("src", "nwn_dm_mcp", "session.py")
    server = read("src", "nwn_dm_mcp", "server.py")
    protocol = read("src", "nwn_dm_mcp", "protocol.py")

    # Class 1: AST-bounded spans define exactly their scope,
    # against current HEAD (SLA/memorize/unmemorize excluded).
    cast = PL.extract_def(session, "cast_spell")
    assert "memorize_spell" not in cast
    assert "cast_spell_like_ability" not in cast
    PL.assert_span_names(cast, {"cast_spell"}, "cast_spell")
    tool = PL.extract_def(server, "tool_player_cast")
    assert "tool_player_memorize" not in tool
    assert "tool_player_cast_spell_like" not in tool
    mem = PL.extract_def(session, "memorize_spell")
    assert "unmemorize_spell" not in mem
    use = PL.extract_def(server, "tool_player_use")
    rest = PL.extract_def(server, "tool_player_rest")
    PL.assert_span_names(use, {"tool_player_use"}, "use")
    PL.assert_span_names(rest, {"tool_player_rest"}, "rest")
    forms = PL.extract_assign(server, "_USE_FORMS")
    PL.assert_span_names(forms, {"_USE_FORMS"}, "forms")
    refused(lambda: PL.extract_def(
        session + "\n    def cast_spell(self):\n        pass\n",
        "cast_spell"), "cast_spell")
    refused(lambda: PL.assert_span_names(
        "def a():\n    pass\ndef b():\n    pass\n",
        {"a"}, "span"), "defines")

    # Class 2/3 helpers: feedback anchors current at HEAD.
    fb = PL.extract_assign(protocol, "FEEDBACK_NAMES")
    PL.assert_span_names(fb, {"FEEDBACK_NAMES"}, "feedback")
    loop = PL.extract(
        session,
        "        texts = []\n        for e in server_texts:\n",
        "            texts.append(entry)", "texts loop")
    assert "feedback_id" in loop

    # Class 5/6 helpers: respelled fallback, attribute
    # prerequisite, duplicate tool entry, third render site.
    refused(lambda: PL.require_no_call(
        "label = names.get(1) or o.get( \"name\" )\n",
        "o", "get", "name", "server.py"), "already")
    PL.require_present("x = CTX.session.perception_snapshot()\n",
                       "perception_snapshot", "server.py")
    refused(lambda: PL.assert_tool_entry(
        "def tool_x(a):\n    pass\n"
        "T = [{\"name\": \"x\", \"handler\": tool_x,},\n"
        "     {\"name\": \"x\", \"handler\": tool_x,}]\n",
        "x", "tool_x"), "tool entry")
    refused(lambda: PL.assert_count(
        "a = _server_text_line(t)\n" * 3,
        "_server_text_line(t)", 2, "render sites"), "render")

    # Class 7: version constant present and checked.
    assert PL.PORTLIB_VERSION
    refused(lambda: PL.check_portlib_version("nope-0"),
            "version mismatch")

    with tempfile.TemporaryDirectory() as td:
        # Class 2: HEAD smoke - every script extraction half
        # succeeds against real repo files; deployed side is
        # a HEAD copy, so each must then refuse as already
        # ported (never an extract/anchor failure).
        deployed = os.path.join(td, "deployed")
        shutil.copytree(os.path.join(ROOT, "src", "nwn_dm_mcp"),
                        deployed)
        for path in sorted(glob.glob(os.path.join(
                ROOT, "deploy", "port_*.py"))):
            out_dir = os.path.join(
                td, "out-" + os.path.basename(path))
            r = subprocess.run(
                [sys.executable, "-O", path, deployed, out_dir],
                capture_output=True, text=True, cwd=td)
            blob = r.stdout + r.stderr
            assert r.returncode != 0, (path, blob)
            assert "already" in blob, (path, blob)
            assert "extract" not in blob, (path, blob)
            assert "Traceback" not in blob, (path, blob)
            assert not os.path.exists(out_dir), path

        # Class 3: cast_settle source pinned + cwd-independent.
        spec = importlib.util.spec_from_file_location(
            "port_cast_settle",
            os.path.join(ROOT, "deploy", "port_cast_settle.py"))
        mod = importlib.util.module_from_spec(spec)
        cwd = os.getcwd()
        os.chdir(td)
        try:
            spec.loader.exec_module(mod)
            assert len(mod.PINNED_COMMIT) == 40
            assert "CAST_SETTLE_SECONDS" in mod.branch_src(
                "session.py")
        finally:
            os.chdir(cwd)

        # Class 4: out-of-order memorize names cast port.
        dep2 = os.path.join(td, "dep2")
        os.makedirs(dep2)
        with open(os.path.join(dep2, "protocol.py"), "w") as f:
            f.write("def build_message(a, b, c):\n"
                    "    return c\n"
                    "def build_input_cast_spell():\n"
                    "    body = b\"\"\n"
                    "    return build_message(0x06, 0x12, "
                    "body + b\"\\x00\")\n\n\n"
                    "#: ExamineGui reply kinds by minor\n")
        for n in ("session.py", "server.py"):
            with open(os.path.join(dep2, n), "w") as f:
                f.write("x = 1\n")
        r = subprocess.run(
            [sys.executable,
             os.path.join(ROOT, "deploy",
                          "port_player_memorize.py"),
             dep2, os.path.join(td, "out2")],
            capture_output=True, text=True, cwd=td)
        assert r.returncode != 0
        assert "port_player_cast.py first" in (
            r.stdout + r.stderr), r.stderr

        # Class 7: stale library beside a script refuses by
        # name, not traceback.
        layout = os.path.join(td, "layout")
        os.makedirs(layout)
        shutil.copy(os.path.join(
            ROOT, "deploy", "port_dm_perception.py"), layout)
        with open(os.path.join(layout, "_portlib.py"), "w") as f:
            f.write("PORTLIB_VERSION = \"old-0\"\n")
        r = subprocess.run(
            [sys.executable,
             os.path.join(layout, "port_dm_perception.py"),
             "--help"], capture_output=True, text=True)
        assert r.returncode != 0
        assert "version mismatch" in (r.stdout + r.stderr), \
            r.stderr
        assert "Traceback" not in r.stderr

    print("test_deploy_port_417: PASS")


if __name__ == "__main__":
    main()
