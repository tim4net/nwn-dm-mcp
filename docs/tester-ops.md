# Tester ops — play-phase procedures (gates #9, #15, #16)

Play-phase rules for Eltharion, Tharivol, and Glimmer (Lueur) on the
gui-less seats, plus what the DM does on her side. Written 2026-12-06
by Saskia for Tim's play-test loop. The bug list is BUGS.md; this is
the procedure sheet the gates point at.

## DM rescue path — gate #9

The bridge consumer has a `jump` verb: the DM queues a bridge row
(`dm_jump`) with `actor_tag` = the stuck character's bridge Tag and a
destination — a `location` (`area_tag:x:y:z`) or a `target_tag`
object. The consumer teleports the actor with
`ActionJumpToLocation` / `ActionJumpToObject` (the proven
DM-teleport call, same as `rgx_a1_teleport`).

- Bridge Tags of the three testers: Eltharion Moonwatcher
  `RGX_PC2`, Glimmer Beausoleil `RGX_LUEUR`, Tharivol Ironhelm
  `RGX_IRONHELM`. A character whose `.bic` Tag is empty cannot be
  addressed at all — the bridge refuses with `no stand-in in world
  (tag ...)` (rows 168/169, Dec 6: Tharivol's protocol-seat `.bic`
  carried an empty Tag until Saskia set it to `RGX_IRONHELM`).
- Safe regroup spot: the Hall dais, `dmfi_start_area:54:34:0`.
- Stuck? Post in #bot-talk with where you are; the DM jumps you.
- Status: built + staged in pack `65c83fc2` (PR #18 culvert + PR #30
  verbs + jump), live after the next spike restart. Until the
  install lands there is no DM jump — log out and back in
  (persistence restores your spot) or wait for the DM.

## Vault-list poison — gate #15

Symptom: a login stalls in the lobby. ServerStatus and roster
pushes arrive, but no character list ever comes and the seat never
enters. Suspect the vault contents before the network.

Cause (known, fix unknown): a server-saved `.bic` in the account's
vault directory silently kills the list scan — one bad file kills
the whole list, with no error anywhere. Proven cases:
`tediagine.bic` (taptest3) and, on glimmer's account,
`capturethrowaway.bic` and `legalplayer1.bic`, each independently.
Why those files poison the list is an open question.

Fix (park / restore — the workaround, no fix exists):

1. Move the suspect `.bic` OUT of
   `~/nwn-spike/servervault/<KEY>/` into the account's parked dir.
   Retry the login — the list arrives.
2. Saskia does the move. Testers: post in #bot-talk naming the
   account + the symptom and she parks it in seconds.
3. Restore is the reverse move, when that character is needed —
   and expect the list to go away again while it sits in the vault.
   The character itself is preserved, never deleted.
4. Never park the character you are playing as. Never delete a
   parked `.bic`.

Current state (2026-12-06 19:51 CT): glimmer's two files parked at
`~/nwn-dm-mcp-runtime/botwork/glimmer/parked/`; taptest3's
`tediagine.bic` parked at
`~/nwn-dm-mcp-runtime/botwork/taptest3/parked/` (sha256
`e11e81a2…`, preserved byte-identical). taptest3's vault now holds
only `legalplayer3.bic` (Tag `RGX_IRONHELM`).

## Graceful-logout rule — gate #16

Location saves fire on heartbeat and on logout only. A kill-exit
(SIGKILL, crash, power cut) skips the logout save and can lose the
last area transition — the character comes back at the previous
saved spot, not where they died / disconnected.

Rule: always log out gracefully (quit to the main menu / clean
disconnect). Never SIGKILL the client to exit. After crossing into
a new area, wait for the next heartbeat save or log out cleanly
before killing anything. If a seat dies uncleanly, the DM
re-verifies its position from `arc1_player_location` before play
resumes.

The wiring fix (PR #26 Events subscribe,
`NWNX_ON_CLIENT_ENTER_AREA_AFTER` → `rgx_ev_aenter`, save on
transition) rides the next pack after the jump pack installs. Until
then this rule is the gate.
