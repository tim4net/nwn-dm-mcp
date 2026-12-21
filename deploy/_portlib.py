#!/usr/bin/env python3
"""Shared hardened helpers for deploy/port_*.py (#355).

Every guard is a named SystemExit, never a bare assert, so
python3 -O / PYTHONOPTIMIZE cannot delete the safety story.
Anchors must occur in code (not starting inside a comment or
string literal) exactly the expected number of times.
Outputs are compile-checked, dependency-checked against the
extracted spans, written to a fresh temp dir and renamed
into place with a hash manifest; out_dir may not alias an
input tree and may not be a non-empty existing directory.
"""
import argparse
import ast
import builtins
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import tokenize

# Scripts check this exact value before importing helpers
# (#417 class 7): a mixed-generation deploy directory
# refuses by name instead of running older guard
# semantics than the script docstring promises.
PORTLIB_VERSION = "417-1"


def fail(msg):
    raise SystemExit("port refused: " + msg)


def check_portlib_version(expected):
    if PORTLIB_VERSION != expected:
        fail("_portlib version mismatch: script wants "
             + expected + ", library is "
             + PORTLIB_VERSION
             + "; copy deploy/ as one generation")


def parse_port_args(prog, argv=None):
    ap = argparse.ArgumentParser(
        prog=prog,
        description="Drift-aware port into a deployed tree copy.")
    ap.add_argument("deployed_dir",
                    help="local copy of deployed src/nwn_dm_mcp")
    ap.add_argument("out_dir",
                    help="fresh/empty dir receiving patched tree")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.deployed_dir):
        ap.error("deployed_dir is not a directory: "
                 + args.deployed_dir)
    # Identity marker: a deployed src tree carries these files.
    for marker in ("server.py", "session.py", "protocol.py"):
        if not os.path.isfile(os.path.join(args.deployed_dir,
                                           marker)):
            ap.error("deployed_dir lacks " + marker
                     + " (not a deployed src tree?): "
                     + args.deployed_dir)
    return args.deployed_dir, args.out_dir


def read_text(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        fail("cannot read " + path + ": " + str(e))
    if b"\r\n" in raw or b"\r" in raw:
        fail(path + " has CR/CRLF line endings; normalize to LF "
             "before porting (anchors are LF)")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        fail(path + " is not valid utf-8: " + str(e))


def _noncode_spans(text):
    """(start,end,kind) spans of comments and string literals."""
    spans = []
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln))
    try:
        toks = tokenize.generate_tokens(
            io.StringIO(text).readline)
        for tok in toks:
            if tok.type in (tokenize.COMMENT, tokenize.STRING):
                s = offsets[tok.start[0] - 1] + tok.start[1]
                e = offsets[tok.end[0] - 1] + tok.end[1]
                kind = "comment" if tok.type == tokenize.COMMENT \
                    else "string"
                spans.append((s, e, kind))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return spans


def code_occurrences(text, marker):
    """Offsets of marker in code. A code-like marker starting
    inside a comment or string/docstring does not count; a
    marker that itself starts with # is a comment anchor, and
    a marker containing quotes may legitimately anchor inside
    a data string (tool-table descriptions)."""
    spans = _noncode_spans(text)
    comment_anchor = marker.lstrip().startswith("#")
    quoted = ("\"" in marker) or ("'" in marker)
    out = []
    i = text.find(marker)
    while i >= 0:
        bad = False
        for s, e, kind in spans:
            if s <= i < e:
                if kind == "comment" and not comment_anchor:
                    bad = True
                elif kind == "string" and not quoted:
                    bad = True
        if not bad:
            out.append(i)
        i = text.find(marker, i + 1)
    return out


_EXTRACTED = []


def extract(text, start, end, name):
    starts = code_occurrences(text, start)
    if len(starts) != 1:
        fail("extract " + name + ": start marker occurs "
             + str(len(starts)) + " times in code, want 1")
    i = starts[0]
    ends = [j for j in code_occurrences(text, end)
            if j >= i + len(start)]
    if not ends:
        fail("extract " + name + ": end marker missing after start")
    j = ends[0]
    span = text[i:j + len(end)]
    _EXTRACTED.append((name, span, text))
    return span


def extract_before(text, start, end_marker, name):
    starts = code_occurrences(text, start)
    if len(starts) != 1:
        fail("extract " + name + ": start marker occurs "
             + str(len(starts)) + " times in code, want 1")
    i = starts[0]
    ends = [j for j in code_occurrences(text, end_marker)
            if j >= i + len(start)]
    if not ends:
        fail("extract " + name + ": end marker missing after start")
    span = text[i:ends[0]].rstrip("\n")
    _EXTRACTED.append((name, span, text))
    return span


def _segment(text, node):
    lines = text.splitlines(keepends=True)
    start = node.lineno
    for d in getattr(node, "decorator_list", []):
        start = min(start, d.lineno)
    return "".join(lines[start - 1:node.end_lineno]).rstrip("\n")


