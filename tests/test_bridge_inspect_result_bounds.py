#!/usr/bin/env python3
"""parse_inspect_result numeric bounds (#107): the bridge
result column is consumer-written free text, but the parse
did unbounded int()/float() on its fields. A digit run past
Python's 4300-digit conversion limit raised a bare
ValueError out of player_resolve_tag, a 400-digit
coordinate parsed to inf and was reported as a live
position, and a non-str row value (SQLite flexible typing:
int/blob) crashed the regex search with TypeError.
Malformed fields now return None; legitimate rows,
including leading-zero oids, still parse.

Audit #643 hardening: every verdict is a counted
raise-based check (plain and -O identical, total
pinned), legit forms pin the full result dict, cap
boundaries are exact pairs, timing is monotonic,
and the non-str/hostile-str matrix is widened.
Scope is the parser contract only; no consumer-path
leg is claimed here. Residual pinned, not fixed:
a unicode decimal digit in nth still parses via
int(), and surrounding whitespace/newline rows parse.

Run: python3 tests/test_bridge_inspect_result_bounds.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.bridge import parse_inspect_result as p  # noqa: E402

CHECKS = 0


def check(cond, msg=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg or "check %d failed" % CHECKS)



def test_legit_rows_still_parse():
    r = p("oid:7ffffffe type:1 "
          "loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0")
    check(r["oid"] == 0x7FFFFFFE and r["type"] == 1)
    check(r["position"] == (28.72, 117.74, 0.0) and r["nth"] == 0)
    check(r == {"oid": 0x7FFFFFFE, "type": 1,
                "area_tag": "TheReachingWoodsSouth",
                "position": (28.72, 117.74, 0.0), "nth": 0})
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(35.0,20.0,-1.5) nth=2")
    check(r["oid"] == 0x1A and r["position"] == (35.0, 20.0, -1.5))
    check(r["nth"] == 2)
    check(r == {"oid": 0x1A, "type": "creature", "area_tag": "A",
                "position": (35.0, 20.0, -1.5), "nth": 2})
    r = p("done: inspect type=area oid:2b tag=A nth=0")
    check(r["oid"] == 0x2B and r["type"] == "area")
    check(r == {"oid": 0x2B, "type": "area", "area_tag": "A",
                "position": None, "nth": 0})
    check(p("oid:1a") == {"oid": 0x1A, "type": None,
                          "area_tag": None, "position": None,
                          "nth": None})
    # Leading zeros are free, however many.
    check(p("oid:" + "0" * 5000 + "1a")["oid"] == 0x1A)
    check(p("oid:1a nth:" + "0" * 5000 + "3")["nth"] == 3)


def test_overlong_int_fields_refused_not_crash():
    check(p("oid:" + "f" * 5000) is None)
    check(p("oid:123456789") is None)  # >32-bit oid
    check(p("oid:1a nth:" + "9" * 5000) is None)
    check(p("oid:1a type:" + "9" * 5000) is None)
    check(p("oid:1a type:-" + "9" * 5000) is None)
    check(p("done: inspect type=creature oid:" + "f" * 5000 +
             " area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=area oid:1a tag=A nth=" +
             "9" * 5000) is None)


def test_nonfinite_or_overlong_coords_refused():
    check(p("oid:1a loc:A:" + "9" * 400 + ":0:0") is None)
    check(p("oid:1a loc:A:1." + "9" * 5000 + ":0:0") is None)
    check(p("done: inspect type=creature oid:1a area=A pos=(" +
             "9" * 400 + ",0,0)") is None)


def test_coord_magnitude_bounded():
    # The 32-char coordinate cap stopped inf, but a
    # 32-digit coordinate is finite: 1e32 parsed and was
    # reported as a live position. An in-area NWN
    # position is a few hundred units at most; past a
    # generous magnitude cap the row is consumer
    # garbage, not a live witness. Boundary still parses.
    r = p("oid:1a loc:A:1000000:-1000000:0 nth:0")
    check(r["position"] == (1000000.0, -1000000.0, 0.0))
    check(p("oid:1a loc:A:" + "9" * 32 + ":0:0") is None)
    check(p("oid:1a loc:A:1000000.01:0:0") is None)
    check(p("oid:1a loc:A:0:0:-1000001") is None)
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(" + "9" * 32 + ",0,0) nth=0") is None)
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,-1000001) nth=0") is None)


def test_non_str_result_refused_not_crash():
    check(p(None) is None)
    check(p("") is None)
    check(p(123) is None)
    check(p(1.5) is None)
    check(p(b"oid:1a") is None)


def test_nth_and_type_must_fit_int32():
    # nth is an object index: NWScript int32. A 10-digit
    # value past int32 cannot be a live witness, however
    # well-formed. type is a closed OBJECT_TYPE set (see
    # the closed-set test below), so int32-edge values
    # refuse there too.
    check(p("oid:1a nth:2147483647")["nth"] == 2147483647)
    check(p("oid:1a nth:2147483648") is None)
    check(p("oid:1a nth:9999999999") is None)
    check(p("oid:1a type:2147483647") is None)
    check(p("oid:1a type:-2147483648") is None)
    check(p("oid:1a type:2147483648") is None)
    check(p("oid:1a type:-2147483649") is None)
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,3) nth=2147483648") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=2147483648") is None)


def test_result_scan_is_bounded():
    # The result column is consumer-written free text; the
    # parse must not scan an unbounded string. A legal row
    # is a few hundred chars (name= included); 8192 is the
    # cap, and an otherwise-valid row past it is refused.
    row = "oid:" + "0" * 8180 + "1a nth:0"
    check(len(row) <= 8192 and p(row)["oid"] == 0x1A)
    check(p("oid:1a nth:0 " + "x" * 9000) is None)
    check(p("x" * 9000 + " oid:1a nth:0") is None)
    # A long-but-legal done row (max-length quoted
    # name=, QuoteName caps at 64) still parses.
    r = p("done: inspect type=creature oid:1a tag=x name=\"" +
          "n" * 64 + "\" area=A pos=(1,2,3) nth=2")
    check(r["oid"] == 0x1A and r["nth"] == 2)


def test_giant_token_does_not_backtrack_quadratically():
    # type=\S+ followed by .*?area= backtracked one char at
    # a time, rescanning the tail each step: an 8k token
    # (inside the length cap) took ~0.5 s, 16k ~1.9 s, and
    # a 5M token extrapolates to hours wedging the tool
    # thread. Anchored tokens refuse in linear time.
    for evil in ("done: inspect type=" + "a" * 8000,
                 "done: inspect type=creature oid:" +
                 "a" * 8000):
        t0 = time.monotonic()
        check(p(evil) is None)
        check(time.monotonic() - t0 < 0.25)
    # The area form refuses a giant tag (nth is optional);
    # it must do so in linear time, not backtrack.
    t0 = time.monotonic()
    check(p("done: inspect type=area oid:1a tag=" +
             "a" * 8000 + " junk") is None)
    check(time.monotonic() - t0 < 0.25)


def test_giant_area_tag_refused_all_forms():
    # The tag/area/loc token was unbounded within the
    # 8192 result cap: an 8000-char tag parsed as a live
    # area_tag in every form. A real area tag is a short
    # toolset identifier; 64 chars is the cap, past it
    # the row is malformed, not a live witness.
    tag64 = "a" * 64
    tag65 = "a" * 65
    r = p(f"done: inspect type=area oid:1a tag={tag64} nth=0")
    check(r["area_tag"] == tag64)
    check(p(f"done: inspect type=area oid:1a tag={tag65} "
             "nth=0") is None)
    r = p(f"done: inspect type=creature oid:1a area={tag64} "
          "pos=(1,2,3)")
    check(r["area_tag"] == tag64)
    check(p(f"done: inspect type=creature oid:1a "
             f"area={tag65} pos=(1,2,3)") is None)
    r = p(f"oid:1a loc:{tag64}:1:2:3 nth:0")
    check(r["area_tag"] == tag64)
    check(p(f"oid:1a loc:{tag65}:1:2:3 nth:0") is None)
    # The pinned giant case, every form.
    giant = "a" * 8000
    check(p(f"done: inspect type=area oid:1a tag={giant}") \
        is None)
    check(p(f"done: inspect type=creature oid:1a "
             f"area={giant} pos=(1,2,3)") is None)
    check(p(f"oid:1a loc:{giant}:1:2:3") is None)


def test_giant_inspect_type_refused():
    # The done-form type token was unbounded within the
    # 8192 result cap (the area tag was capped in the
    # giant-tag fix, the type word was not): an 8000-char
    # type token with a well-formed area/pos tail parsed
    # as a live witness. The consumer vocabulary is short
    # words (longest documented: placeable, 9 chars);
    # 32 chars is the cap, past it the row is malformed.
    type32 = "a" * 32
    type33 = "a" * 33
    # Unknown words refuse at any length now (the
    # closed-set fix); the cap still bounds the scan.
    check(p(f"done: inspect type={type32} oid:1a area=A "
             "pos=(1,2,3) nth=0") is None)
    check(p(f"done: inspect type={type33} oid:1a area=A "
             "pos=(1,2,3) nth=0") is None)
    # Legit vocabulary still parses.
    for word in ("creature", "placeable", "waypoint",
                 "item", "door", "object"):
        r = p(f"done: inspect type={word} oid:1a area=A "
              "pos=(1,2,3)")
        check(r["type"] == word, word)
    # The pinned giant case, refused in linear time.
    giant = "a" * 8000
    t0 = time.monotonic()
    check(p(f"done: inspect type={giant} oid:1a area=A "
             "pos=(1,2,3)") is None)
    check(time.monotonic() - t0 < 0.25)


def test_malformed_result_tokens_refused_not_truncated():
    # The RESULT-form tokens had no field-boundary anchor
    # (the done/area forms got (?=\s|$) in the scan-bound
    # fix, this form did not): a malformed token truncated
    # silently and the row still parsed as a live witness -
    # oid:7ffffffeXYZ presented oid 0x7ffffffe, type:1junk
    # presented type 1 and silently dropped loc/nth,
    # loc ...:3junk presented position z=3.0, nth:0junk
    # presented nth 0. A present-but-malformed field now
    # refuses the row; absent fields (older consumers)
    # still parse as None.
    check(p("oid:7ffffffeXYZ type:1 loc:A:1:2:3 nth:0") \
        is None)
    check(p("oid:abcdZZZ") is None)
    check(p("oid:1a type:1junk loc:A:1:2:3 nth:0") is None)
    check(p("oid:1a type:1 loc:A:1:2:3junk nth:0") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0junk") is None)
    check(p("oid:1a type:1 loc:A:1:2 nth:0") is None)
    check(p("oid:1a nth:-1") is None)
    # Absent optional fields still parse (older consumers).
    r = p("RESULT:oid:0000001a")
    check(r["oid"] == 0x1A and r["type"] is None)
    check(r["position"] is None and r["nth"] is None)
    r = p("oid:1a nth:0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    # Done/area nth: nth=5junk once presented nth 5, then
    # dropped to None (the absent-nth shape). Dropping is
    # the same present-but-malformed silent drop the
    # RESULT-form guard and the done-form oid guard refuse:
    # nth is the duplicate-tag index, so a malformed one
    # must refuse the row, not pose as an older consumer
    # that omitted it. The hunt must also not skip a
    # malformed first nth= and present a later one.
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,3) nth=5junk") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0junk") is None)
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,3) nth=abc") is None)
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,3) nth=-1") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=") is None)
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,3) nth=0junk nth=3") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0junk nth=3") is None)
    # Absent nth (older consumers) still parses as None,
    # with or without trailing fields after pos/tag.
    r = p("done: inspect type=creature oid:1a area=A "
          "pos=(1,2,3) hp=5/5 pc=0")
    check(r["oid"] == 0x1A and r["nth"] is None)
    r = p("done: inspect type=area oid:1a tag=A "
          "creatures=3")
    check(r["oid"] == 0x1A and r["nth"] is None)
    # Refusal stays linear on a giant malformed nth.
    t0 = time.monotonic()
    check(p("done: inspect type=creature oid:1a area=A "
             "pos=(1,2,3) nth=" + "9" * 8000 + "junk") \
        is None)
    check(time.monotonic() - t0 < 0.25)


def test_malformed_done_form_refused_not_partial():
    # The done/area forms are tried first because the
    # RESULT pattern matches their oid: field alone and
    # drops type/area/position/nth - but that guard only
    # held when the done regex matched. A present-but-
    # malformed done field (pos with two coords, a
    # truncated pos, a missing area/tag) made the done
    # regex fail and the RESULT pattern then presented
    # an oid-only partial witness as a live resolve.
    # A malformed oid: in the done form was silently
    # skipped by the area hunt and dropped to None,
    # presenting the rest of the row as fact. A row
    # carrying the done-form marker must parse as a
    # done/area row whole or be refused; absent oid
    # (older consumers) still parses as None.
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2) nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3junk) nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3)XYZ nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=area oid:1a nth=0") is None)
    check(p("done: inspect type=creature oid:1aXYZ tag=x "
             "area=A pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=creature oid: tag=x "
             "area=A pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=area oid:ZZ oid:1a "
             "tag=A nth=0") is None)
    # Absent oid (older consumers) still parses.
    r = p("done: inspect type=creature tag=x area=A "
          "pos=(1,2,3) nth=0")
    check(r["oid"] is None and r["area_tag"] == "A")
    check(r["position"] == (1.0, 2.0, 3.0) and r["nth"] == 0)
    r = p("done: inspect type=area tag=A nth=0")
    check(r["oid"] is None and r["area_tag"] == "A")
    # Plain RESULT rows are unaffected.
    r = p("oid:1a type:1 loc:A:1:2:3 nth:0")
    check(r["oid"] == 0x1A and r["nth"] == 0)


def test_done_area_hunt_does_not_skip_first_label():
    # The done-form area hunt was a plain .*? before
    # area=: a first area= label that did not lead
    # straight to pos= was skipped and a later area=
    # presented instead (area=First area=Second
    # pos=(1,2,3) presented area_tag Second), so the
    # row witnessed a location its first area field
    # never named - the same skip-a-malformed-first-
    # label drop the nth hunt refuses. The first
    # area= label must parse whole (area then pos)
    # or the row is refused.
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=First area=Second pos=(1,2,3) "
             "nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=First junk area=Second pos=(1,2,3) "
             "nth=0") is None)
    # Single area label with fields before it (the
    # documented tag/name/resref run) still parses.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" resref=commoner003 area=Hall "
          "pos=(1,2,3) nth=0")
    check(r["area_tag"] == "Hall" and r["nth"] == 0)


def test_done_hunts_do_not_cross_oid_label():
    # The done/area hunts were tempered against area= and
    # nth= but not oid:: a second oid: label in the hunt
    # region was crossed and dropped (oid:1a oid:2b area=A
    # presented oid 0x1a, first-wins), and an oid: label
    # after pos=/tag= - outside its documented slot right
    # after type= - was crossed by the nth hunt and dropped
    # to None, the absent-oid shape older consumers use.
    # oid is the identity the row witnesses, so a present
    # oid label the slot did not consume must refuse the
    # row, never pose as absent or first-wins.
    check(p("done: inspect type=creature oid:1a oid:2b "
             "area=A pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=creature area=A "
             "pos=(1,2,3) oid:2b nth=0") is None)
    check(p("done: inspect type=creature area=A "
             "pos=(1,2,3) oid:2b") is None)
    check(p("done: inspect type=area tag=A oid:2b "
             "nth=0") is None)
    check(p("done: inspect type=area tag=A oid:2b") \
        is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "oid:2b nth=0") is None)
    # Single oid in its slot, and absent oid (older
    # consumers), still parse in both forms.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) nth=0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("done: inspect type=creature tag=x area=A "
          "pos=(1,2,3) hp=5/5")
    check(r["oid"] is None and r["nth"] is None)
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["oid"] == 0x1A)
    r = p("done: inspect type=area tag=A creatures=3")
    check(r["oid"] is None and r["nth"] is None)


def test_result_duplicate_or_misplaced_labels_refused():
    # The RESULT pattern is sequential with optional
    # fields, so a duplicate or out-of-order label fell
    # outside the match and dropped silently: the row
    # presented a partial witness (oid alone, or oid+type
    # with loc/nth dropped, or nth:0 over a later nth:3),
    # misattributing which object/place it witnessed.
    # A field label the match did not consume refuses
    # the row; this is the RESULT-form twin of the
    # done-form hunt tempering.
    check(p("oid:1a oid:2b type:1 loc:A:1:2:3 nth:0") is None)
    check(p("oid:XYZ oid:1a") is None)
    check(p("RESULT:oid:1a RESULT:oid:2b") is None)
    check(p("oid:1a type:1 type:2 loc:A:1:2:3 nth:0") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 loc:B:4:5:6 nth:0") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 nth:3") is None)
    # Out of documented order: present but unconsumed.
    check(p("oid:1a loc:A:1:2:3 type:1 nth:0") is None)
    check(p("oid:1a nth:0 type:1 loc:A:1:2:3") is None)
    check(p("type:1 oid:1a") is None)
    # Legit rows still parse, including an area tag that
    # spells a field label (inside the consumed loc:
    # field, not a second label) and absent optional
    # fields (older consumers).
    r = p("RESULT:oid:1a type:1 loc:A:1:2:3 nth:0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("oid:1a loc:type:1:2:3")
    check(r["area_tag"] == "type" and r["position"] == (1.0, 2.0, 3.0))
    r = p("oid:1a")
    check(r["oid"] == 0x1A and r["type"] is None)


def test_done_duplicate_fields_refused_not_first_wins():
    # Duplicate identity/position/index labels in the
    # done/area forms parsed first-wins and dropped the
    # second label: tag=First tag=Second presented area
    # tag First, pos=(1,2,3) pos=(9,9,9) presented the
    # first position, and nth=0 nth=7 presented nth 0.
    # Each names which object/place the row witnessed,
    # so a row carrying two values for one field is
    # ambiguous and must refuse, never pick one.
    check(p("done: inspect type=creature oid:1a "
             "tag=First tag=Second area=A "
             "pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) pos=(9,9,9) "
             "nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 nth=7") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) area=B nth=0") is None)
    check(p("done: inspect type=area oid:1a "
             "tag=First tag=Second nth=0") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 nth=7") is None)
    # Single labels, trailing non-identity fields, and
    # absent nth (older consumers) still parse.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) hp=5/5 pc=0 "
          "nth=0")
    check(r["area_tag"] == "A" and r["nth"] == 0)
    check(r["position"] == (1.0, 2.0, 3.0))
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(1,2,3) hp=5/5")
    check(r["nth"] is None)
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["area_tag"] == "A" and r["nth"] == 0)


def test_done_duplicate_type_refused_not_first_wins():
    # type= was missing from the duplicate-field labels:
    # a second type= after the oid slot was crossed by
    # the area hunt and dropped, presenting the first
    # type as fact (type=creature ... type=door
    # presented creature). Type names what kind of
    # object the row witnessed, so two values refuse.
    check(p("done: inspect type=creature oid:1a tag=x "
             "type=door area=A pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) type=door nth=0") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "type=creature nth=0") is None)
    # Single type= still parses in both forms.
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(1,2,3) nth=0")
    check(r["type"] == "creature")
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["type"] == "area")


def test_done_nth_before_area_refused_not_dropped():
    # The area hunt was tempered against area=/oid: but
    # not nth=: a misplaced nth= before area= was crossed
    # by the hunt and dropped to None - the absent-nth
    # shape - even though the row carries an index
    # (nth=3 ... area=A presented nth None). nth names
    # which duplicate-tag object the row witnessed, so a
    # label outside its documented slot after pos=
    # refuses the row, as in the area form (nth before
    # tag already refuses).
    check(p("done: inspect type=creature oid:1a nth=3 "
             "area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "nth=3 area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "name=\"Bob\" nth=3 area=A pos=(1,2,3)") is None)
    # nth in its documented slot, and absent nth (older
    # consumers), still parse.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) hp=5/5 pc=0 nth=3")
    check(r["nth"] == 3 and r["area_tag"] == "A")
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(1,2,3) hp=5/5")
    check(r["nth"] is None)


def test_done_oid_outside_match_span_refused():
    # The oid hunt tempering only guards labels inside
    # the match span: an oid: label after nth= (past the
    # end of the match) or before the done marker was
    # dropped silently. With a slot oid present that is
    # first-wins over a second identity (nth=0 oid:2b
    # presented oid 0x1a); with the slot absent it drops
    # to None, the absent-oid shape older consumers use,
    # though the row carries an identity outside its
    # documented slot right after type=. The duplicate-
    # field check counts type/tag/area/pos/nth over the
    # whole row but never counted oid:. Any oid: label
    # the slot did not consume refuses the row.
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 oid:2b") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 oid:2b") is None)
    check(p("done: inspect type=creature tag=x area=A "
             "pos=(1,2,3) nth=0 oid:2b") is None)
    check(p("done: inspect type=area tag=A nth=0 "
             "oid:2b") is None)
    check(p("oid:2b done: inspect type=creature "
             "oid:1a area=A pos=(1,2,3) nth=0") is None)
    check(p("oid:2b done: inspect type=creature "
             "area=A pos=(1,2,3) nth=0") is None)
    # Single oid in its slot, and absent oid (older
    # consumers), still parse in both forms.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) hp=5/5 pc=0 nth=0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("done: inspect type=creature tag=x area=A "
          "pos=(1,2,3) hp=5/5")
    check(r["oid"] is None and r["nth"] is None)
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["oid"] == 0x1A)
    r = p("done: inspect type=area tag=A creatures=3")
    check(r["oid"] is None and r["nth"] is None)


def test_done_nth_outside_match_span_refused():
    # The nth hunt tempering only guards labels inside
    # the match span, and the duplicate-field check only
    # refuses a second nth=: a single nth= label before
    # the done marker fell outside the span and dropped
    # silently to None, the absent-nth shape older
    # consumers use, though the row carries an index
    # outside its documented slot after pos=/tag=. nth
    # is the duplicate-tag index, so that drop
    # misattributes which object the row witnessed.
    # Any nth= label the slot did not consume refuses
    # the row, mirroring the oid: check above.
    check(p("nth=5 done: inspect type=creature oid:1a "
             "tag=x area=A pos=(1,2,3)") is None)
    check(p("nth=5 done: inspect type=area oid:1a "
             "tag=A") is None)
    check(p("nth=5 done: inspect type=creature tag=x "
             "area=A pos=(1,2,3) hp=5/5") is None)
    check(p("nth=5 done: inspect type=area "
             "tag=A creatures=3") is None)
    # Single nth in its slot, and absent nth (older
    # consumers), still parse in both forms.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) hp=5/5 pc=0 nth=0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("done: inspect type=creature tag=x area=A "
          "pos=(1,2,3) hp=5/5")
    check(r["oid"] is None and r["nth"] is None)
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("done: inspect type=area tag=A creatures=3")
    check(r["oid"] is None and r["nth"] is None)


def test_area_form_area_pos_labels_refused_not_dropped():
    # The area form carries no position: area_tag comes
    # from tag= and position is None. But an area= or
    # pos= label on an area row was crossed by the nth
    # hunt (or sat before the done marker / past nth=)
    # and dropped silently, presenting position None
    # though the row carries a place. Worse, tag= plus
    # a full area=/pos= tail matched the creature done
    # form first, presenting the tail area and dropping
    # tag= - witnessing a different area than the row
    # named. Any area=/pos= label on an area-form row
    # refuses it; neither label is ever consumed there.
    check(p("done: inspect type=area oid:1a tag=A "
             "area=B") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "pos=(1,2,3)") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "area=B pos=(1,2,3)") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 area=B pos=(1,2,3)") is None)
    check(p("area=B done: inspect type=area oid:1a "
             "tag=A") is None)
    check(p("pos=(1,2,3) done: inspect type=area "
             "oid:1a tag=A") is None)
    # Legit area rows, and creature rows carrying their
    # documented area=/pos=, still parse.
    r = p("done: inspect type=area oid:1a tag=A "
          "creatures=3 nth=0")
    check(r["area_tag"] == "A" and r["position"] is None)
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(1,2,3) nth=0")
    check(r["area_tag"] == "A")
    check(r["position"] == (1.0, 2.0, 3.0))


def test_cross_form_nth_label_refused_not_dropped():
    # nth is spelled nth= in the done/area forms and
    # nth: in the RESULT form, but each form only
    # guarded its own spelling: a cross-form label
    # dropped silently - nth:5 on a done/area row
    # presented nth None (or first-wins over nth=0),
    # and nth=5 on a RESULT row presented nth None
    # (or first-wins over nth:0). nth is the
    # duplicate-tag index, so a dropped cross-form
    # index misattributes which object the row
    # witnessed. Neither form ever consumes the other
    # spelling, so any cross-form label refuses.
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth:5") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 nth:5") is None)
    check(p("nth:5 done: inspect type=creature oid:1a "
             "tag=x area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth:5") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 nth:5") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth=5") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "nth=5") is None)
    check(p("nth=5 oid:1a type:1 loc:A:1:2:3") is None)
    check(p("oid:1a nth=5") is None)
    # Each form with its own spelling, and absent nth
    # (older consumers), still parse.
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(1,2,3) nth=5")
    check(r["nth"] == 5)
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["nth"] == 0)
    r = p("oid:1a type:1 loc:A:1:2:3 nth:5")
    check(r["nth"] == 5)
    r = p("oid:1a type:1 loc:A:1:2:3")
    check(r["nth"] is None)


def test_cross_form_type_loc_done_labels_refused():
    # type/loc are spelled type:/loc: in the RESULT
    # form and type=/area=/pos= in the done/area
    # forms, but only nth got the cross-form guard:
    # a type:2 or loc:B:9:9:9 label on a done/area
    # row was crossed by a hunt (or sat before the
    # done marker / past nth=) and dropped silently,
    # presenting the done-form type/area/position
    # though the row carries a second, conflicting
    # type/place. Mirror image on RESULT rows: a
    # trailing (or leading) done-form type=/tag=/
    # area=/pos= label sat outside the match span
    # and dropped, presenting the RESULT fields (or
    # oid alone, type/area/position None) though the
    # row names another type/object/place. Neither
    # form ever consumes the other spelling, so any
    # cross-form witness label refuses.
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 type:2") is None)
    check(p("done: inspect type=creature oid:1a "
             "type:2 tag=x area=A pos=(1,2,3)") is None)
    check(p("type:2 done: inspect type=creature "
             "oid:1a tag=x area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 "
             "loc:B:9:9:9") is None)
    check(p("done: inspect type=creature oid:1a "
             "loc:B:9:9:9 tag=x area=A "
             "pos=(1,2,3)") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) loc:B:9:9:9 "
             "nth=0") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 type:2") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "type:2 nth=0") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 loc:B:9:9:9") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "type=door") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "tag=x") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "area=B") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "pos=(9,9,9)") is None)
    check(p("type=door oid:1a type:1 nth:0") is None)
    check(p("tag=x oid:1a") is None)
    check(p("oid:1a type=door") is None)
    check(p("oid:1a area=B pos=(9,9,9)") is None)
    # Each form with its own spelling still parses,
    # and a RESULT area tag spelling a label inside
    # the consumed span (loc:type:...) stays legal.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) hp=5/5 pc=0 "
          "nth=0")
    check(r["type"] == "creature" and r["area_tag"] == "A")
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["type"] == "area" and r["position"] is None)
    r = p("oid:1a type:1 loc:A:1:2:3 nth:0")
    check(r["type"] == 1 and r["area_tag"] == "A")
    r = p("oid:1a type:1 loc:type:1:2:3 nth:0")
    check(r["area_tag"] == "type")
    r = p("oid:1a loc:loc:1:2:3")
    check(r["area_tag"] == "loc")


def test_alt_spelling_witness_labels_refused_not_dropped():
    # The cross-form guards cover type:/loc:/nth: on
    # done/area rows and type=/tag=/area=/pos=/nth= on
    # RESULT rows, but the remaining witness labels in
    # the opposite punctuation were never guarded:
    # oid= (equals spelling; every form consumes oid:)
    # and tag:/area:/pos: (colon spellings; done/area
    # consume tag=/area=/pos=, RESULT consumes none of
    # them). Each dropped silently in every form -
    # trailing, leading, or crossed by a hunt - so a
    # row carrying a second identity/object/place in
    # that spelling presented the consumed fields (or
    # oid alone) as fact. No form ever consumes these
    # spellings, so any of them refuses the row.
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 oid=2b") is None)
    check(p("oid=2b done: inspect type=creature "
             "area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 oid=2b") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 "
             "tag:Second") is None)
    check(p("done: inspect type=creature oid:1a "
             "tag:Second area=A pos=(1,2,3)") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 area:B") is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "area=A pos=(1,2,3) nth=0 "
             "pos:(9,9,9)") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "nth=0 area:B") is None)
    check(p("done: inspect type=area oid:1a tag=A "
             "pos:(9,9,9) nth=0") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "oid=2b") is None)
    check(p("oid=2b oid:1a") is None)
    check(p("oid:1a tag:Second") is None)
    check(p("oid:1a type:1 loc:A:1:2:3 nth:0 "
             "area:B") is None)
    check(p("oid:1a pos:(9,9,9)") is None)
    # Own spellings still parse in every form, and a
    # RESULT area tag spelling one of these labels
    # inside the consumed loc: field stays legal.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" area=A pos=(1,2,3) hp=5/5 pc=0 "
          "nth=0")
    check(r["oid"] == 0x1A and r["area_tag"] == "A")
    r = p("done: inspect type=area oid:1a tag=A nth=0")
    check(r["type"] == "area" and r["area_tag"] == "A")
    r = p("oid:1a type:1 loc:A:1:2:3 nth:0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("oid:1a loc:tag:1:2:3")
    check(r["area_tag"] == "tag")
    r = p("oid:1a loc:area:1:2:3")
    check(r["area_tag"] == "area")
    r = p("oid:1a loc:pos:1:2:3")
    check(r["area_tag"] == "pos")


def test_area_type_area_pos_tail_without_tag_refused():
    # The area-form area=/pos= refusal only fired when
    # the row also carried tag=: with tag= present the
    # creature done form matched first and the guard
    # refused it, and without area=/pos= the area form
    # matched and its position-label check refused.
    # Omitting tag= slipped between the two: a
    # type=area row with a full area=/pos= tail matched
    # the creature done form and parsed as a live
    # witness with area_tag taken from area= and a
    # position - but the documented area form names
    # itself with tag= and carries no position, and in
    # the creature form area= is the containing area,
    # not the object itself. Presenting area= as the
    # witnessed area misattributes which area the row
    # named. A type=area row that reaches the creature
    # done form always carries area=/pos= (the pattern
    # requires both), so it refuses outright; legit
    # area rows never match that form.
    check(p("done: inspect type=area oid:1a "
             "area=Foo pos=(1,2,3) nth=0") is None)
    check(p("done: inspect type=area "
             "area=Foo pos=(1,2,3)") is None)
    check(p("done: inspect type=area oid:1a "
             "name=\"Foo\" area=Foo pos=(1,2,3) "
             "creatures=3 nth=0") is None)
    # Legit area rows, and creature rows carrying
    # their documented area=/pos=, still parse.
    r = p("done: inspect type=area oid:1a tag=Foo "
          "creatures=3 nth=0")
    check(r["type"] == "area" and r["area_tag"] == "Foo")
    check(r["position"] is None)
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=Foo pos=(1,2,3) nth=0")
    check(r["area_tag"] == "Foo")
    check(r["position"] == (1.0, 2.0, 3.0))


def test_result_done_aux_labels_refused_not_dropped():
    # hp=/pc=/name=/resref=/creatures= are done-form
    # auxiliary labels; the RESULT form never consumes
    # them. Trailing or leading a RESULT row they sat
    # outside the match span and dropped silently,
    # presenting the RESULT fields (or oid alone) as a
    # complete witness though the row carries done-form
    # fields no RESULT consumer writes. No consumed
    # field was misattributed, but the partial witness
    # hid the cross-form row - refuse it, same as the
    # other done-form labels on RESULT rows.
    for lab in ("hp=5/5", "pc=1", "name=\"Bob\"",
                "resref=commoner003", "creatures=3"):
        check(p("RESULT:oid:1a type:1 loc:Hall:1:2:3 "
                 "nth:0 " + lab) is None)
        check(p(lab + " oid:1a type:1 loc:Hall:1:2:3 "
                 "nth:0") is None)
        check(p("oid:1a " + lab) is None)
    # Legit done rows carrying their auxiliary labels
    # still parse, as do plain RESULT rows.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"Bob\" resref=commoner003 area=Hall "
          "pos=(1,2,3) hp=5/5 pc=0 nth=0")
    check(r["oid"] == 0x1A and r["area_tag"] == "Hall")
    r = p("done: inspect type=area oid:1a tag=Hall "
          "creatures=3 nth=0")
    check(r["type"] == "area" and r["area_tag"] == "Hall")
    r = p("oid:1a type:1 loc:Hall:1:2:3 nth:0")
    check(r["oid"] == 0x1A and r["nth"] == 0)
    # A loc: area segment spelling a label contains
    # "=", which no NWN tag does: refused now (see
    # test_equals_in_tag_resref_area_values_refused),
    # superseding the earlier inside-span exemption
    # for this shape.
    check(p("oid:1a type:1 loc:hp=5:1:2:3 nth:0") is None)
    check(p("oid:1a type:1 loc:name=Bob:1:2:3 nth:0") is None)


def test_colon_aux_labels_refused_not_dropped():
    # The auxiliary labels in colon spelling (hp:/pc:/
    # name:/resref:/creatures:) are consumed by no form
    # at all - the done form writes them with =, the
    # RESULT form never writes them. Trailing, leading,
    # or crossed by a hunt they dropped silently on all
    # three forms, presenting the consumed fields as a
    # complete witness though the row carries a second
    # hp/name/etc. in that spelling. Refuse, same as
    # the other alt-spelling labels.
    done = ("done: inspect type=creature oid:1a tag=x "
            "name=\"Bob\" area=Hall pos=(1,2,3) hp=5/5 "
            "pc=0 nth=0")
    area = "done: inspect type=area oid:1a tag=Hall nth=0"
    res = "oid:1a type:1 loc:Hall:1:2:3 nth:0"
    for lab in ("hp:9/9", "pc:1", "name:Eve",
                "resref:commoner003", "creatures:3"):
        check(p(done + " " + lab) is None)
        check(p(lab + " " + done) is None)
        check(p(area + " " + lab) is None)
        check(p(res + " " + lab) is None)
        check(p(lab + " " + res) is None)
    # Legit rows still parse, including =-spelling
    # auxiliary labels on the done/area forms and a
    # RESULT area tag spelling a colon auxiliary label
    # inside the consumed loc: field.
    r = p(done)
    check(r["oid"] == 0x1A and r["area_tag"] == "Hall")
    r = p("done: inspect type=area oid:1a tag=Hall "
          "creatures=3 nth=0")
    check(r["type"] == "area" and r["area_tag"] == "Hall")
    r = p(res)
    check(r["oid"] == 0x1A and r["nth"] == 0)
    r = p("oid:1a type:1 loc:hp:1:2:3 nth:0")
    check(r["area_tag"] == "hp")


def test_duplicate_aux_and_area_hp_pc_refused():
    # Duplicate auxiliary labels were not in the
    # duplicate-field check, so a second hp=/pc=/
    # name=/resref=/creatures= on a done or area row
    # dropped silently wherever it sat, presenting
    # the consumed fields as a complete witness
    # though the row carries two values for one
    # field. And hp=/pc= are creature vitals the
    # area form never writes: on an area row they
    # were crossed by the nth hunt (or sat outside
    # the span) and dropped. Refuse both, same as
    # the other duplicate / cross-form labels.
    done = ("done: inspect type=creature oid:1a tag=x "
            "name=\"Bob\" resref=commoner003 area=Hall "
            "pos=(1,2,3) hp=5/5 pc=0 nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "creatures=3 nth=0")
    for lab in ("hp=9/9", "pc=1", "name=\"Eve\"",
                "resref=commoner004"):
        check(p(done + " " + lab) is None)
        check(p(lab + " " + done) is None)
    check(p(done + " creatures=3 creatures=7") is None)
    check(p(area + " creatures=7") is None)
    check(p("creatures=7 " + area) is None)
    for lab in ("hp=5/5", "pc=0"):
        check(p(area + " " + lab) is None)
        check(p(lab + " " + area) is None)
        check(p("done: inspect type=area oid:1a "
                 "tag=Hall " + lab + " nth=0") is None)
    # Legit rows still parse: single auxiliary
    # labels on the form that writes them.
    r = p(done)
    check(r["oid"] == 0x1A and r["area_tag"] == "Hall")
    r = p(area)
    check(r["type"] == "area" and r["area_tag"] == "Hall")


def test_cross_form_aux_labels_refused_not_dropped():
    # resref= is an object field the area form never
    # writes (area rows carry name=/creatures=/
    # placeables=), and creatures=/placeables= are
    # area counts the non-area done form never
    # writes. A single one on the wrong form was
    # crossed by a hunt (or sat outside the span)
    # and dropped silently, presenting the consumed
    # fields as a complete witness. placeables= was
    # in no guard at all: duplicate, colon-spelling,
    # and RESULT-row placeables= dropped the same
    # way. Refuse all of it; name= on an area row
    # is legit consumer output and stays legal.
    done = ("done: inspect type=creature oid:1a tag=x "
            "name=\"Bob\" resref=commoner003 area=Hall "
            "pos=(1,2,3) hp=5/5 pc=0 nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    for lab in ("creatures=3", "placeables=5"):
        check(p(done + " " + lab) is None)
        check(p(lab + " " + done) is None)
        check(p("done: inspect type=door oid:1a tag=d "
                 "name=\"Door\" resref=nw_door area=Hall "
                 "pos=(1,2,3) locked=1 open=0 " + lab +
                 " nth=0") is None)
    for lab in ("resref=hall001",):
        check(p(area + " " + lab) is None)
        check(p(lab + " " + area) is None)
        check(p("done: inspect type=area oid:1a "
                 "tag=Hall " + lab + " nth=0") is None)
    check(p(area + " placeables=7") is None)
    check(p("placeables=7 " + area) is None)
    check(p(area + " placeables:7") is None)
    check(p(done + " placeables:7") is None)
    res = "oid:1a type:1 loc:Hall:1:2:3 nth:0"
    check(p(res + " placeables=5") is None)
    check(p("placeables=5 " + res) is None)
    check(p(res + " placeables:5") is None)
    # Legit rows still parse, area name= included.
    r = p(done)
    check(r["oid"] == 0x1A and r["area_tag"] == "Hall")
    r = p(area)
    check(r["type"] == "area" and r["area_tag"] == "Hall")
    r = p(res)
    check(r["oid"] == 0x1A and r["nth"] == 0)


def test_type_conditional_labels_refused_not_dropped():
    # dm=/frozen= are creature-only, locked=/open=
    # door-only, locked= also placeable; waypoint/
    # item/object/area and RESULT rows carry none.
    # A wrong-type, duplicate, colon-spelling, or
    # RESULT-row one was crossed by a hunt (or sat
    # outside the span) and dropped silently,
    # presenting the consumed fields as a complete
    # witness. Refuse all of it; right-type singles
    # stay legal.
    def done(t, tail):
        return ("done: inspect type=" + t +
                " oid:1a tag=x name=\"N\" resref=r "
                "area=Hall pos=(1,2,3) " + tail +
                " nth=0")
    creature = done("creature",
                    "hp=5/5 pc=0 dm=0 frozen=0")
    door = done("door", "locked=1 open=0")
    placeable = done("placeable", "locked=1")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    res = "oid:1a type:1 loc:Hall:1:2:3 nth:0"
    for row in (
            done("creature",
                 "hp=5/5 pc=0 dm=0 frozen=0 locked=1"),
            done("creature",
                 "hp=5/5 pc=0 dm=0 frozen=0 open=1"),
            done("door", "locked=1 open=0 dm=1"),
            done("door", "locked=1 open=0 frozen=1"),
            done("placeable", "locked=1 open=1"),
            done("placeable", "locked=1 dm=1"),
            done("placeable", "locked=1 frozen=1"),
            done("waypoint", "dm=1"),
            done("waypoint", "locked=1"),
            done("item", "frozen=1"),
            done("object", "open=1"),
            area + " dm=1", area + " locked=1",
            "open=1 " + area,
            done("creature",
                 "hp=5/5 pc=0 dm=0 dm=1 frozen=0"),
            done("creature",
                 "hp=5/5 pc=0 dm=0 frozen=0 frozen=1"),
            done("door", "locked=1 locked=0 open=0"),
            done("door", "locked=1 open=0 open=1"),
            done("creature", "hp=5/5 pc=0 dm:1 frozen=0"),
            done("door", "locked:1 open=0"),
            res + " dm=1", "frozen=1 " + res,
            res + " locked=1", res + " open:1",
            res + " dm:1"):
        check(p(row) is None, row)
    for row in (creature, door, placeable,
                done("waypoint", ""), area, res):
        check(p(row) is not None, row)


def test_hp_pc_creature_only_labels_refused_not_dropped():
    # hp=/pc= are creature vitals: the consumer
    # writes them only inside its creature branch
    # (rgx_bridge_dm.nss InspectObject), alongside
    # dm=/frozen=. The area form already refused
    # them, but on door/placeable/waypoint/item/
    # object rows one was crossed by a hunt (or sat
    # before the done marker / past nth=) and
    # dropped silently, presenting the consumed
    # fields as a complete witness. Refuse the
    # wrong-type labels wherever they sit; the
    # creature singles stay legal.
    def done(t, tail):
        return ("done: inspect type=" + t +
                " oid:1a tag=x name=\"N\" resref=r "
                "area=Hall pos=(1,2,3) " + tail +
                " nth=0")
    door = done("door", "locked=1 open=0")
    for row in (
            done("door", "locked=1 open=0 hp=5/5"),
            done("door", "pc=1 locked=1 open=0"),
            done("placeable", "locked=1 hp=5/5"),
            done("placeable", "locked=1 pc=0"),
            done("waypoint", "hp=5/5"),
            done("waypoint", "pc=0"),
            done("item", "hp=5/5"),
            done("object", "pc=1"),
            "hp=5/5 " + door,
            door + " pc=1"):
        check(p(row) is None, row)
    for row in (done("creature",
                     "hp=5/5 pc=0 dm=0 frozen=0"),
                door,
                done("placeable", "locked=1"),
                done("waypoint", "")):
        check(p(row) is not None, row)


def test_unknown_type_and_malformed_aux_values_refused():
    # The consumer type vocabulary is a closed set
    # (rgx_bridge_dm.nss InspectObject: creature /
    # door / placeable / waypoint / item, default
    # object; area is the area form), but type=banana
    # parsed as a complete witness. Auxiliary values
    # were likewise unvalidated - none is consumed,
    # so hp=banana pc=7, locked=7, creatures=banana
    # dropped silently. The consumer emits
    # hp=<cur>/<max> ints (cur may be negative),
    # pc=/dm=/frozen=/locked=/open= as 0/1, and
    # creatures=/placeables= as non-negative counts.
    # Refuse unknown types and malformed values
    # wherever they sit; well-formed singles and
    # absent labels (older consumers) stay legal.
    def done(t, tail):
        return ("done: inspect type=" + t +
                " oid:1a tag=x name=\"N\" resref=r "
                "area=Hall pos=(1,2,3) " + tail +
                " nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    creature = done("creature",
                    "hp=5/5 pc=0 dm=0 frozen=0")
    for row in (done("banana", ""),
                done("Creature", ""),
                done("creature2", ""),
                done("creature", "hp=banana pc=0"),
                done("creature", "hp=5 pc=0"),
                done("creature", "hp=5/ pc=0"),
                done("creature", "hp=/5 pc=0"),
                done("creature", "hp=5/5junk pc=0"),
                done("creature", "hp=5/5 pc=7"),
                done("creature", "hp=5/5 pc=0 dm=2"),
                done("creature",
                     "hp=5/5 pc=0 dm=0 frozen=-1"),
                done("door", "locked=7 open=0"),
                done("door", "locked=1 open=banana"),
                done("placeable", "locked=-1"),
                "hp=banana " + creature,
                done("creature", "hp=5/5") + " pc=7",
                area.replace("creatures=3",
                             "creatures=banana"),
                area.replace("placeables=5",
                             "placeables=-3"),
                area.replace("creatures=3 ", "")
                + " creatures=banana"):
        check(p(row) is None, row)
    for row in (creature,
                done("creature",
                     "hp=-5/10 pc=1 dm=1 frozen=1").replace(
                         "resref=r", "resref="),
                done("creature", "hp=0/1 pc=0"),
                done("door", "locked=1 open=0"),
                done("placeable", "locked=0"),
                done("waypoint", ""),
                done("item", ""),
                done("object", ""),
                area,
                area.replace("creatures=3 placeables=5",
                             "creatures=0 placeables=1000")):
        check(p(row) is not None, row)


def test_aux_int_values_must_fit_int32():
    # The aux-value patterns cap at 10 digits, but a
    # 10-digit value past int32 (hp=9999999999/5,
    # creatures=9999999999) still parsed: NWScript
    # ints are int32, and nth/type already refuse
    # past that range. Same bound for hp parts and
    # area counts; hp int32-edge values stay legal
    # (area counts are further bounded by the count
    # loop cap, below).
    def done(t, tail):
        return ("done: inspect type=" + t +
                " oid:1a tag=x name=\"N\" resref=r "
                "area=Hall pos=(1,2,3) " + tail +
                " nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    for row in (done("creature", "hp=9999999999/5 pc=0"),
                done("creature", "hp=5/9999999999 pc=0"),
                done("creature", "hp=-9999999999/5 pc=0"),
                done("creature", "hp=2147483648/5 pc=0"),
                area.replace("creatures=3",
                             "creatures=9999999999"),
                area.replace("placeables=5",
                             "placeables=2147483648")):
        check(p(row) is None, row)
    for row in (done("creature",
                     "hp=2147483647/2147483647 pc=0"),
                done("creature", "hp=-2147483648/5 pc=0"),
                area.replace("creatures=3",
                             "creatures=995")):
        check(p(row) is not None, row)


def test_result_type_oid_sentinel_empty_tag_resref_refused():
    # RESULT type is a GetObjectType value - a single
    # OBJECT_TYPE_* bit (live: type:1 PC, type:64
    # placeable) - but type:0, type:3 (mask), type:32767
    # (OBJECT_TYPE_ALL), and type:-1 parsed as a complete
    # witness. oid:0 and oid:7f000000 (OBJECT_INVALID)
    # likewise presented as a live object in every form,
    # though the consumer writes ObjectToString of a
    # valid object only. Empty tag=/resref= in the done
    # form dropped silently: the consumer resolves by a
    # non-empty tag, and blueprint types always carry a
    # resref - but a PC (creature pc=1) legitimately has
    # no resref, and that row stays legal.
    def done(t, tail, tag="x", resref="r"):
        return ("done: inspect type=" + t +
                " oid:1a tag=" + tag + " name=\"N\" resref=" +
                resref + " area=Hall pos=(1,2,3) " + tail +
                " nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    for row in ("oid:1a type:0 loc:Hall:1:2:3 nth:0",
                "oid:1a type:3 loc:Hall:1:2:3 nth:0",
                "oid:1a type:5 loc:Hall:1:2:3 nth:0",
                "oid:1a type:1024 loc:Hall:1:2:3 nth:0",
                "oid:1a type:-1 loc:Hall:1:2:3 nth:0",
                "oid:1a type:32767 loc:Hall:1:2:3 nth:0",
                "oid:0 type:1 loc:Hall:1:2:3 nth:0",
                "oid:0000 type:1 loc:Hall:1:2:3 nth:0",
                "oid:7f000000 type:1 loc:Hall:1:2:3 nth:0",
                done("creature",
                     "hp=5/5 pc=0 dm=0 frozen=0").replace(
                         "oid:1a", "oid:0"),
                done("creature",
                     "hp=5/5 pc=0 dm=0 frozen=0").replace(
                         "oid:1a", "oid:7f000000"),
                area.replace("oid:1a", "oid:0"),
                area.replace("oid:1a", "oid:7f000000"),
                done("creature", "hp=5/5 pc=0 dm=0 frozen=0",
                     tag=""),
                done("door", "locked=1 open=0", tag=""),
                done("creature", "hp=5/5 pc=0 dm=0 frozen=0",
                     resref=""),
                done("creature", "hp=5/5 dm=0 frozen=0",
                     resref=""),
                done("door", "locked=1 open=0", resref=""),
                done("placeable", "locked=1", resref=""),
                done("waypoint", "", resref=""),
                done("item", "", resref="")):
        check(p(row) is None, row)
    for t in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512):
        r = p("oid:1a type:" + str(t) +
              " loc:Hall:1:2:3 nth:0")
        check(r is not None and r["type"] == t, t)
    for row in ("oid:1a loc:Hall:1:2:3 nth:0",
                done("creature",
                     "hp=5/5 pc=1 dm=0 frozen=0", resref=""),
                done("creature",
                     "hp=5/5 pc=0 dm=0 frozen=0"),
                done("door", "locked=1 open=0"),
                done("object", "", resref=""),
                area):
        check(p(row) is not None, row)


def test_oid_minus_one_name_shape_empty_area_refused():
    # oid:ffffffff is the -1 OBJECT_INVALID form
    # (protocol.py: -1 is the OBJECT_INVALID form), but
    # only 0 / 7f000000 were refused, so it presented
    # as a live object in every form. name= is
    # QuoteName output (rgx_bridge_dm.nss): always
    # double-quoted, embedded quotes stripped, capped
    # at 64 chars - empty name=, unquoted name="Bob", an
    # unterminated quote, quote-junk, and an over-cap
    # quoted name are never legal output, though all
    # parsed. Empty area= / loc:: presented a position
    # with area_tag None for in-world types
    # (creature/door/placeable/waypoint always sit in
    # a tagged area); item/object rows keep the
    # empty-area shape (inventory/store fallback).
    # Label-shaped tag values (tag=hp=5/5, tag=area=X,
    # tag=nth=3, tag=oid:2b) already refuse via the
    # duplicate/unconsumed label checks.
    def done(t, tail, name='"N"', area="Hall", oid="1a"):
        return ("done: inspect type=" + t + " oid:" + oid +
                " tag=x name=" + name + " resref=r area=" +
                area + " pos=(1,2,3) " + tail + " nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    for row in ("oid:ffffffff type:1 loc:Hall:1:2:3 nth:0",
                "oid:FFFFFFFF type:1 loc:Hall:1:2:3 nth:0",
                done("creature", "hp=5/5 pc=0",
                     oid="ffffffff"),
                area.replace("oid:1a", "oid:ffffffff"),
                done("creature", "hp=5/5 pc=0", name=""),
                done("creature", "hp=5/5 pc=0", name="Bob"),
                done("creature", "hp=5/5 pc=0",
                     name='"Maria'),
                done("creature", "hp=5/5 pc=0",
                     name='"Maria"junk'),
                done("creature", "hp=5/5 pc=0",
                     name='"' + "n" * 65 + '"'),
                area.replace('name="Hall"', "name="),
                area.replace('name="Hall"', "name=Hall"),
                done("creature", "hp=5/5 pc=0", area=""),
                done("door", "locked=1 open=0", area=""),
                done("placeable", "locked=1", area=""),
                done("waypoint", "", area=""),
                "oid:1a type:1 loc::1:2:3 nth:0",
                "oid:1a type:8 loc::1:2:3 nth:0",
                "oid:1a type:64 loc::1:2:3 nth:0",
                "oid:1a type:32 loc::1:2:3 nth:0",
                # #257: trigger / area_of_effect / store /
                # encounter / sound are placed in an area
                # the same way, so loc:: refuses for them
                # too; item (2) and absent type below keep
                # the omission shape.
                "oid:1a type:4 loc::1:2:3 nth:0",
                "oid:1a type:16 loc::1:2:3 nth:0",
                "oid:1a type:128 loc::1:2:3 nth:0",
                "oid:1a type:256 loc::1:2:3 nth:0",
                "oid:1a type:512 loc::1:2:3 nth:0"):
        check(p(row) is None, row)
    for row in (done("creature", "hp=5/5 pc=0", name='""'),
                done("creature", "hp=5/5 pc=0",
                     name='"Maria del Mar"'),
                done("creature", "hp=5/5 pc=0",
                     name='"' + "n" * 64 + '"'),
                done("item", "", area=""),
                done("object", "", area=""),
                "oid:1a type:2 loc::1:2:3 nth:0",
                "oid:1a loc::1:2:3 nth:0",
                "oid:fffffffe type:1 loc:Hall:1:2:3 nth:0",
                area):
        check(p(row) is not None, row)


def test_label_shaped_words_inside_quoted_name_parse():
    # name= is QuoteName(GetName(...)) free text: a
    # creature actually named e.g. hp=9/9 or Bob tag=Eve
    # is legal consumer output, but every label scan ran
    # over the quoted content too, so a label-shaped word
    # inside a well-formed quoted name false-refused the
    # row (duplicate/unconsumed/wrong-type/aux checks, and
    # the tempered area/nth hunts could not cross it).
    # The quoted content is name text, not fields: mask it
    # for the label scans. Real fields outside the quotes
    # keep every existing refusal, and a label that exists
    # only inside the name is not consumed as a field.
    def done(name, tail="hp=5/5 pc=0"):
        return ("done: inspect type=creature oid:1a tag=x "
                "name=" + name + " resref=r area=Hall "
                "pos=(1,2,3) " + tail + " nth=0")
    for name in ('"hp=9/9"', '"Bob hp=9/9"', '"tag=Eve"',
                 '"oid:2b"', '"nth=3"', '"area=Eve"',
                 '"name=Eve"', '"locked=1"',
                 '"creatures=3"', '"pos=(9,9,9)"',
                 '"type:2"', '"Bob resref=x pc=1"'):
        r = p(done(name))
        check(r is not None, name)
        check(r["oid"] == 0x1A and r["area_tag"] == "Hall")
        check(r["nth"] == 0 and r["position"] == (1.0, 2.0, 3.0))
    # Area form: same masking, name= stays legal there.
    r = p("done: inspect type=area oid:1a tag=Hall "
          "name=\"hp=5/5 area=Eve\" creatures=3 "
          "placeables=5 nth=0")
    check(r is not None and r["area_tag"] == "Hall")
    # A label only inside the name is not a field: no real
    # nth= means the absent-nth shape, and a fake
    # area=/pos= tail inside the name cannot stand in for
    # the real fields.
    r = p("done: inspect type=creature oid:1a tag=x "
          "name=\"nth=3\" resref=r area=Hall pos=(1,2,3) "
          "hp=5/5 pc=0")
    check(r is not None and r["nth"] is None)
    check(p("done: inspect type=creature oid:1a tag=x "
             "name=\"area=Eve pos=(9,9,9)\" resref=r "
             "hp=5/5 pc=0 nth=0") is None)
    # Real refusals outside the quotes are unchanged:
    # duplicate real hp=, a second real name=, a real
    # wrong-type locked= on a creature, and malformed
    # name shapes carrying a label.
    check(p(done('"hp=9/9"',
                  tail="hp=5/5 hp=6/6 pc=0")) is None)
    check(p(done('"Bob"') + " name=\"Eve\"") is None)
    check(p(done('"locked=0"',
                  tail="hp=5/5 pc=0 locked=1")) is None)
    check(p(done("hp=9/9")) is None)
    check(p(done('"hp=9/9')) is None)
    check(p(done('"' + "n" * 60 + " hp=9/9\"")) is None)


def test_equals_in_tag_resref_area_values_refused():
    # tag=/resref=/area= are GetTag/GetResRef output
    # (rgx_bridge_dm.nss InspectObject): NWN tags and
    # resrefs are toolset identifiers and never contain
    # "=". Only the empty value was refused, so tag=a=b
    # parsed as a complete witness (and on the area form
    # / done area= / RESULT loc: it rode into area_tag
    # as "a=b"); tag=locked=1 refused only incidentally
    # via the wrong-type locked= scan. A present
    # tag/resref/area value containing "=" refuses the
    # row, wherever it sits; legit identifiers and a
    # label-shaped quoted name stay legal.
    def done(tag="Bob", resref="bob001", area="Hall"):
        return ("done: inspect type=creature oid:1a tag="
                + tag + " name=\"Bob\" resref=" + resref
                + " area=" + area
                + " pos=(1,2,3) hp=5/5 pc=0 nth=0")
    for row in (done(tag="a=b"), done(tag="=Bob"),
                done(tag="Bob="), done(tag="="),
                done(resref="a=b"), done(resref="=bob001"),
                done(area="a=b"), done(area="Hall="),
                "done: inspect type=area oid:1a tag=a=b "
                "name=\"Hall\" creatures=3 placeables=5 nth=0",
                "done: inspect type=area oid:1a tag==Hall nth=0",
                "oid:1a type:1 loc:a=b:1:2:3 nth:0",
                "oid:1a type:1 loc:=Hall:1:2:3 nth:0",
                done() + " tag=a=b"):
        check(p(row) is None, row)
    for row in (done(), done(tag="Bob_2", area="Hall_1"),
                "done: inspect type=area oid:1a tag=Hall "
                "name=\"Hall\" creatures=3 placeables=5 nth=0",
                "oid:1a type:1 loc:Hall:1:2:3 nth:0",
                done().replace('name="Bob"',
                               'name="tag=a=b"')):
        check(p(row) is not None, row)


def test_overlong_resref_refused():
    # resref= is GetResRef output: a blueprint resref is
    # at most 16 chars (the consumer hard-refuses a
    # longer resref on spawn/give, rgx_bridge_dm.nss,
    # and the wire resref fields are 16 bytes). It is
    # not consumed into the result, so a 17+-char value
    # was crossed by a hunt and dropped silently,
    # presenting the consumed fields as a complete
    # witness though no consumer writes that shape.
    # Refuse an overlong resref wherever it sits, on
    # every done-form type (a PC/object resref is empty
    # or a real resref, never overlong); exactly 16
    # chars, empty on pc=1/object, and absent resref
    # (older consumers) stay legal.
    def done(t, tail="", resref="r"):
        return ("done: inspect type=" + t +
                " oid:1a tag=x name=\"N\" resref=" + resref +
                " area=Hall pos=(1,2,3) " + tail + " nth=0")
    long17 = "a" * 17
    for row in (done("creature", "hp=5/5 pc=0", long17),
                done("creature", "hp=5/5 pc=1", long17),
                done("door", "locked=1 open=0", long17),
                done("placeable", "locked=1", long17),
                done("waypoint", "", long17),
                done("item", "", long17),
                done("object", "", long17),
                done("creature", "hp=5/5 pc=0", "a" * 64),
                "resref=" + long17 + " " +
                done("creature", "hp=5/5 pc=0").replace(
                    "resref=r ", ""),
                done("creature", "hp=5/5 pc=0").replace(
                    "resref=r ", "") + " resref=" + long17):
        check(p(row) is None, row)
    for row in (done("creature", "hp=5/5 pc=0",
                     "nw_it_mpotion001"),
                done("creature", "hp=5/5 pc=1", ""),
                done("object", "", ""),
                done("creature", "hp=5/5 pc=0").replace(
                    "resref=r ", "")):
        check(p(row) is not None, row)
    # A long resref= word inside a quoted name is name
    # text, not a field (masked before the label scans).
    r = p(done("creature", "hp=5/5 pc=0").replace(
        "name=\"N\"", "name=\"resref=" + long17 + "\""))
    check(r is not None and r["oid"] == 0x1A)


def test_tag_like_charset_and_length_refused():
    # tag=/area=/resref= are GetTag/GetResRef output
    # (rgx_bridge_dm.nss InspectObject): NWN tags and
    # resrefs are toolset identifiers, alphanumeric +
    # underscore, object tags at most 32 chars. Only
    # empty / "=" / overlong-resref values refused, so
    # tag=a:b, tag=a/b, tag=a,b and a 33/100-char tag
    # parsed as a complete witness though no consumer
    # writes that shape (area=/area-form tag=/RESULT
    # loc: rode the same values into area_tag). A
    # present tag/area/resref value outside the
    # identifier charset, or an object tag over 32
    # chars, refuses wherever it sits. Area tags keep
    # the established 64-char cap; exactly-32 object
    # tags, underscore/digit tags, empty resref on
    # pc=1, absent labels, and a label-shaped quoted
    # name stay legal.
    def done(tag="Bob", resref="bob001", area="Hall"):
        return ("done: inspect type=creature oid:1a tag="
                + tag + " name=\"Bob\" resref=" + resref
                + " area=" + area
                + " pos=(1,2,3) hp=5/5 pc=0 nth=0")
    for bad in ("a:b", "a/b", "a,b", "a.b", "a-b",
                "a+b", "a(b)", "a\"b", "a" * 33,
                "a" * 100):
        check(p(done(tag=bad)) is None, bad)
    for row in (done(area="a:b"), done(area="a/b"),
                done(area="a,b"), done(area="a-b"),
                done(resref="a:b"), done(resref="a/b"),
                done(resref="a,b"), done(resref="a-b"),
                "done: inspect type=area oid:1a tag=a:b "
                "nth=0",
                "done: inspect type=area oid:1a tag=a/b "
                "nth=0",
                "oid:1a type:1 loc:a/b:1:2:3 nth:0",
                "oid:1a type:1 loc:a,b:1:2:3 nth:0",
                "oid:1a type:1 loc:a-b:1:2:3 nth:0",
                done() + " tag=a:b"):
        check(p(row) is None, row)
    for row in (done(), done(tag="a" * 32),
                done(tag="RGX_PC2", area="Hall_1"),
                done(tag="dmfi_start_door_merchants"),
                done(area="a" * 64),
                "done: inspect type=area oid:1a tag="
                + "a" * 64 + " nth=0",
                "oid:1a type:1 loc:" + "a" * 64
                + ":1:2:3 nth:0",
                done().replace('name="Bob"',
                               'name="tag=a:b"')):
        check(p(row) is not None, row)


def test_dm_pc_contradiction_and_zero_hp_max_refused():
    # pc=/dm= are GetIsPC/GetIsDM on the same creature
    # (rgx_bridge_dm.nss InspectObject), and GetIsPC is
    # true for a DM avatar (the PC functions target any
    # player, DM included; rgx_bridge_inc.nss finds the
    # DM as the first PC with GetIsDM), so dm=1 pc=0 is
    # a row no consumer writes. hp=<cur>/<max> is
    # GetCurrentHitPoints/GetMaxHitPoints: a creature
    # max is at least 1, so hp=5/0, hp=0/0, and
    # hp=-5/0 parsed as a complete witness though the
    # denominator is impossible (hp=5/-1 already
    # refused by shape). Refuse both wherever the
    # labels sit. Current over max stays legal:
    # temporary hitpoints push GetCurrentHitPoints
    # above GetMaxHitPoints. Dead/dying cur (negative,
    # zero) with a real max, dm=1 pc=1, absent pc=
    # (older consumers), and the same words inside a
    # quoted name stay legal.
    def done(tail):
        return ("done: inspect type=creature oid:1a "
                "tag=x name=\"N\" resref=r area=Hall "
                "pos=(1,2,3) " + tail + " nth=0")
    creature = done("hp=5/5 pc=0 dm=0 frozen=0")
    for row in (done("hp=5/5 pc=0 dm=1 frozen=0"),
                done("hp=5/5 dm=1 pc=0"),
                "dm=1 " + done("hp=5/5 pc=0"),
                done("hp=5/5 pc=0") + " dm=1",
                done("hp=5/0 pc=0 dm=0"),
                done("hp=0/0 pc=0 dm=0"),
                done("hp=-5/0 pc=0 dm=0"),
                done("hp=5/000 pc=0 dm=0"),
                "hp=5/0 " + creature.replace("hp=5/5 ", ""),
                creature.replace("hp=5/5 ", "") + " hp=5/0"):
        check(p(row) is None, row)
    for row in (creature,
                done("hp=5/5 pc=1 dm=1 frozen=0").replace(
                    "resref=r", "resref="),
                done("hp=5/5 dm=1 frozen=0").replace(
                    "resref=r", "resref="),
                done("hp=10/5 pc=0 dm=0"),
                done("hp=-5/5 pc=0 dm=0"),
                done("hp=0/5 pc=0 dm=0"),
                done("hp=5/001 pc=0 dm=0"),
                done("hp=5/5 pc=1 dm=0").replace(
                    "resref=r", "resref=").replace(
                    "name=\"N\"",
                    "name=\"dm=1 pc=0 hp=5/0\"")):
        check(p(row) is not None, row)


def test_area_form_nonzero_nth_refused():
    # DoDmInspect (rgx_bridge_dm.nss) reaches the area
    # branch only when no object matched and the
    # requested nth is 0 - a nonzero nth with no object
    # match refuses before the area lookup - and the
    # area row writes nth=0 literally. A nonzero area
    # nth= parsed as a complete witness and rode into
    # the result, misattributing which match the row
    # witnessed though no consumer writes it. Refuse
    # it; nth=0 (leading zeros included), absent nth=
    # (older consumers), a nonzero nth on the creature
    # done form, and the same words inside a quoted
    # name stay legal.
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=2 ")
    for row in (area + "nth=5",
                area + "nth=1",
                area + "nth=0005",
                area + "nth=2147483647"):
        check(p(row) is None, row)
    for row in (area + "nth=0",
                area + "nth=000",
                area.rstrip(),
                area.replace("name=\"Hall\"",
                             "name=\"nth=5\"") + "nth=0",
                "done: inspect type=creature oid:1a "
                "tag=x area=Hall pos=(1,2,3) nth=5"):
        check(p(row) is not None, row)


def test_area_counts_over_count_loop_cap_refused():
    # The DoDmInspect area count loop
    # (rgx_bridge_dm.nss) stops at nSeen < 1000 and
    # counts every object in the area toward nSeen,
    # with creatures/placeables as subsets, so each
    # count and their sum are at most 1000. Past
    # that - creatures=1001, placeables=1001, a pair
    # summing over - parsed as a complete witness
    # though no consumer writes it. Refuse it; the
    # boundary 1000 (either count alone, or a pair
    # summing to it, leading zeros included), absent
    # counts (older consumers), and the same words
    # inside a quoted name stay legal.
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" ")
    for row in (area + "creatures=1001 placeables=0 nth=0",
                area + "creatures=0 placeables=1001 nth=0",
                area + "creatures=600 placeables=401 nth=0",
                area + "creatures=1000 placeables=1 nth=0",
                area + "creatures=0001001 placeables=0 nth=0",
                area + "creatures=2147483647 placeables=0 nth=0",
                area + "placeables=1001 nth=0"):
        check(p(row) is None, row)
    for row in (area + "creatures=1000 placeables=0 nth=0",
                area + "creatures=0 placeables=1000 nth=0",
                area + "creatures=600 placeables=400 nth=0",
                area + "creatures=01000 placeables=000 nth=0",
                area + "creatures=1000 nth=0",
                area + "nth=0",
                area.replace("name=\"Hall\"",
                             "name=\"creatures=1001\"")
                + "creatures=3 placeables=2 nth=0"):
        check(p(row) is not None, row)


def test_pc_with_nonempty_resref_refused():
    # resref= is GetResRef(oObj) and pc= is GetIsPC
    # (rgx_bridge_dm.nss): a PC/DM avatar has no
    # blueprint, so its resref is always empty - the
    # empty-resref carve-out for pc=1 already relies
    # on that. The converse was not refused: pc=1
    # (dm=0 or dm=1) with a real resref parsed as a
    # complete witness though no consumer writes it.
    # Refuse it; pc=1 with resref= empty (or absent,
    # older consumers), pc=0 with a real resref, and
    # the same words inside a quoted name stay legal.
    def done(tail, resref="r", name='"N"'):
        return ("done: inspect type=creature oid:1a "
                "tag=x name=" + name + " resref=" + resref +
                " area=Hall pos=(1,2,3) " + tail + " nth=0")
    for row in (done("hp=5/5 pc=1 dm=0 frozen=0",
                     resref="commoner003"),
                done("hp=5/5 pc=1 dm=1 frozen=0"),
                done("hp=5/5 pc=1")):
        check(p(row) is None, row)
    for row in (done("hp=5/5 pc=1 dm=0 frozen=0",
                     resref=""),
                done("hp=5/5 pc=1 dm=1 frozen=0",
                     resref=""),
                done("hp=5/5 pc=0 dm=0 frozen=0",
                     resref="commoner003"),
                done("hp=5/5 dm=0 frozen=0"),
                ("done: inspect type=creature oid:1a "
                 "tag=x name=\"N\" area=Hall pos=(1,2,3) "
                 "hp=5/5 pc=1 dm=0 frozen=0 nth=0"),
                done("hp=5/5 pc=1 dm=0 frozen=0",
                     resref="",
                     name='"resref=commoner003"'),
                done("hp=5/5 pc=0 dm=0 frozen=0",
                     name='"pc=1"')):
        check(p(row) is not None, row)


def test_dm_with_nonempty_resref_refused():
    # dm= is GetIsDM (rgx_bridge_dm.nss): a DM avatar
    # has no blueprint, so its resref is always empty,
    # the same fact the pc=1 refusal above relies on.
    # But that refusal keyed on pc=1 only, so dm=1
    # with pc= absent and a real resref parsed as a
    # complete witness though no consumer writes it -
    # and, incoherently, dm=1 with pc= absent and
    # resref= empty refused, leaving absent resref=
    # the only legal DM shape. Refuse dm=1 with a
    # nonempty resref= wherever the labels sit, and
    # let dm=1 keep resref= empty (or absent, older
    # consumers) with pc=1 or pc= absent; dm=1 pc=0
    # stays refused by the contradiction check, pc=0
    # keeps its real resref, absent dm= / dm=0 with a
    # real resref and the same words inside a quoted
    # name stay legal.
    def done(tail, resref="r", name='"N"'):
        return ("done: inspect type=creature oid:1a "
                "tag=x name=" + name + " resref=" + resref +
                " area=Hall pos=(1,2,3) " + tail + " nth=0")
    for row in (done("hp=5/5 dm=1 frozen=0",
                     resref="commoner003"),
                done("hp=5/5 dm=1 frozen=0"),
                "dm=1 " + done("hp=5/5 frozen=0"),
                done("hp=5/5 frozen=0") + " dm=1",
                done("hp=5/5 pc=0 dm=1 frozen=0",
                     resref="")):
        check(p(row) is None, row)
    for row in (done("hp=5/5 dm=1 frozen=0",
                     resref=""),
                done("hp=5/5 pc=1 dm=1 frozen=0",
                     resref=""),
                ("done: inspect type=creature oid:1a "
                 "tag=x name=\"N\" area=Hall pos=(1,2,3) "
                 "hp=5/5 dm=1 frozen=0 nth=0"),
                done("hp=5/5 pc=0 dm=0 frozen=0",
                     resref="commoner003"),
                done("hp=5/5 pc=0 frozen=0"),
                done("hp=5/5 dm=0 frozen=0"),
                done("hp=5/5 frozen=0"),
                done("hp=5/5 dm=1 frozen=0",
                     resref="",
                     name='"resref=commoner003"'),
                done("hp=5/5 pc=0 dm=0 frozen=0",
                     name='"dm=1"')):
        check(p(row) is not None, row)


def test_uppercase_resref_refused():
    # resref= is GetResRef output: a blueprint resref
    # is lowercase [a-z0-9_], at most 16 chars - the
    # lowercase-only half of the tag-like pair. The
    # shared tag/resref/area charset allowed A-Z, so
    # resref=Commoner003 parsed as a complete witness
    # though GetResRef never writes an uppercase
    # letter. Refuse an uppercase resref wherever it
    # sits, on every done-form type; lowercase and
    # exactly-16 resrefs, empty on pc=1/object,
    # absent resref (older consumers), mixed-case
    # tag=/area=, and the same word inside a quoted
    # name stay legal.
    def done(t, tail="", resref="r", name='"N"'):
        return ("done: inspect type=" + t +
                " oid:1a tag=Bob_2 name=" + name +
                " resref=" + resref +
                " area=TheReachingWoodsSouth"
                " pos=(1,2,3) " + tail + " nth=0")
    for row in (done("creature", "hp=5/5 pc=0",
                     "Commoner003"),
                done("creature", "hp=5/5 pc=0",
                     "COMMONER003"),
                done("creature", "hp=5/5 pc=0",
                     "commoner00A"),
                done("door", "locked=1 open=0",
                     "NW_Door"),
                done("placeable", "locked=1", "Hall001"),
                done("waypoint", "", "Wp001"),
                done("item", "", "NW_IT_MPOTION001"),
                done("object", "", "Store001"),
                "resref=Commoner003 " +
                done("creature", "hp=5/5 pc=0").replace(
                    "resref=r ", ""),
                done("creature", "hp=5/5 pc=0").replace(
                    "resref=r ", "") +
                " resref=Commoner003"):
        check(p(row) is None, row)
    for row in (done("creature", "hp=5/5 pc=0",
                     "commoner003"),
                done("creature", "hp=5/5 pc=0",
                     "nw_it_mpotion001"),
                done("creature", "hp=5/5 pc=1", ""),
                done("object", "", ""),
                done("creature", "hp=5/5 pc=0").replace(
                    "resref=r ", ""),
                done("creature", "hp=5/5 pc=0",
                     name='"resref=Commoner003"')):
        check(p(row) is not None, row)


def test_unknown_uppercase_and_bare_tokens_refused():
    # #255/#256: every label scan enumerated known
    # lowercase labels only, and the forms were found
    # with re.search over tempered hunts, so an
    # uppercase/mixed-case or unknown label, and bare
    # non-label words (prefix, hunt region, trailing,
    # a second done marker), dropped silently and the
    # row parsed as a complete witness. The consumer
    # vocabulary is closed (rgx_bridge_dm.nss
    # InspectObject + area form; RESULT form in
    # bridge.py), so any token outside it refuses.
    done = ("done: inspect type=creature oid:1a tag=x "
            "name=\"Bob\" resref=commoner003 area=Hall "
            "pos=(1,2,3) hp=5/5 pc=0 nth=0")
    area = ("done: inspect type=area oid:1a tag=Hall "
            "name=\"Hall\" creatures=3 placeables=5 nth=0")
    res = "oid:1a type:1 loc:Hall:1:2:3 nth:0"
    for row in (
            # #255 uppercase / mixed-case / unknown labels
            done + " HP=9/9", done + " Pc=1", done + " DM=1",
            done + " HP:9/9", done + " HP=9/9 HP=1/1",
            done + " level=20", done + " foo=bar",
            "level=20 " + done,
            done.replace("pos=(1,2,3)",
                         "pos=(1,2,3) level=20"),
            done + " OID:2b", done + " TYPE=door",
            done + " TAG=Second",
            res + " HP=9/9", res + " level=20",
            "level=20 " + res,
            area + " CREATURES=7", area + " level=20",
            # #256 bare words: prefix / hunt / trailing /
            # second marker, all three forms
            "refused: no such target " + done,
            done + " and then some words",
            done.replace("pos=(1,2,3) hp=5/5",
                         "pos=(1,2,3) banana split hp=5/5"),
            done + " done: inspect",
            "garbage " + res + " trailing words",
            res + " trailing",
            area + " trailing words",
            "garbage " + area):
        check(p(row) is None, row)
    # Legit rows still parse: all three forms, a
    # label-shaped / bare-word quoted name (masked),
    # a RESULT loc: area tag spelling a label, and
    # absent optional labels (older consumers).
    for row in (done, area, res,
                "RESULT:" + res,
                done.replace('name="Bob"',
                             'name="HP=9/9 banana level=20"'),
                "oid:1a type:1 loc:hp:1:2:3 nth:0",
                "done: inspect type=creature tag=x "
                "area=Hall pos=(1,2,3)",
                "oid:1a"):
        check(p(row) is not None, row)


def test_audit643_boundaries_and_hostile_matrix():
    # Exact scan-cap pair: 8192 parses, 8193 refuses.
    row = "oid:" + "0" * (8192 - len("oid:1a nth:0")) + "1a nth:0"
    check(len(row) == 8192)
    check(p(row) == {"oid": 0x1A, "type": None, "area_tag": None,
                     "position": None, "nth": 0})
    check(p("0" + row) is None)
    # Coordinate magnitude edges on every axis/sign.
    check(p("oid:1a loc:A:-1000000:1000000:1000000")["position"]
          == (-1000000.0, 1000000.0, 1000000.0))
    check(p("oid:1a loc:A:0:0:1000001") is None)
    check(p("oid:1a loc:A:0:-1000001:0") is None)
    # Non-str matrix widened; str subclass parses fully.
    for bad in (True, False, [], {}, object(), 1j):
        check(p(bad) is None, repr(type(bad)))
    class Row(str):
        pass
    check(p(Row("oid:1a")) == {"oid": 0x1A, "type": None,
                               "area_tag": None, "position": None,
                               "nth": None})
    # Hostile strings refuse; residuals pinned visible.
    check(p("oid:1a\ud800") is None)
    check(p("oid:\uff11\uff12") is None)
    check(p("oid:1a\x00") is None)
    check(p("oid:1a nth:\u0663")["nth"] == 3)
    check(p(" oid:1a ")["oid"] == 0x1A)
    check(p("oid:1a\nnth:0")["nth"] == 0)
    # Key set is exactly the five witness fields.
    check(sorted(p("oid:1a")) == ["area_tag", "nth", "oid",
                                  "position", "type"])


EXPECTED_CHECKS = 721

if __name__ == "__main__":
    test_legit_rows_still_parse()
    test_overlong_int_fields_refused_not_crash()
    test_nonfinite_or_overlong_coords_refused()
    test_coord_magnitude_bounded()
    test_non_str_result_refused_not_crash()
    test_nth_and_type_must_fit_int32()
    test_result_scan_is_bounded()
    test_giant_token_does_not_backtrack_quadratically()
    test_giant_area_tag_refused_all_forms()
    test_giant_inspect_type_refused()
    test_malformed_result_tokens_refused_not_truncated()
    test_malformed_done_form_refused_not_partial()
    test_done_area_hunt_does_not_skip_first_label()
    test_done_hunts_do_not_cross_oid_label()
    test_result_duplicate_or_misplaced_labels_refused()
    test_done_duplicate_fields_refused_not_first_wins()
    test_done_duplicate_type_refused_not_first_wins()
    test_done_nth_before_area_refused_not_dropped()
    test_done_oid_outside_match_span_refused()
    test_done_nth_outside_match_span_refused()
    test_area_form_area_pos_labels_refused_not_dropped()
    test_cross_form_nth_label_refused_not_dropped()
    test_cross_form_type_loc_done_labels_refused()
    test_alt_spelling_witness_labels_refused_not_dropped()
    test_area_type_area_pos_tail_without_tag_refused()
    test_result_done_aux_labels_refused_not_dropped()
    test_colon_aux_labels_refused_not_dropped()
    test_duplicate_aux_and_area_hp_pc_refused()
    test_cross_form_aux_labels_refused_not_dropped()
    test_type_conditional_labels_refused_not_dropped()
    test_hp_pc_creature_only_labels_refused_not_dropped()
    test_unknown_type_and_malformed_aux_values_refused()
    test_aux_int_values_must_fit_int32()
    test_result_type_oid_sentinel_empty_tag_resref_refused()
    test_oid_minus_one_name_shape_empty_area_refused()
    test_label_shaped_words_inside_quoted_name_parse()
    test_equals_in_tag_resref_area_values_refused()
    test_overlong_resref_refused()
    test_tag_like_charset_and_length_refused()
    test_dm_pc_contradiction_and_zero_hp_max_refused()
    test_area_form_nonzero_nth_refused()
    test_area_counts_over_count_loop_cap_refused()
    test_pc_with_nonempty_resref_refused()
    test_dm_with_nonempty_resref_refused()
    test_uppercase_resref_refused()
    test_unknown_uppercase_and_bare_tokens_refused()
    test_audit643_boundaries_and_hostile_matrix()
    if CHECKS != EXPECTED_CHECKS:
        raise AssertionError("check count %d != pinned %d"
                             % (CHECKS, EXPECTED_CHECKS))
    print("test_bridge_inspect_result_bounds: PASS (%d checks)"
          % CHECKS)
