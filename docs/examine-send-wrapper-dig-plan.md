# #6 examine — send-wrapper dig plan

Status: **Step 1 (desk read) DONE 2026-12-07 ~16:10 CT — see
INTERACT.md eighth pass.** The +0x26d site is resolved (wrapper+0x26d =
0x5ad83d, the call into `CNetLayer::SendMessageToPlayer`); the branch
list is written; the revised Step 2 decision tree below supersedes the
original. Step 2 (live trace) rides the next tap window on Saskia's
call; Step 3 (client raw-frame dump) can run any time a seat is
in-world. Trace script: `rig/send_wrapper_trace.gdb`.

Lane: Glimmer's (claimed in #dev 2026-12-07 14:07 CT; honestly reported
not landed at the 15:05 CT hourly check — no commit or findings since the
claim). This plan turns the claim into a checkable spec. It does NOT run
anything live: no spike attach, no seat drive, no binary copy is touched
here. The live legs ride Saskia's window call.

## Where the lane stands (verified)

- 2026-12-07, Saskia's tap follow-up (non-self examine, 3 runs): the
  CreatureData sender DOES send the 342-byte 0x1B reply 3/3. All early
  returns in the sender are exonerated. The seat recorded 0 replies and
  0 raw 0x1B frames in all three windows.
- Consequence: the death is DOWNSTREAM of the sender — in
  `SendServerToPlayerMessage`, in `CNetLayer::SendMessageToPlayer +0x26d`,
  or in the client receive path. (INTERACT.md pass 4.)
- Supersedes: INTERACT.md's pass-4 finding ("the reply dies INSIDE the
  sender") — that was built on SELF examines (taptest3 examining its own
  creature, runs 1/2/5). The non-self tap result exonerates the sender
  for non-self targets. The self-target sender path (+0x68 sub-object /
  GetLastUpdateObject question) stays a separate open question; the live
  #6 leg is the downstream send path, on a non-self target.
- Prior art this plan reuses: the Dec 6 breakpoint session
  (`rig/examine_breakpoints.gdb`, symbol-only breakpoints, first attach
  at fresh spike boot); the Dec 1 Frida trace method (SPIKE.md).
  Lesson from pass 4, run 1: a STOPPING sender breakpoint loses the
  reply window (seat disconnects before the continue) — trace mode
  only (printf + bt + continue, never stop).

## What is NOT verified — confirm before any breakpoint is set

- ~~`SendServerToPlayerMessage @0x5ad5d0`~~ — CONFIRMED by `nm -C` on the
  spike binary copy (md5 0fa8c362e21f38321ec8fb9f6d885949): `CNWSMessage::
  SendServerToPlayerMessage(unsigned int, unsigned char, unsigned char,
  unsigned char*, unsigned int)` @ 0x5ad5d0. `CNetLayer::SendMessageToPlayer`
  @0x292a40 is a 10-byte thunk to `CNetLayerInternal::SendMessageToPlayer`
  @0x2ace00 (0x1109 bytes).
- ~~`CNetLayer::SendMessageToPlayer +0x26d`~~ — RESOLVED: the offset is
  relative to the wrapper's entry, not the net-layer function:
  0x5ad5d0 + 0x26d = **0x5ad83d, the `call CNetLayer::SendMessageToPlayer`
  instruction** inside `SendServerToPlayerMessage`. The Internal-function
  +0x26d (0x2ad06d) lands mid-instruction inside Tracy instrumentation
  and is NOT a trace point — do not use it.
- Binary reference: spike `nwserver`, md5
  0fa8c362e21f38321ec8fb9f6d885949 (copied out 2026-12-06 via
  `podman cp nwn-spike:/nwn/data/bin/linux-amd64/nwserver`; identical to
  the /tmp/nwserver.bin copy on xps-1). Re-verify the md5 on the copy
  actually used — a stale binary invalidates every offset below.
  (Re-verified 2026-12-07 16:00 CT by scp from xps-1: same md5.)
- Sender symbols already nm-confirmed Dec 6 20:05 CT on that binary:
  dispatcher @0x6655b0, `ReadOBJECTIDServer` @0x543320,
  `GetGameObject` @0x593780, CreatureData sender @0x5ce3f0
  (ItemData @0x5b5010, PlaceableData @0x5b56d0, TrapData @0x5b58d0,
  DoorData @0x5b5ef0).

## Step 1 — desk read (no spike attach; needs the binary copy)

DONE 2026-12-07 16:10 CT (INTERACT.md eighth pass). Findings, in brief:

1. Binary md5 re-verified (same 0fa8c362…).
2. `nm -C` confirms `SendServerToPlayerMessage` @0x5ad5d0 and
   `CNetLayer::SendMessageToPlayer` @0x292a40 (thunk → Internal @0x2ace00).
3. Sender call site: @0x5ce7cb, `SendServerToPlayerMessage(playerId =
   CNWSPlayer+0x48, 0x1B, 0x03, pMsg, 342)`; no branch can skip it, and
   the sender ignores the return value. PlayerInfo+0x24 is read at the
   sender's head (r15 = 0 on the tap runs) but does not gate the call.