def extract_def(text, name, label=None):
    """Exactly one named def, AST-bounded (#417 class 1):
    neighbours added between section markers never ride
    along, unlike banner-bounded extract_before spans."""
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        fail("extract " + (label or name)
             + ": source does not parse: " + str(e))
    hits = [n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef,
                              ast.AsyncFunctionDef))
            and n.name == name]
    if len(hits) != 1:
        fail("extract " + (label or name) + ": def " + name
             + " occurs " + str(len(hits))
             + " times, want 1")
    span = _segment(text, hits[0])
    _EXTRACTED.append((label or name, span, text))
    return span


def extract_assign(text, name, label=None):
    """Exactly one top-level assignment of name, AST-bounded."""
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        fail("extract " + (label or name)
             + ": source does not parse: " + str(e))
    hits = []
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        if any(isinstance(t, ast.Name) and t.id == name
               for t in targets):
            hits.append(node)
    if len(hits) != 1:
        fail("extract " + (label or name) + ": assignment "
             + name + " occurs " + str(len(hits))
             + " times, want 1")
    span = _segment(text, hits[0])
    _EXTRACTED.append((label or name, span, text))
    return span


def assert_span_names(span, expected, name):
    """Span defines exactly the scope names (#417 1/6)."""
    try:
        tree = ast.parse(textwrap.dedent(span))
    except SyntaxError as e:
        fail("span " + name + " does not parse: " + str(e))
    got = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.ClassDef)):
            got.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        got.add(n.id)
                    elif isinstance(n, ast.Attribute):
                        got.add(n.attr)
        elif isinstance(node, ast.AnnAssign) \
                and isinstance(node.target, ast.Name):
            got.add(node.target.id)
        elif isinstance(node, ast.Expr):
            for n in ast.walk(node):
                if isinstance(n, ast.Dict):
                    for k, v in zip(n.keys, n.values):
                        if (isinstance(k, ast.Constant)
                                and k.value == "name"
                                and isinstance(v, ast.Constant)
                                and isinstance(v.value, str)):
                            got.add(v.value)
    if got != set(expected):
        fail("span " + name + " defines "
             + (", ".join(sorted(got)) or "nothing")
             + ", want exactly "
             + ", ".join(sorted(expected)))


def assert_count(text, marker, want, name):
    got = len(code_occurrences(text, marker))
    if got != want:
        fail(name + ": " + repr(marker) + " occurs "
             + str(got) + " times in code, want "
             + str(want))


def assert_tool_entry(text, tool, handler):
    """Exactly one table entry for tool, wired to a handler
    that exists in the same file (#417 class 6)."""
    for marker in ('"name": "' + tool + '"',
                   '"handler": ' + handler + ","):
        got = len(code_occurrences(text, marker))
        if got != 1:
            fail("tool entry " + tool + ": " + repr(marker)
                 + " occurs " + str(got)
                 + " times, want 1")
    if handler not in _defined_names(text):
        fail("tool entry " + tool + ": handler " + handler
             + " is not defined in the same file")


