# Identify witness recipe (#105 desk pin, Dec 18 2026)

Census: identify PARTIAL (11 partial of 55). Lore route
live PASS 2026-12-15 (seat 8800, saved .bic Identified=1);
store-identify control owed (silent at Piotr). This pin
closes the desk witness-surface gap only; the row flips
only on the live store-control evidence below. Pick
pocket (same tracker) is untouched by this pin.

## Verdict: two distinct verbs, neither new

- Lore: `player_examine` on an item, wire (6, 5). The
  handler resolves the target, type 6 runs
  `CNWSCreature::UseLoreOnItem` (the lore/identify
  roll) server-side, then sends ItemData (0x1B, 0x02)
  (INTERACT.md examine pass). Examine is the fire and
  the reply in one verb.
- Store: `player_store` action `identify`, wire (7, 7),
  OBJECTID item -> `PayToIdentifyItem` (INTERACT.md
  store pass). The store is implicit (open server-side
  via script/dialog; no client open verb).

## Gap closed desk-side

Store identify was fire-and-forget: the tool returned
instantly and told the caller to witness gold/item
state, so any feedback/reply/repository delta landed
after the result and was unattributable, and own gold
is readable on no surface. Now
`store_identify_witnessed` waits the full window and
brackets it: new server texts with feedback ids/names,
new (7, x) store replies, new examine panels,
non-ambient message-kind delta, and repository item
presence per tag before/after. `success` is always
None in the result: traffic is attributable, but it is
not an identified-state witness.

The lore panel carried only an unstructured string
scan. Item panels now parse to a structured `panel`
dict (target oid, strings with body offsets,
`identified_state: "undecoded"` -- no captured ItemData
fixture pins a flag offset and none is invented), and
`examine_witnessed` diffs panel strings against the
previous reply for the same target
(`strings_changed` / `strings_added` /
`strings_removed`; None when this reply is the
baseline). A lore pass flips the name/description
strings; that flip, in one tool result, is the
readable witness.

## Live legs still owed (in order)

1. Lore re-confirm (optional, already PASS once):
   baseline `player_examine` on an unidentified item,
   then examine again with Lore ranks to pass; witness
   = strings flip in the second result, confirmed
   Identified=1 in the saved character after logout.
   Capture the raw ItemData body from the result --
   it is the fixture that can pin the flag offset.
2. Store control (the owed leg): store open
   server-side with identify service enabled, item in
   inventory, gold for the fee. Fire
   `player_store {action: identify, item_id}` and
   record the full bracket. Pass = Identified flips
   in the saved character after logout AND gold drops
   by the fee (the .bic diff, tools/gff_dump.py
   checklist in docs/save-export-logout-last.md).
   Silence alone decides nothing: no store open,
   insufficient gold, already identified and wrong oid
   are all silent candidates -- the bracket plus the
   .bic diff separates them.
3. Pin whatever the first store fire generates
   (feedback id, reply minor, repository delta) into
   FEEDBACK_NAMES / the parsers from the captured
   bracket, observed-ids-only as usual.

Raw (5, 1) logging on throughout. Census count
unchanged by this pin (40/11/2/2); flip identify
partial->works only on the dated store-control
evidence, with recount arithmetic stated.
