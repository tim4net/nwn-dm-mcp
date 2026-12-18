# Level-up confirmation witness (#19)

Levels apply with no (1D, 01) Confirmation frame observed
on the protocol wire in either proven run (legalplayer3,
Druid 1->2 and 2->3, 2026-12-04). The verdict surface is
pinned desk-side; the live legs below are what remains.

## What the surface now guarantees

- `level_up()` reports `outcome` (confirmed / denied /
  no-verdict / no-begin-reply), `confirmation` (success /
  failure / None), `phase` (begin / submission / None),
  `submission_sent`, `verdict_minor`, and `applied`, which
  is always None: the call never reads persisted state, so
  even a Confirmation is a wire verdict, not an
  applied-state witness.
- A failure Confirmation (1D, 02) during the Begin wait is
  the CanLevelUp()-false denial of the Begin itself:
  outcome denied, phase begin, no submission queued. It is
  not reported as no-begin-reply.
- Only verdict minors recorded after the submission went
  out judge the submission, and the first one wins. A
  0x01/0x02 arriving during the Begin wait cannot be
  misattributed to a submission that had not been sent.
- No-verdict is not failure. The tool text says so and
  names the ground truth: the persisted .bic
  LvlStatList. Check it before resubmitting, or a
  silent-but-applied level can be taken twice.

## Live legs still owed

1. A level-up where a Confirmation actually arrives on
   the protocol seat, either minor, recorded with the
   outcome/phase the surface reports. Until one is seen,
   silent application is the only proven shape.
2. A CanLevelUp()-false Begin (character without enough
   XP) witnessing the (1D, 02) begin-phase denial live.
3. The residual builder anomaly: Glimmer's 72-byte Wizard
   GUI capture carries one extra 0x00 at body offset 9 vs
   the shipped builder. A fresh capture next time Lueur
   levels settles whether the GUI writer emits it always
   or only for her skill set. Soft ask, non-blocking.

## Ground-truth check after any no-verdict

Read the character's persisted .bic and count LvlStatList
entries (tools/gff_dump.py renders each element on its
own diffable line). Entry count up by one with the taken
class = applied, whatever the wire said. Unchanged =
not applied; only then is a resubmission safe.