def require_no_call(text, obj, method, arg, where):
    """AST guard for obj.method(arg) in any spelling, where a
    substring guard is evaded by respacing (#417 class 5)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == method
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == obj
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == arg):
            fail(where + " already contains " + obj + "."
                 + method + "(" + repr(arg)
                 + ") (double port refused)")


def replace_n(text, old, new, name, want=1):
    hits = code_occurrences(text, old)
    if len(hits) != want:
        fail("replace " + name + ": anchor occurs "
             + str(len(hits)) + " times in code, want "
             + str(want))
    # Replace from the end so offsets stay valid; only the
    # code occurrences are touched, comment/string copies of
    # the anchor text are left alone.
    for i in reversed(hits):
        text = text[:i] + new + text[i + len(old):]
    return text


def replace_once(text, old, new, name):
    return replace_n(text, old, new, name, want=1)


def _defined_names(text):
    """Top-level + class-level defined/imported names, plus
    tool-table name strings."""
    names = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return names
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        names.add(n.id)
                    elif isinstance(n, ast.Attribute):
                        names.add(n.attr)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if (isinstance(k, ast.Constant) and k.value == "name"
                        and isinstance(v, ast.Constant)
                        and isinstance(v.value, str)):
                    names.add(v.value)
    return names


def _normalize(name):
    n = name.strip().strip("\"'")
    if n.startswith("def "):
        n = n[4:].split("(")[0].strip()
    return n


def require_absent(text, name, where):
    """Ported name must not already be defined. A mere mention
    in a comment/docstring does not block; a definition,
    assignment, import, tool-table entry, or attribute use
    does. Non-identifier guards fall back to code occurrence."""
    n = _normalize(name)
    if n.isidentifier():
        if n in _defined_names(text):
            fail(where + " already defines " + n
                 + " (double port refused)")
        # Attribute/keyword uses of a not-yet-ported name also
        # mean the feature is present in some form.
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) \
                        and node.attr == n:
                    fail(where + " already uses ." + n
                         + " (double port refused)")
                if isinstance(node, ast.keyword) \
                        and node.arg == n:
                    fail(where + " already passes " + n
                         + "= (double port refused)")
                if isinstance(node, ast.Constant) \
                        and node.value == n:
                    fail(where + " already has string " + repr(n)
                         + " (double port refused)")
    elif code_occurrences(text, name):
        fail(where + " already contains " + repr(name)
             + " (double port refused)")


def require_present(text, name, where, hint=""):
    n = _normalize(name)
    if n.isidentifier():
        ok = n in _defined_names(text)
        if not ok:
            try:
                tree = ast.parse(text)
            except SyntaxError:
                tree = None
            if tree is not None:
                ok = any(
                    (isinstance(x, ast.Attribute)
                     and x.attr == n)
                    or (isinstance(x, ast.Name) and x.id == n)
                    for x in ast.walk(tree))
    else:
        ok = bool(code_occurrences(text, name))
    if not ok:
        fail(where + " lacks prerequisite " + n
             + ((": " + hint) if hint else ""))


def check_span_deps(source_text, span, target_text, name):
    """Names the span loads that the source file defines must
    exist in the target (or in the span itself / builtins)."""
    src_defs = _defined_names(source_text)
    tgt_defs = _defined_names(target_text)
    span_defs = _defined_names(span)
    try:
        tree = ast.parse(span)
    except SyntaxError:
        # Indented method span: dedent for analysis only.
        import textwrap
        try:
            tree = ast.parse(textwrap.dedent(span))
        except SyntaxError:
            return
    loaded = {n.id for n in ast.walk(tree)
              if isinstance(n, ast.Name)
              and isinstance(n.ctx, ast.Load)}
    local = {n.id for n in ast.walk(tree)
             if isinstance(n, ast.Name)
             and isinstance(n.ctx, ast.Store)}
    args = {a.arg for n in ast.walk(tree)
            if isinstance(n, ast.arguments)
            for a in list(n.args) + list(n.kwonlyargs)}
    missing = sorted(
        x for x in loaded
        if x in src_defs and x not in tgt_defs
        and x not in span_defs and x not in local
        and x not in args and not hasattr(builtins, x))
    if missing:
        fail("extract " + name + " needs helper(s) "
             + ", ".join(missing)
             + " absent from target; refusing before any write")


def validate_outputs(files):
    for name, text in files.items():
        try:
            compile(text, name, "exec")
        except SyntaxError as e:
            fail("patched " + name + " does not compile: "
                 + str(e))


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_outputs(out_dir, files, input_dirs, script_name,
                  input_texts=None):
    """Atomic-ish publish: validate, refuse aliasing/stale
    out_dir, write temp sibling, manifest, rename."""
    validate_outputs(files)
    for span_name, span, src_text in _EXTRACTED:
        for fname, ftext in files.items():
            if span in ftext:
                check_span_deps(src_text, span, ftext, span_name)
                break
    out_real = os.path.realpath(out_dir)
    for d in input_dirs:
        d_real = os.path.realpath(d)
        if out_real == d_real or out_real.startswith(
                d_real + os.sep) or d_real.startswith(
                out_real + os.sep):
            fail("out_dir " + out_dir + " aliases input tree "
                 + d + "; refusing to clobber inputs")
        if os.path.exists(out_dir) and os.path.exists(d):
            try:
                if os.path.samefile(out_dir, d):
                    fail("out_dir " + out_dir
                         + " is the same directory as input " + d)
            except OSError:
                pass
    if os.path.isdir(out_dir) and os.listdir(out_dir):
        fail("out_dir " + out_dir + " is not empty; refusing "
             "to mix generations (use a fresh directory)")
    parent = os.path.dirname(out_real) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".port-tmp-", dir=parent)
    try:
        inputs = {k: _sha(v)
                  for k, v in (input_texts or {}).items()}
        for d in input_dirs:
            for fname in ("protocol.py", "session.py",
                          "server.py"):
                p = os.path.join(d, fname)
                if os.path.isfile(p):
                    inputs[d + "/" + fname] = _sha(read_text(p))
        manifest = {
            "script": script_name,
            "inputs": inputs,
            "outputs": {k: _sha(v) for k, v in files.items()},
        }
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(text)
        with open(os.path.join(tmp, "port-manifest.json"), "w",
                  encoding="utf-8", newline="\n") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.write("\n")
        if os.path.isdir(out_dir):
            os.rmdir(out_dir)
        os.rename(tmp, out_real)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    print("patched: " + " ".join(sorted(files)) + " -> "
          + out_dir + " (manifest: port-manifest.json)")
