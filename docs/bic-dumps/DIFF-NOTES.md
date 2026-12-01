# BIC field-dump comparison — listed vs unlisted characters

Purpose: Glimmer's BIC-kind diff for the DM character-list question. Full
field dumps are in this folder (`kitteh.txt`, `merrickdupelade.txt`,
`tediagine.txt`), produced with `tools/gff_dump.py` (stdlib GFF reader).

- **kitteh** — player vault. DOES appear in the player character list.
- **merrickdupelade** — DM vault. Does NOT appear in the DM character list.
- **tediagine** — DM vault. Does NOT appear in the DM character list.

## Headline: no field in the .bic marks DM/player kind

- `IsPC = 1` and `IsDM = 0` in **all three** files. The only "DM" string
  anywhere in the three dumps is that `IsDM` field. There is no field
  marking origin (server-created vs local file), no DM/player
  distinction, and no "created by / uploaded" flag in any of the three.
- Conclusion: the DM list being empty is **not** explained by the
  contents of these files. Whatever distinguishes a listed character
  from an unlisted one lives outside the .bic — the list source/path
  (server-side), or a property the server assigns when a character is
  created/uploaded through it rather than dropped as a file.

## File-vintage difference (does not explain the list either)

- `merrickdupelade` is a thinner, older-vintage file: 103 top-level
  fields vs 142 (kitteh) / 140 (tediagine). It lacks the whole
  `xBodyPart_*` / `xAppearance_Head` / `xStartingPackage` /
  `DataMigration` / `NWNX_POS` / `TemplateResRef` block the other two
  share, and uses old-style `Tail` / `Wings` instead of `Tail_New` /
  `Wings_New`. It also has `DataMigration` absent (the other two have
  `DataMigration = 1`), `Experience = 0`, `MovementRate = 0`, and
  round-number position values — consistent with a template/freshly
  created character that never went through the EE client migration.
- `tediagine` is full-vintage like `kitteh` (140 fields, same extended
  block, `DataMigration = 1`) — yet it is unlisted too. So file vintage
  does not explain the DM list either: one unlisted file is thin, the
  other is full, and the listed file is full.

## Other per-character differences (content, not kind)

- `tediagine` alone carries a top-level `SQLite` struct (a 494-byte VOID
  blob — embedded NWNX persistent data). `kitteh` and
  `merrickdupelade` do not have it.
- `merrickdupelade` alone has `PM_IsPolymorphed`.
- Class counts are all 1 class; skill/feat/item list sizes differ
  (kitteh 28 skills / 13 feats, merrickdupelade 20 / 11, tediagine
  39 / 60) — ordinary character-content differences.
- Remaining differing scalars (race, age, stats, gold, XP, position,
  portrait, faction) are all character content, none of them a
  kind/origin marker.
