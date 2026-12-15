// rgx_cs_cue.nss - cast on cue for the counterspell
// witness (#114, Option 2 in
// docs/counterspell-traps-staging.md).
//
// Fire via the existing bridge: dm_runscript
// {script: rgx_cs_cue, target: caster_oid}.
// OBJECT_SELF is the caster; there is no reply frame,
// verify by effect (feedback/combat chat, counter
// attempt, slot spent).
//
// Locals on OBJECT_SELF, set via dm_setvar first:
//   RGX_CS_SPELL   spell id from the module
//                  spells.2da at pack time; the
//                  counter seat must have that
//                  exact spell memorized (same-spell
//                  counter at Wizard 2). Caller must
//                  set it; 0 is not a valid spell.
//   RGX_CS_TARGET  target oid as int; falls back to
//                  OBJECT_SELF if unset/invalid.
void main()
{
    int nSpell = GetLocalInt(OBJECT_SELF, "RGX_CS_SPELL");
    object oTarget = IntToObject(
        GetLocalInt(OBJECT_SELF, "RGX_CS_TARGET"));
    if (nSpell <= 0) return;
    if (!GetIsObjectValid(oTarget)) oTarget = OBJECT_SELF;
    ClearAllActions(TRUE);
    // bCheat=TRUE: casts without memorization or
    // known-spell state, so any spawned creature
    // resref already proven on the spike works as
    // the caster.
    ActionCastSpellAtObject(nSpell, oTarget,
                            METAMAGIC_ANY, TRUE);
}
