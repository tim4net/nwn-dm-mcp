# Save/export (#129) — logout-last recipe, desk pass 2026-12-16

Desk-side only: no seat driven, nothing deployed, installed,
or restarted. Census unchanged: 55 = 36 works / 13 partial /
4 missing / 2 not exercised (`docs/census.md` at main
`aaa3311`). Save/export stays PARTIAL until the live
evidence below lands; this doc pins the exact fire order so
the authorized deploy/witness window spends no time
re-deriving it, and so no witness leg is destroyed by an
early logout.

## Audit of the remaining rows (main `aaa3311`, code read)

- **Save/export (logout only)** — no `player_export`,
  `player_save`, or DM export tool exists in
  `src/nwn_dm_mcp/server.py` (full tool registry read).
  The only save-shaped player verbs are `player_create`
  (upload, then clean disconnect saves to vault) and
  `player_disconnect` (empty input schema; reply warns the
  server reaps the vanished session after ~75-95 s and an
  immediate same-key reconnect may be refused until then).
  INTERACT.md (persistence census, 2026-12-06) already
  pins the module side: no scripted
  `ExportSingleCharacter` route anywhere in the live
  module, rest does not save, death does not save, spike
  autosave disabled, DM wand export is the only
  non-logout writer. What is missing for the flip is the
  dated `.bic` diff evidence, not another contract note.
- **Knockdown/disarm (refusal-path only)** — builders and
  tool are complete: `player_use_feat {feat: knockdown |
  improved_knockdown | disarm | improved_disarm,
  object_id, subfeat?, timeout?}` (wire 6/06,
  `build_input_use_feat`: WORD feat, WORD subfeat, OBJECTID
  target, Vec3 only for an OBJECT_INVALID target; ids
  23/17/9/16). Byte asserts exist in
  `tests/test_missing_verbs.py`. Nothing desk-side is
  missing; the row needs a valid hostile target, the feat
  on the sheet, and an effect witness ((18,x) combat chat
  plus prone / weapon-dropped state). Refusal feedback
  does not flip it.
- **Taunt (refusal feedback only)** — same shape:
  `player_use_skill {skill: taunt, object_id, subskill?,
  x?, y?, z?, timeout?}` (wire 6/07, `build_input_use_skill`:
  BYTE skill 18, BYTE subskill, OBJECTID, Vec3 always
  read). Needs Taunt ranks plus a valid hostile target;
  witness is success feedback plus target behaviour / AC
  effect, not refusal.

So of the three, only save/export has a desk-closable
piece: the logout-last ordering below. The hostile rows
are staging-complete and wait on the same live window;
re-specifying them would be polish past witness
completeness.

## The logout-last rule

Every `.bic`-witnessed leg in a seat batch (cast slot
spend, memorize/rest Ready flags, identify, heal-kit
consumption, SLA flags) reads the vault file that only
`player_disconnect` writes. Therefore, in any batch:

1. Capture every in-world witness first (stream, feedback,
   combat chat, perception). Logout ends the session and
   the ~75-95 s reap window blocks same-key reconnect, so
   a leg discovered missing after disconnect costs a full
   reap plus re-login, and its pre-logout state is gone.
2. `player_disconnect {}` is the LAST player verb of the
   batch. Nothing is queued after it on that seat.
3. Wait out the reap window before reading the vault or
   reconnecting the same key; record disconnect time and
   vault file mtime — they should match to the second
   (the 2026-12-06 vault evidence shape).

## Fire recipe (authorized window, one rig seat)

Baseline, before login:

1. Operator-side, copy the seat character vault `.bic`
   aside; record sha256 and mtime. Dump it:
   `python3 tools/gff_dump.py <baseline.bic> baseline.txt`.
2. `player_connect` with the rig character; confirm
   in-world with `player_status {}`. Record the vault
   list entry naming the character.

Negative control (proves no mid-session writer):

3. Make one known, reversible mutation with an in-world
   witness: pick up or drop a known item
   (`player_inventory {action: read}` before and after;
   `player_pickup` / `player_inventory {action: drop}`),
   or memorize a spell (`player_memorize`) on a caster
   sheet. One mutation family per leg.
4. Without disconnecting, re-check the vault `.bic`
   operator-side: sha256 and mtime must be unchanged from
   step 1. Rest (`player_rest {}`) may be added here as a
   second negative leg — rest completion witnessed by
   feedback, vault still unchanged. Any change here
   falsifies the logout-only contract; stop and record it
   instead of proceeding.

Logout and diff (the flip evidence):

5. Final in-world reads: `player_inventory {action: read}`,
   `player_status {}`. Then `player_disconnect {}` —
   last verb, per the rule above.
