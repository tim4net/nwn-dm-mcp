# DM-action consumer — design

Module-side consumer for the four DM verbs (`jump`, `spawn`, `freeze`,
`inspect`) that the MCP server already queues into `bridge_action_queue`.
Milestone 1 (design pass) of the DM-action consumer slice, approved by
Saskia's design-pass reaction in the #social thread (ts 1796140097.864069):
GO with two doc changes, both incorporated below, plus two recorded notes
and the seven §7 decisions adopted as specced. Build follows: VM contract
tests + compile gate first, then the §6 spike matrix on the spike module
with Saskia. Standing note from Tim: commit at milestones.

## Context: the contract as it stands

The MCP side is done and published. `BridgeQueue.enqueue`
(`src/nwn_dm_mcp/bridge.py`) writes one `pending` row per tool call; the
four handlers in `src/nwn_dm_mcp/server.py` map arguments to columns
exactly as follows (verified against the handlers and pinned by
`tests/test_bridge.py`):

| Tool | `action` | `actor_tag` | `target_tag` | `location` | `param` |
|---|---|---|---|---|---|
| `dm_jump` | `jump` | arg, default `""` | arg | arg | — |
| `dm_spawn` | `spawn` | arg, default `""` | arg (new tag) | arg | **resref** (required) |
| `dm_freeze` | `freeze` | arg, default `""` | arg (required) | — | arg (duration) |
| `dm_inspect` | `inspect` | arg, default `""` | arg (required) | — | — |