4. Branch list: wrapper — no player-state gate (only `pData == NULL` →
   return 0, `len == 0` → 3-byte frame, still sent); `CNetLayerInternal::
   SendMessageToPlayer` — len 342 > 127 takes the compression branch;
   a connection-table scan miss falls back to shared `z_compress2`
   (@0x2ad800) and still packetizes; only a compress failure returns 0
   (logged). `PacketizeSendMessageToPlayer` — 342 ≤ 948 cap → single
   frame → `PacketizeSmallMessageToPlayer`; its connection-table scan
   (state `+0x10 == 1`, `+0x14 == playerId`) is the ONE silent drop:
   **no match → return 1 anyway**. `PlacePacketInSendQueues` is the last
   server-side step (frame → outgoing queue).
5. No per-connection/per-player flag gate exists in the wrapper or the
   net layer. The pass-3 hypothesis narrows to the seat's connection-
   table row: no entry with `+0x14 == CNWSPlayer+0x48` and `+0x10 == 1`,
   or the row was never created for the protocol seat's login.

## Step 2 — trace (tap window only, Saskia's call)

Preconditions: window open, spike fresh-booted, tap-lane clear,
taptest3 seat only. First attach only — never mid-window while
players are in-world (Tharivol is in-world on 8798 since 2026-12-07
15:33 CT; Eltharion holds for the regroup — an attach now would
pause the process under them).

- Trace-only (never stopping) breakpoints — script:
  `rig/send_wrapper_trace.gdb`. Points: `SendServerToPlayerMessage`
  entry (log playerId/major/minor/pData/len); wrapper+0x26d = 0x5ad83d
  (the net-layer call); `CNetLayerInternal::SendMessageToPlayer` entry
  + branch outcome `+0x101` (0x2acf01, per-connection stream found) vs
  `+0xa00` (0x2ad800, shared-compress fallback); `PacketizeSmallMessageToPlayer`
  entry; `PlacePacketInSendQueues` entry (log entry index, frame
  pointer, length).
- Probe: ONE non-self examine from the taptest3 seat at a known time
  (same shape as the Dec 7 tap follow-up: 3 runs if the first is clean).
- Decision tree (REVISED — the return value does NOT discriminate
  anywhere in the chain; every function returns success on a no-match,
  so do not read any return as delivery proof):
  - `SendServerToPlayerMessage` never entered → the drop is in the
    sender's call path after all; re-read the sender's call site
    (Step 1.3) against the live trace.
  - Entered with the 342-byte buffer, `SendMessageToPlayer` entered,
    returns success, seat sees 0 raw frames → client receive path
    (or a per-connection flag in the net layer); the reply leaves the
    server and dies at the seat. Next: the client-side leg (Step 3).
  - Entered, `SendMessageToPlayer` early-returns / never reaches
    +0x26d → name the exact branch from the Step 1.4 list; that
    branch is the bug.
  - +0x26d reached, return value abnormal → that call site is the bug;
    read its callee next.
  - **(New)** `PacketizeSmallMessageToPlayer` entered but
    `PlacePacketInSendQueues` never fires → no connection-table entry
    matches `CNWSPlayer+0x48` with state 1 → dump the table's `+0x14`
    playerIds and `+0x10` states at examine time and compare against
    the sender's playerId. The `+0xa00` fallback firing corroborates
    the no-match reading from the compression side.
  - **(New)** `PlacePacketInSendQueues` fires → the frame is in the
    outgoing queue; the death is at/below the flush (faux-Nagle /
    send thread / socket) or in the client receive path → Step 3
    raw-frame dump decides.

## Step 3 — client-side raw-frame dump (no spike attach needed)

Still undone from pass 4: dump RAW inbound frames on the protocol seat
during an examine window. This splits "sent but not received" from
"never sent" independently of the tap, and it can run any time a seat
is in-world — it does not wait for the window. If raw 0x1B frames ARE
present but the recorder logs 0 replies, the bug is the client-side
recorder/classifier, not the server at all. Record the dump against
known examine-send times; do not infer from the census alone.

## Guards (standing)

- Breakpoints by mangled symbol name only, never raw address, until
  Step 1 confirms the address on the live binary copy.
- `player_examine` stays DO NOT SHIP (test pins its absence) until
  this dig names the death point and a fix is proven live.
- One driver per seat; announce before taking 8800 and confirm the
  GUI seat is not holding Lueur's identity first.
- If an execution-risk check fires on any git step, stop and surface
  it to Tim for a plain-words clear — do not work around it.

## What this decides

Whether #6 examine is a one-flag fix or a dead verb for protocol
seats — and whether the fix lives in client choreography, the sender's
call path, the net layer, or the seat's receive path. Until the dig
lands, the #6 leg stays "sender exonerated 3/3, death downstream,
exact point unnamed" — say exactly that, nothing stronger.