6. Wait past the reap window. Copy the vault `.bic`
   again; record sha256 and mtime; dump with
   `tools/gff_dump.py` and diff against `baseline.txt`.
7. The diff must show exactly the step-3 mutation family:
   inventory list change for the pickup/drop leg, or
   memorized-spell / Ready state for the memorize/rest
   leg. Record which surface carries location (vault
   `.bic` field vs the module location record) from the
   diff itself — do not assume either. Unrelated field
   churn is named, not silently accepted.
8. Reconnect the same character (`player_connect` +
   `player_status {}`) and confirm the mutated state is
   what loads (inventory read / memorized state), closing
   the round trip. Disconnect again last if the batch
   ends here.

## Flip bar and failure legs

Flip save/export partial->works only with all of: dated
negative control (step 4, vault byte-identical
mid-session), dated logout diff showing the known
mutation (step 7), and reload confirmation (step 8), in
the same PR that updates `docs/census.md` with recount
arithmetic. This flip moves one row partial->works; the
resulting census depends on any other flips landed in the
same window (from the 36/13 floor: 36/13 -> 37/12 if this
flip lands alone, 37/12 -> 38/11 if it is the second flip
in the window, and so on cumulatively, order-independent).
The census row then states the supported contract:
logout-only persistence via `player_disconnect`, no
mid-session export verb, reap wait before reconnect.

Failure legs worth one fire each if the window allows:
disconnect with no mutation (diff should be empty or
named churn only); immediate reconnect inside the reap
window (expect refusal, record the exact reply); death
without logout (vault unchanged — already pinned
desk-side, live-confirm only if a death leg is staged
anyway).

## Batch 0 desk pin (#280, 2026-12-18 Lane A)

Split from #129; census unchanged at 55 = 40 works /
11 partial / 2 missing / 2 not exercised (main
`cae5413`). This pin flips nothing; it makes the owed
logout .bic diff executable in one shot. The Dec 16
mutation leg failed (drop not persisted clean, #129
comment cited in #280), so the live leg below is
still owed in full — negative control, logout diff,
reload — and #280 stays open for it.

Verdict, from in-repo evidence only: no mid-session
export verb exists (no player_export / player_save /
DM export tool; no scripted ExportSingleCharacter
route in-module per INTERACT.md). The supported
contract is logout-only persistence via
player_disconnect, reap wait before same-key
reconnect. Flip is documented-contract plus the
dated .bic diff evidence, or an export verb landing.

Witness-surface gap found and closed desk-side:
tools/gff_dump.py rendered every List as count plus
element field names only, so the checklist families
below were invisible or ambiguous in a dump diff —
ItemList / Equip_ItemList named no item (a
StackSize-only mutation left the dump identical),
and ClassList nested MemorizedListN / KnownListN
Spell and Ready never rendered. Now every list
element renders one diffable line with its direct
field values, nested lists inline. Item VarTable
renders count only: its entries carry owner stamps
(docs/bic-dumps/DIFF-NOTES.md hygiene rule), so
stamp names/values never reach a dump. Pins:
tests/test_save_export_witness_surface.py.

.bic diff checklist (exact fields, baseline dump vs
post-logout dump; one mutation family per leg):

- Inventory: ItemList and Equip_ItemList element
  lines — Tag, TemplateResRef, StackSize, Charges,
  Identified. Pickup/drop must add/remove exactly
  the known Tag line; stack use must change exactly
  that StackSize/Charges.
- Location: AreaId, XPosition, YPosition,
  ZPosition, XOrientation, YOrientation,
  ZOrientation, NWNX_POS. Record from the diff
  which of these move on logout after a known walk
  — do not assume the vault file carries location
  until the diff shows it.
- Memorized spells: ClassList element inline
  MemorizedList0..9 (Spell, Ready, SpellMetaMagic)
  and KnownList0..9 (Spell). Memorize/rest leg
  must show the known Spell entry with Ready flip.
- Named churn, never silently accepted: Gold,
  CurrentHitPoints, Experience, PerceptionList,
  QBList, AnimationDay/Time, ObjectId renumbering
  inside item lines. Anything else in the diff is
  named in the witness comment or the leg fails.

Fire order is the recipe above unchanged (baseline
copy + sha256 + dump; negative control mid-session
byte-identical; player_disconnect last; reap wait;
dump and diff against this checklist; reconnect and
confirm reload). Pass bar unchanged: all three legs
dated, in the PR that flips docs/census.md with
recount arithmetic stated (flip alone from the
current floor: 40/11 -> 41/10). Send-ok, disconnect
reply, and vault mtime alone do not flip the row.