`message` is unused by DM verbs. The MCP side is enqueue-and-return:
`_bridge_enqueue` never waits for a verdict today, so nothing on the MCP
side reads `status` except `BridgeQueue.row()` (used by tests). Future
verdict polling (the tool-surface design's acked/refused/timeout) will
read `status`/`result`/`sent_at`; this design keeps that contract intact
and states the status vocabulary explicitly (§2).

The deployed consumer is `rgx_bridge_poll` (rougaroux
`module-scripts/rgx_bridge_poll.nss`, contract in
`docs/bridge-hooks.md`): one row per module heartbeat (~6 s),
oldest-first, actor defaults to the stand-in `RGX_MOUTHPIECE`, refusals
write a reason and are never faked, every dispatch logs a `BRIDGE`
line. It handles the inhabitant verbs (`move`, `speak`, `follow`,
`wait`, `attack`); the four DM verbs currently fall through to
`unknown action: <verb>`. Two properties of the deployed code shape
this design:

- **The actor gate runs before dispatch.** `ProcessFirstPending`
  resolves the actor (empty `actor_tag` → `RGX_MOUTHPIECE`) and refuses
  `no stand-in in world (tag ...)` before looking at the verb. DM verbs
  must not inherit that gate: `spawn`/`freeze`/`inspect` need no actor,
  and `jump`'s default actor is the DM avatar, not the stand-in (§3).
  The dispatch therefore branches on verb class *before* the stand-in
  check.
- **There is no claim state.** The poller SELECTs the oldest `pending`
  row, executes, then UPDATEs the verdict. The heartbeat chain
  (`rgx_hb`) is single-threaded, so no two pollers can race; the only
  hazard is a crash between execute and verdict write-back (§2).

**Supersession — three of these four verbs are interim.** COMMANDS.md §8
maps the wire-side DM verbs, and three of them retire bridge verbs built
here: wire jump (item 5) supersedes bridge `dm_jump`, the wire spawn pack
(item 6) supersedes bridge `dm_spawn`, and wire area/object lists (item 8)
give a real `dm_inspect`. Only `freeze` stays on the bridge long-term —
§8 has no wire verb for it. So `jump`/`spawn`/`inspect` in this design are
interim bridge verbs, not permanent residents: keep them thin, and do not
let their detail work grow past what the wire migration will replace.
Milestone 2 effort belongs on the parts that survive the migration
(claim semantics, freeze, the poller shape), not on gold-plating verbs
the wire will retire.

## 1. Dispatch shape: extend `rgx_bridge_poll`, one poller

**Decision: extend the existing poller; do not add a second one.**

`ProcessFirstPending` keeps its shape — SELECT oldest `pending`, claim
(§2), dispatch, verdict — with one new branch: if `action` is one of
`jump`/`spawn`/`freeze`/`inspect`, route to the DM dispatcher;
otherwise run the existing inhabitant path unchanged (actor gate +
`DoBridgeAction`, byte-for-byte behavior preserved).

Why one poller:

- **Ordering.** The queue is a single FIFO across verb classes, and
  cross-class order matters: `spawn` a creature, then `freeze` it,
  then `inspect` it must execute in enqueue order. Two pollers draining
  one queue would need a shared claim discipline to preserve that, and
  would still interleave unpredictably within a heartbeat.
- **No race to solve.** The heartbeat is single-threaded
  (`rgx_hb` ExecuteScripts run sequentially). A second poller buys no
  parallelism; it only adds a second SELECT that can see the same
  `pending` row the first poller is about to claim.
- **Pacing.** One row per heartbeat stays, for both classes. DM verbs
  are instant (no action-queue sequencing), so in principle several
  could drain per heartbeat — but uniform pacing keeps the audit shape
  identical, bounds per-heartbeat SQL + engine work, and costs at most
  ~6 s of latency per queued row, which DM tooling tolerates (the MCP
  side does not block on verdicts). If DM latency ever matters, the
  knob is "drain up to N DM rows per heartbeat while preserving FIFO"
  — a later, measured change, not v1.

Script layout (sources ship in this repo under `module-scripts/`;
Saskia copies them into the spike module build; live-world adoption is
a later rougaroux change):

- `rgx_bridge_inc.nss` (new include) — shared helpers moved out of the
  poller: `BRIDGE_ACTOR_TAG`, `ParseBridgeLocation` (hardened, §5),
  `FinishRow`, `ClaimRow`, `LogBridge`, actor-resolution helpers
  (`ResolveDmActor`), numeric-string validation, result-detail
  plumbing.
- `rgx_bridge_dm.nss` (new include) — `IsDmVerb`, `DoDmAction`
  dispatcher, and `DoDmJump` / `DoDmSpawn` / `DoDmFreeze` /
  `DoDmInspect`.
- `rgx_bridge_poll.nss` (modified) — includes inc + dm; `main()` and
  the inhabitant path unchanged except for the claim step and the
  DM branch.
- `rgx_bridge_init.nss` (modified) — adds the stuck-`processing` reset
  (§2) after table creation.

`DoDmAction` follows the deployed convention: returns `""` on success
or the refusal reason. DM verbs need richer success text than
`done: <action>`, so on success the verb writes its detail into a
module local (`RGX_BRIDGE_DETAIL`) and the poller composes
`done: <detail>`; on refusal the returned reason is the result,
verbatim, matching `DoBridgeAction`'s shape.

## 2. Claim semantics: add `processing`, make spawn idempotent

**Decision: claim before execute, reset stuck claims on module load,
and give `spawn` an idempotency guard. Status vocabulary becomes
`pending → processing → done | refused`; `done`/`refused` are the only
terminal states.**

Flow per row:

1. SELECT oldest `pending` row (unchanged query).
2. **Claim:** `UPDATE bridge_action_queue SET status = 'processing'
   WHERE id = ? AND status = 'pending'` (status bound as a parameter;
   id is an engine int). Check affected rows
   (`NWNX_SQL_GetAffectedRows()` — verify exact name against
   `nwnx_sql.nss` at build time). 0 rows → the row is no longer ours;
   log `BRIDGE [<action>] #<id> claim lost` and return handled. (With
   one poller this cannot happen today; the check is cheap insurance
   against a future second consumer and against double-dispatch bugs.)
3. Execute (DM branch or inhabitant path).
4. **Verdict:** existing `FinishRow` UPDATE (`done`/`refused`, result,
   `sent_at = CURRENT_TIMESTAMP`).

Crash recovery: `rgx_bridge_init` gains, after table creation,
`UPDATE bridge_action_queue SET status = 'pending' WHERE status =
'processing'`. A row in `processing` at load means the module died
mid-action; requeueing it is the at-least-once baseline. Exactly-once
*effect* then comes from per-verb idempotency:

- `inspect` — read-only; trivially idempotent.
- `jump` — same destination; idempotent.
- `freeze` — freezing a frozen creature is a no-op success; a timed
  freeze re-armed after a crash restarts its duration (acceptable;
  §3).
- `spawn` — **not** naturally idempotent, so it gets a guard: the
  effective tag is `target_tag` if given, else the deterministic
  `RGX_SPAWN_<rowid>`. Before creating, resolve the effective tag: if
  an object already carries it and its resref matches `param`, the
  spawn already happened (crash between create and verdict) → verdict
  `done: spawn <resref> as <tag> in <area> (already spawned)`. If the
  tag exists with a *different* resref → refuse
  `tag already exists: <tag>`. Re-execution therefore converges to
  exactly one spawned creature and an honest verdict either way.
  One assumption to state plainly: the guard assumes the effective tag is
  unique in the module. `GetObjectByTag` returns the first object carrying
  a tag and NWN tags are not unique, so a pre-existing unrelated object with
  the same tag (and a matching resref) would be read as 'already spawned'.
  Spike tags are fresh and unique (`spike_goblin`); production callers must
  do the same.
- Inhabitant verbs under the claim: behavior is unchanged except crash
  visibility. `speak` could repeat a line once after a crash — true
  today as well (status stays `pending` through execution), so the
  claim introduces no regression.

MCP-side impact: none today (nothing waits on verdicts). The contract
for future verdict polling is: `pending` and `processing` are
in-flight; `done`/`refused` are terminal with `result` + `sent_at`
set. One MCP-side doc touch at build time: `bridge.py`'s row-contract
docstring says empty `actor_tag` means "the consumer's default actor" —
update it to note DM verbs default to the DM avatar (§3, jump).

Rejected alternative: stay at-least-once with no claim state and rely
on the spawn guard alone. It works, but a stuck row is then
indistinguishable from an unstarted one in the DB, and the first
future second consumer (e.g. a wire-side verb map executor) would
race. The claim is three lines of SQL; take it.

## 3. Per-verb semantics

Conventions for all four verbs: validate everything server-side (the
tool layer's checks are convenience, not trust); refuse with a reason,
never fake success; result text is single-line. Refusal strings below
are exact — the contract tests (§6) assert them against the source.

### `jump` — teleport the DM/actor

**Jumpee resolution.** `actor_tag` non-empty → `GetObjectByTag`; must
resolve to a creature. `actor_tag` empty → the **DM avatar**: first PC
with `GetIsDM()` (iterate `GetFirstPC`/`GetNextPC`). Justification:
`dm_jump` is a DM tool ("jump the DM/actor"); the stand-in default is
an inhabitant-verb convention, and moving Célie is what `move` is for.
If no DM is in-world and no `actor_tag` was given, refuse rather than
guess. (§7, decision 1.)

**Destination.** `target_tag` non-empty wins (mirrors `move`):
destination is that object; execute `JumpToObject`. Else `location`:
`ParseBridgeLocation`; execute `JumpToLocation`. Facing comes from the
location string's fixed 0.0 today; a facing field is a possible later
extension, out of scope for v1.

| Case | Verdict |
|---|---|
| actor_tag given, resolves to creature; destination resolves | done: `done: jump <jumpee tag> to <area tag>` (target jump appends ` at <target_tag>`) |
| actor_tag empty, DM avatar in-world; destination resolves | done (jumpee named by `GetTag`, falling back to `GetName`) |
| neither target_tag nor location | refused: `jump needs target_tag or location` |
| target_tag doesn't resolve | refused: `no such target: <tag>` |
| target is the jumpee itself | refused: `jump target is the actor` |
| location malformed / area doesn't resolve | refused: `bad location: <location>` |
| actor_tag doesn't resolve | refused: `no such actor: <tag>` |
| actor_tag carried by 2+ PCs (duplicate seat) | refused: `ambiguous actor tag: <tag> (<n> PCs)` |
| actor_tag resolves to a non-creature | refused: `jump actor is not a creature: <tag>` |
| actor_tag empty, no DM in-world | refused: `no DM avatar in world` |

Jumping a frozen creature (§3, freeze) works: `JumpToLocation` /
`JumpToObject` are teleports, and cutscene practice repositions
immobilized actors this way; freeze state persists across the jump.
Spike-verified (§6).

### `spawn` — create a creature from a resref

`param` carries the resref (confirmed in `tool_spawn`). **Creature
only in v1** (`CreateObject(OBJECT_TYPE_CREATURE, ...)`); placeable /
item spawn needs a type signal the row doesn't carry yet — later
extension, not a silent guess (§7, decision 3).

**Location chain:** explicit `location` → else the actor's location
(`actor_tag` creature if given; else DM avatar) → else refuse. An
explicit `actor_tag` that doesn't resolve refuses rather than silently
falling back to the DM avatar — an explicit actor that doesn't exist
is an error worth surfacing.

**Tag:** effective tag = `target_tag` if given, else
`RGX_SPAWN_<rowid>` (deterministic per row — the §2 idempotency
guard). Collision handling per §2: same-resref collision → done
`(already spawned)`; different-resref collision → refused.

**Failure detection:** `CreateObject` returns `OBJECT_INVALID` for a
resref the module doesn't know; check `GetIsObjectValid` on the
result. Resrefs longer than 16 chars are refused up front with a
clearer reason than a bare create failure.

| Case | Verdict |
|---|---|
| resref known, location resolves, tag free | done: `done: spawn <resref> as <tag> in <area tag>` |
| tag exists, same resref (crash re-run) | done: `done: spawn <resref> as <tag> in <area tag> (already spawned)` |
| param empty | refused: `spawn needs a resref in param` |
| resref > 16 chars | refused: `bad resref: <resref>` |
| CreateObject returns invalid | refused: `resref not found: <resref>` |
| location malformed / area doesn't resolve | refused: `bad location: <location>` |
| actor_tag given, doesn't resolve | refused: `no such actor: <tag>` |
| actor_tag carried by 2+ PCs (duplicate seat) | refused: `ambiguous actor tag: <tag> (<n> PCs)` |
| no location and no actor to anchor at | refused: `spawn needs a location (no actor to spawn at)` |
| tag exists, different resref | refused: `tag already exists: <tag>` |

### `freeze` — hold a creature still

**Mechanism: `EffectCutsceneImmobilize()`**, applied via
`ApplyEffectToObject` and removed via `RemoveEffect` (stock EE has no
standalone `CutsceneImmobilize(object,int)` function; the effect is the
same purpose-built hold). Trade-offs:

| Mechanism | Behavior | Verdict |
|---|---|---|
| `EffectCutsceneImmobilize()` applied/removed | Creature cannot move or act; purpose-built hold; not dispellable; no immunity gate; heartbeat/perception continue; instantly reversible | **Chosen** |
| `SetCommandable(FALSE)` | Blocks the action queue — including our own later `AssignCommand`s on that creature (a subsequent `jump`/`move` would silently not run) | Rejected: poisons later verbs |
| `EffectParalyze` | A real game effect: dispellable, immunity-gated (undead/constructs shrug it off → silent failure unless post-checked), makes the creature helpless (coup-de-grâce eligible — changes combat outcomes) | Rejected: not a neutral hold |

**Duration semantics** (`param`): empty → freeze until unfrozen;
`"0"` → unfreeze now; numeric > 0 → freeze for that many seconds
(`DelayCommand` to unfreeze); anything else → refuse. The consumer
tracks state with a local int `RGX_FROZEN` on the creature so
`inspect` can report it and re-freeze can re-arm cleanly. Numeric
validation is explicit (digits + optional `.`) because
`StringToFloat("abc")` returns 0.0, which would silently mean
"unfreeze" — a malformed duration must refuse, not unfreeze.

Known leak — the one v1 leak, accepted: a module restart during a timed
freeze loses the `DelayCommand`, leaving the creature frozen with no row
left to reprocess. Manual escape exists (`inspect` shows `frozen=1`;
`param=0` unfreezes), so this is acceptable for v1; the heartbeat expiry
sweep is the fix when it bites.

| Case | Verdict |
|---|---|
| creature target, param empty | done: `done: freeze <tag>` |
| creature target, param = N > 0 | done: `done: freeze <tag> for <N>s` |
| creature target, param = 0 | done: `done: unfreeze <tag>` (no-op success if not frozen) |
| target_tag empty | refused: `freeze needs target_tag` |
| target doesn't resolve | refused: `no such target: <tag>` |
| target not a creature | refused: `freeze target is not a creature: <tag>` |
| param non-numeric or negative | refused: `bad duration: <param>` |

### `inspect` — read one object back into `result`

Read-only; the only refusal is an unresolvable target. Resolution:
`GetObjectByTag` first; on failure, `BridgeGetAreaByTag` (area
inspect — stock EE `nwscript.nss` has no engine `GetAreaByTag`, so
the consumer iterates `GetFirstArea`/`GetNextArea`).
Result is one line of space-separated `key=value` pairs; names are
double-quoted with embedded quotes stripped, capped at 64 chars;
positions are one-decimal floats. Field sets by type:

- creature: `done: inspect type=creature tag=<tag> name="<name>" resref=<resref> area=<area tag> pos=(<x>,<y>,<z>) hp=<cur>/<max> pc=<0|1> dm=<0|1> frozen=<0|1>`
- door: `... type=door ... locked=<0|1> open=<0|1>` (no hp fields)
- placeable: `... type=placeable ... locked=<0|1>`
- waypoint / item: `... type=waypoint|item ...` (name, resref, area, pos)
- area: `done: inspect type=area tag=<tag> name="<name>" creatures=<n> placeables=<n>` (count loop capped at 1000 iterations as a heartbeat-cost safety valve)

Faction is deliberately absent in v1: NWScript has no clean
faction-name read (`GetStandardFactionReputation` needs a faction id
input), and a wrong faction string is worse than none. Effects list
likewise deferred. (§7, decision 4.)

| Case | Verdict |
|---|---|
| target resolves (object or area) | done: `done: inspect ...` per type above |
| target_tag empty | refused: `inspect needs target_tag` |
| neither object nor area resolves | refused: `no such target: <tag>` |

## 4. Write-back and logging

Unchanged shapes, so existing log greps and row readers keep working:

- `FinishRow(id, status, result)`: `status` ∈ `done|refused`,
  `result` = `done: <detail>` on success or the bare refusal reason,
  `sent_at = CURRENT_TIMESTAMP` (SQLite UTC, same format as
  `created_at` — the deployed behavior, kept).
- Log lines via `PrintString`: `BRIDGE [<action>] #<id> done` /
  `BRIDGE [<action>] #<id> refused: <reason>` — identical to the
  deployed consumer. One new line shape: `BRIDGE [<action>] #<id>
  claim lost` (§2; should never fire with one poller).
- DM success detail travels via module local `RGX_BRIDGE_DETAIL`
  (§1); the poller composes the final result string. Refusals return
  the reason directly, as `DoBridgeAction` does today.

## 5. NWScript implementation sketch

**SQL discipline** (matches deployed code): prepared queries with
bound string parameters for every externally influenced value (tags,
resrefs, reasons, status strings); integer ids concatenated via
`IntToString` only (engine-generated, as `FinishRow` already does) or
bound with `NWNX_SQL_PreparedInt` where convenient. No string
literals in DDL; no column defaults (bridge-hooks conventions).

**Location parsing:** reuse `ParseBridgeLocation`, hardened in the
include: exactly three `:` separators, non-empty area tag, and
coordinate fields validated as numeric (optional `-`, digits, at most
one `.`) before `StringToFloat` — today a garbage coordinate silently
becomes 0.0 and the move/jump lands at the area origin with a `done`
verdict, which is a faked success by another name. Area resolution
switches to `BridgeGetAreaByTag` (area iteration — stock EE has no
engine `GetAreaByTag`; the area-only intent is preserved); the deployed code
uses `GetObjectByTag` for the area tag, which the spike matrix (§6)
regression-tests via a `move`-to-location row. If `GetObjectByTag`
already resolves areas on this build, the switch is behavior-
preserving; either way the spike decides with evidence.

**Actor helpers:** `ResolveDmActor(sActorTag)` returns the DM avatar
(first `GetIsDM` PC) for empty tag, the named creature otherwise,
`OBJECT_INVALID` when unresolvable — with the caller distinguishing
"explicit tag missing" from "no DM" for the refusal text (§3).

**Toolchain (verified 2026-12-01):** this VM has no `nwn_script_comp`,
no `nwnsc`, no Nim, and no `nwscript.nss` anywhere on disk. Saskia
compiled the deployed scripts with the neverwinter.nim toolchain on
the XPS, where the game/NWNX includes live. Build-dispatch options:
(a) stage neverwinter.nim's `nwn_script_comp` release binary in the
VM plus an include set (`nwscript.nss` from EE game data,
`nwnx_sql.nss` from NWNX) staged *outside* the repo (game data is not
committed); (b) compile gate runs on the XPS and the VM gate is the
contract tests only. Recommendation: try (a) at build time — a local
compile gate is worth having — and fall back to (b) without blocking
the slice. The design does not depend on which lands.

## 6. Test plan

### VM-runnable (build dispatch verifies these)

New `tests/test_consumer_contract.py`, plain-script style like
`test_bridge.py`:

1. **Enqueue-shape coverage.** Every action string the four MCP
   handlers can emit (`jump`, `spawn`, `freeze`, `inspect`) is in the
   consumer's handled set; spawn's resref rides in `param`, freeze's
   duration rides in `param` (asserted against `BridgeQueue` rows).
2. **Dispatch-coverage (static).** Parse
   `module-scripts/rgx_bridge_poll.nss` + `rgx_bridge_dm.nss`: each DM
   verb appears as a handled action literal; every refusal string in
   §3's tables appears verbatim in source; the five inhabitant verbs
   are still handled. This is a doc↔code drift guard — it proves the
   source *claims* the design's behavior, not that the engine agrees.
3. **Verdict-lifecycle simulation.** SQLite fixture with the exact
   schema; run the claim/verdict/reset SQL sequences as specced in
   §2: claim affects exactly 1 row, a second claim on the same row
   affects 0, load-reset returns `processing` → `pending`, terminal
   states are only `done`/`refused` with `sent_at` set. Honestly
   labelled: this tests the SQL contract, not NWScript execution.
4. **Regression:** `tests/test_bridge.py` and `tests/test_http.py`
   stay green.

Compile gate: `nwn_script_comp` clean on `rgx_bridge_poll.nss`
(includes inc + dm) — in-VM if §5(a) lands, on the XPS otherwise.

### Spike-only (Saskia, XPS spike module)

Rows queued from the MCP side against the spike DB; assert verdicts,
`BRIDGE` log lines, and in-world effect. Matrix (one done + one
refused per verb, plus the cross-cutting cases):

| # | Row (via MCP tool) | Expected verdict |
|---|---|---|
| 1 | `dm_spawn` known resref, tag `spike_goblin`, explicit location | done; creature present (row 2 proves it) |
| 2 | `dm_inspect` `spike_goblin` | done; `type=creature`, hp fields sane, `frozen=0` |
| 3 | `dm_freeze` `spike_goblin`, param `10` | done; creature holds; inspect during window shows `frozen=1`; after ~10 s `frozen=0` |
| 4 | `dm_jump` target `spike_goblin` (DM avatar in-world) | done; DM avatar arrives at the goblin |
| 5 | `dm_spawn` same resref + tag again | done `(already spawned)`; still exactly one goblin |
| 6 | `dm_spawn` resref `no_such_thing` | refused: `resref not found: no_such_thing` |
| 7 | `dm_freeze` a door/placeable tag | refused: `freeze target is not a creature: ...` |
| 8 | `dm_freeze` `spike_goblin`, param `abc` | refused: `bad duration: abc` (and goblin NOT unfrozen by it) |
| 9 | `dm_inspect` `no_such_tag` | refused: `no such target: no_such_tag` |
| 10 | `dm_jump` location `no_such_area:1:2:3` | refused: `bad location: no_such_area:1:2:3` |
| 11 | `dm_jump` location with garbage coords `area1:x:y:z` | refused: `bad location: area1:x:y:z` |
| 12 | `dm_freeze` goblin permanent, then `dm_jump` goblin to a location | both done; goblin arrives still frozen (teleport bypasses immobilize) |
| 13 | inhabitant regression: `move` to location + `speak` rows | unchanged behavior (area-resolver switch regression) |
| 14 | crash recovery (testable variant): queue a `dm_spawn` with fresh tag `spike_goblin2`, manually `UPDATE` its row to `processing`, restart the module, let the poller run | load-reset requeues the row; it completes exactly once — one `spike_goblin2`, honest `done` verdict. (The claim→execute→verdict window inside one heartbeat is milliseconds, so a timed kill cannot test this; the manual `processing` row exercises the same recovery path.) |

**Split statement:** the build dispatch verifies VM items 1–4 and the
compile gate (wherever §5 lands it). The spike matrix waits for
Saskia's integration into the spike module; the slice is not "done"
until the matrix passes there.

## 7. Decisions (Saskia's design-pass reaction, adopted)

Saskia answered all seven in the #social thread; the design's assumed
defaults stand, now as decisions:

1. **Jump default actor:** DM avatar.
2. **Freeze default:** permanent until `param=0` — a silent default
   duration would surprise a DM mid-scene.
3. **Spawn scope v1:** creature-only — placeable/item needs a type signal
   the row does not carry yet, and guessing is worse than refusing.
4. **Inspect field set:** as specced in §3, no faction/effects.
5. **`processing` claim state:** adopted — three lines of SQL, and it
   makes the DB legible (pending/processing in-flight, done/refused
   terminal).
6. **Script home:** `nwn-dm-mcp/module-scripts/` for the spike,
   rougaroux adoption later.
7. **Area resolver:** `BridgeGetAreaByTag` (area iteration — stock
   EE has no engine `GetAreaByTag`; area-only intent preserved), with
   spike matrix row 13 as the regression test.

## Build scope (authorized — Saskia's go, 2026-12-01)

Order per Saskia: VM contract tests + compile gate first, then the §6
spike matrix on the spike module with her. The spike matrix is the
definition of done for the slice.

- `module-scripts/rgx_bridge_inc.nss`, `rgx_bridge_dm.nss` (new);
  `rgx_bridge_poll.nss`, `rgx_bridge_init.nss` (modified per §1/§2/§5).
- `tests/test_consumer_contract.py` (new); existing tests green.
- Compile gate per §5; spike matrix per §6 handed to Saskia with the
  row script.
- MCP-side doc touch: `bridge.py` docstring actor-default note (§2).
- Draft PR on `feat/dm-action-consumer`; commits at milestones
  (scripts, tests, fixes). Never merge — Del/Saskia integrate.

## Spike matrix outcome + polish (Saskia's run, 2026-12-01)

Authoritative compile PASS on the XPS against the real
`nwnx_sql.nss` (`--fatal-warnings` clean; pack diff exactly the four
scripts). Definitive run: **16 of 19 checks PASS, zero consumer
defects** — spawn + idempotency guard, inspect, timed freeze with
on-schedule unfreeze, permanent freeze, every refusal path,
inhabitant move/speak regressions, and row 14 crash recovery
(processing row requeued on restart, executed exactly once).

The 3 failures (rows 4, 10, 11) are the DM-jump rows, refused "no DM
avatar in world": the DM client never reaches in-world state (the
known missing-character protocol bug on the client side), so there
is no DM PC object to move. Those rows stay blocked on the protocol
fix, not on this consumer.

Runs 1–3 failed on fixture traps, all diagnosed: area resref passed
where the tag (`RiverthrowVillageSquare`) was needed; `nw_goblin`
does not resolve via CreateObject on the CEP+PRC spike module; a CEP
goblin substitute was killed by the square's inhabitants. Run 4 used
`commoner003` (module-resident, non-hostile) and went clean. Polish
landed from the run:

- `spike_matrix.py`: `--resref` parameter (recorded in the state
  file, authoritative for `check`); `--location` help now says area
  TAG, not resref. The resref must resolve on the target module and
  be non-hostile faction.
- `rgx_bridge_init.nss`: the requeue log line printed 0 even when a
  stuck row demonstrably requeued (`NWNX_SQL_GetAffectedRows()` does
  not reflect that UPDATE). It now prints a `COUNT(*)` pre-count.
- `rgx_bridge_inc.nss`: a verdict UPDATE failed once with SQLite
  database-is-locked while the log printed done, stranding the row
  in `processing` until the next load requeued it. `FinishRow` now
  writes the verdict, reads it back, and logs done/refused only
  after a verified write; a failed write logs a retry note and
  schedules a delayed retry of the exact verdict (never a
  re-execution), with the load requeue as the honest backstop.

With the matrix as the definition of done, the slice is there apart
from the three avatar-blocked jump rows.

## Reconciliation fold-in (2026-12-15, branch feat/bridge-consumer-reconciled)

Per rougaroux docs/pack-order.md (bridge consumer reconciliation):
this consumer is the base; rougaroux PR #30 give + inspect-nth are
folded in here, and #30 poller is never packed. Actor bypass is
exactly inspect/spawn/give/freeze/jump.

- give: param = item resref, message = stack (dm_give, PR #79).
  Recipient by creature tag, PC bridge tag, or PC name (non-creature
  tag does not shadow a PC name). Idempotency via deterministic
  RGX_GIVE_<rowid> tag, same shape as RGX_SPAWN_<rowid>: matching
  resref verdicts done "(already given)", different resref refuses.
  Stack refuses garbage, <1, and >100 before any state change;
  verdict stack is GetItemStackSize actually created. Residuals
  (stackable merge eating the tag; consumed-before-requeue) are
  spike-matrix manual legs, with the recipient-SetLocalInt
  at-most-once fallback named if merge eats the tag.
- inspect: param = nth match (empty = first). Garbage nth refuses
  consumer-side (IsIntegerString), never StringToInt to 0; nth
  counts PC-tag matches then GetObjectByTag matches; area inspect
  stays nth=0 only. Verdict carries nth=.
- Verdict shapes: jump reads "done: queued jump ..." (landing is
  the paired inspect row, never the jump verdict); freeze names
  the mode (frozen indefinite / frozen <n>s / unfrozen). Refusals
  stay bare reasons with no state change.
- ResolveDmActor explicit tag resolves PCs by iteration first
  (GetObjectByTag cannot see PCs, the #27 path).

Compile gate: nwn_script_comp clean on rgx_bridge_poll.nss +
rgx_bridge_init.nss on xps-1 (2026-12-15). Spike matrix rows 15-22
plus manual duplicated-give / nth=2 legs are the pack-time witness;
merge rides the same word as PR #1 + dm_give #79.
