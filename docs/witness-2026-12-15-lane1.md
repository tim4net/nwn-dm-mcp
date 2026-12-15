# Lane 1 deploy + witness — 2026-12-15

Merged main `3143d35` (suite 47/47 verified locally). Deployed-tree
diff: the driver tree is a superset in 13 tools main lacks (DM cheat
verbs, drive, spell-like, door-state, party-transfer,
area-loaded-reanswer); main-only delta was `dm_give`, inspect `nth`,
and the jump landing-check pair. Blind overwrite would regress, so
main was deployed side-by-side and that delta ported into the driver
tree (backup tarball + `server.py.bak` kept). All seat drivers
restarted; DM and rig reconnected in-world direct, no tunnel wait.

The reconciled consumer was not in the packed spike module (freeze /
give answered `unknown action`). Consumer-only pack from a fresh
extract (`rgx_bridge_poll/inc/dm/init` from main): 15685 -> 15687
resources, only bridge files changed, pre-pack module backed up,
spike restarted, BRIDGE init clean.

## Witnesses (server-side evidence)

- Spike matrix rows 633-661: rows 15-24 all PASS (give potion x3
  row 651, oversize/garbage stack refusals, inspect nth 0/garbage/
  past-end, unfreeze by 0, give-unresolvable, jump garbage location).
  Row 11 failed once with no DM avatar in world; re-fire row 669
  PASS (`bad location: RiverthrowVillageSquare:x:y:z`).
- Give verb: `dm_give` row 675 heal kit to Tharivol Ironhelm done;
  row 685 to Eltharion Moonwatcher done, kit in inventory, server
  text "picked up Healer's Kit +1".
- Container take (#41, closed): contents decoded (potion stack +
  torch), `repository_move` to OBJECT_INVALID took the potion;
  container then listed torch only; server text "has taken Potion
  of Cure Light Wounds (3) (magical) out of Fixture Chest".
- Heal-kit self-use (#42, stays open): targetless `use_item` at own
  feet and with `target_id` both left HP flat 9/10, kit unconsumed.
  Handler discards target_id; ground-target cast does not heal.
- Attack (#37 verb): `player_attack` on spawned commoner oid 32010;
  server log `NW_I_WAS_ATTACKED` + `NW_I_AM_DEAD`; follow-up inspect
  `no such target`. No (5,1) queue witness observed.
- Jump (#27): object-target jump relocated rig PC (landing inspect
  confirmed area/pos); location-form jump under duplicate RGX_PC2
  tag stayed ambiguous.
- Rest: server witness "You have begun to rest".

## Blockers named

- Tester seats in-world server-side but held by sessions outside the
  local drivers; local driver reconnects BNCS-refused while those
  sessions live. Rig seat controlled direct throughout.
- Deployed-only 13 tools still need porting to main before a clean
  overwrite deploy (#24).
- Targeted item use (heal kit on self) still missing (#42).
