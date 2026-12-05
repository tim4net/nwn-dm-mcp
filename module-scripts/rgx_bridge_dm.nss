// Rougaroux bridge: DM-verb consumer (jump / spawn / freeze / inspect).
//
// Executes the four DM verbs the MCP server queues into
// bridge_action_queue. Design: docs/dm-action-consumer-design.md (§3
// semantics and refusal tables are the contract; refusal strings here
// are verbatim and asserted by tests/test_consumer_contract.py).
//
// Supersession discipline (design §1 note): jump/spawn/inspect are
// interim bridge verbs - the wire-side DM verbs (COMMANDS.md §8) will
// retire them, so they stay thin and correct. freeze is the one verb
// that stays on the bridge long-term and carries the care.
//
// Included by rgx_bridge_poll after rgx_bridge_inc (which brings in
// nwnx_sql and the shared helpers). DoDmAction follows the deployed
// convention: returns "" on success (detail in RGX_BRIDGE_DETAIL) or
// the refusal reason.

// Label naming a jumpee in verdict text: its tag, or its name when the
// tag is empty (DM avatars are PCs and typically carry no tag).
string JumpeeLabel(object oJumpee)
{
    string sTag = GetTag(oJumpee);
    if (sTag != "") return sTag;
    return GetName(oJumpee);
}

// jump - teleport the DM/actor to a target object or a location.
// Interim verb (wire jump supersedes it): thin on purpose.
string DoDmJump(string sActorTag, string sTargetTag, string sLocation)
{
    object oJumpee = ResolveDmActor(sActorTag);
    if (!GetIsObjectValid(oJumpee))
    {
        if (sActorTag != "") return "no such actor: " + sActorTag;
        return "no DM avatar in world";
    }
    if (GetObjectType(oJumpee) != OBJECT_TYPE_CREATURE)
        return "jump actor is not a creature: " + sActorTag;
    if (sTargetTag != "")
    {
        object oTarget = GetObjectByTag(sTargetTag);
        if (!GetIsObjectValid(oTarget)) return "no such target: " + sTargetTag;
        if (oTarget == oJumpee) return "jump target is the actor";
        AssignCommand(oJumpee, JumpToObject(oTarget));
        SetBridgeDetail("jump " + JumpeeLabel(oJumpee) + " to " + GetTag(GetArea(oTarget)) + " at " + sTargetTag);
        return "";
    }
    if (sLocation != "")
    {
        location lDest = ParseBridgeLocation(sLocation);
        if (!GetIsObjectValid(GetAreaFromLocation(lDest))) return "bad location: " + sLocation;
        AssignCommand(oJumpee, JumpToLocation(lDest));
        SetBridgeDetail("jump " + JumpeeLabel(oJumpee) + " to " + GetTag(GetAreaFromLocation(lDest)));
        return "";
    }
    return "jump needs target_tag or location";
}

// spawn - create a creature from a resref (param). Interim verb (the
// wire spawn pack supersedes it). The idempotency guard makes a crash
// between create and verdict converge to exactly one creature: the
// effective tag is deterministic per row, and a same-resref tag
// collision reads as "already spawned" (design §2).
string DoDmSpawn(int nRowId, string sActorTag, string sTargetTag, string sLocation, string sParam)
{
    if (sParam == "") return "spawn needs a resref in param";
    if (GetStringLength(sParam) > 16) return "bad resref: " + sParam;
    // An explicit actor that does not exist is an error worth
    // surfacing, even when an explicit location makes it unused.
    object oActor = OBJECT_INVALID;
    if (sActorTag != "")
    {
        oActor = GetObjectByTag(sActorTag);
        if (!GetIsObjectValid(oActor)) return "no such actor: " + sActorTag;
    }
    location lSpawn;
    if (sLocation != "")
    {
        lSpawn = ParseBridgeLocation(sLocation);
        if (!GetIsObjectValid(GetAreaFromLocation(lSpawn))) return "bad location: " + sLocation;
    }
    else
    {
        object oAnchor = oActor;
        if (!GetIsObjectValid(oAnchor)) oAnchor = ResolveDmActor("");
        if (!GetIsObjectValid(oAnchor)) return "spawn needs a location (no actor to spawn at)";
        lSpawn = GetLocation(oAnchor);
    }
    string sTag = sTargetTag;
    if (sTag == "") sTag = "RGX_SPAWN_" + IntToString(nRowId);
    object oExisting = GetObjectByTag(sTag);
    if (GetIsObjectValid(oExisting))
    {
        if (GetResRef(oExisting) == sParam)
        {
            SetBridgeDetail("spawn " + sParam + " as " + sTag + " in " + GetTag(GetArea(oExisting)) + " (already spawned)");
            return "";
        }
        return "tag already exists: " + sTag;
    }
    object oSpawned = CreateObject(OBJECT_TYPE_CREATURE, sParam, lSpawn, FALSE, sTag);
    if (!GetIsObjectValid(oSpawned)) return "resref not found: " + sParam;
    SetBridgeDetail("spawn " + sParam + " as " + sTag + " in " + GetTag(GetArea(oSpawned)));
    return "";
}

// freeze - hold a creature still. The one bridge-long-term verb
// (COMMANDS.md §8 has no wire verb for it), so this is where the care
// goes. Mechanism: the cutscene-immobilize effect - purpose-built
// hold, not dispellable, no immunity gate, heartbeat and perception
// continue, instantly reversible via RemoveEffect. (SetCommandable
// would poison later verbs on the creature; EffectParalyze is
// dispellable, immunity-gated, and makes the target helpless.)
// State lives in the RGX_FROZEN local int for inspect; a generation
// counter (RGX_FREEZE_GEN) guards the timed unfreeze so a stale
// DelayCommand can never release a newer freeze.

void RemoveImmobilize(object oCreature)
{
    effect e = GetFirstEffect(oCreature);
    while (GetIsEffectValid(e))
    {
        effect eNext = GetNextEffect(oCreature);
        if (GetEffectType(e) == EFFECT_TYPE_CUTSCENEIMMOBILIZE)
            RemoveEffect(oCreature, e);
        e = eNext;
    }
}

void ApplyFreeze(object oCreature)
{
    RemoveImmobilize(oCreature);
    ApplyEffectToObject(DURATION_TYPE_PERMANENT, EffectCutsceneImmobilize(), oCreature);
    SetLocalInt(oCreature, "RGX_FROZEN", 1);
}

void DoUnfreeze(object oCreature)
{
    if (!GetIsObjectValid(oCreature)) return;
    RemoveImmobilize(oCreature);
    SetLocalInt(oCreature, "RGX_FROZEN", 0);
}

// Timed-unfreeze landing: fires only when no freeze/unfreeze has
// superseded the one that scheduled it.
void DelayedUnfreeze(object oCreature, int nGen)
{
    if (!GetIsObjectValid(oCreature)) return;
    if (GetLocalInt(oCreature, "RGX_FREEZE_GEN") != nGen) return;
    DoUnfreeze(oCreature);
}

string DoDmFreeze(string sTargetTag, string sParam)
{
    if (sTargetTag == "") return "freeze needs target_tag";
    object oTarget = GetObjectByTag(sTargetTag);
    if (!GetIsObjectValid(oTarget)) return "no such target: " + sTargetTag;
    if (GetObjectType(oTarget) != OBJECT_TYPE_CREATURE)
        return "freeze target is not a creature: " + sTargetTag;
    // Validate the duration before touching any state: a malformed
    // param refuses and changes nothing (StringToFloat("abc") is 0.0,
    // which must not silently mean "unfreeze").
    float fSecs = 0.0;
    if (sParam != "")
    {
        if (!IsNumericString(sParam)) return "bad duration: " + sParam;
        fSecs = StringToFloat(sParam);
        if (fSecs < 0.0) return "bad duration: " + sParam;
    }
    int nGen = GetLocalInt(oTarget, "RGX_FREEZE_GEN") + 1;
    SetLocalInt(oTarget, "RGX_FREEZE_GEN", nGen);
    if (sParam == "")
    {
        ApplyFreeze(oTarget);
        SetBridgeDetail("freeze " + sTargetTag);
        return "";
    }
    if (fSecs == 0.0)
    {
        DoUnfreeze(oTarget);
        SetBridgeDetail("unfreeze " + sTargetTag);
        return "";
    }
    ApplyFreeze(oTarget);
    DelayCommand(fSecs, DelayedUnfreeze(oTarget, nGen));
    SetBridgeDetail("freeze " + sTargetTag + " for " + sParam + "s");
    return "";
}

// inspect - read one object (or area) back into the row's result.
// Interim verb (wire area/object lists supersede it): thin on purpose.

// Double-quoted name for key=value output: embedded quotes stripped,
// capped at 64 chars so one verdict line stays one line.
string QuoteName(string sName)
{
    string sOut = "";
    int nLen = GetStringLength(sName);
    int i;
    for (i = 0; i < nLen; i++)
    {
        string c = GetSubString(sName, i, 1);
        if (c == "\"") continue;
        sOut += c;
        if (GetStringLength(sOut) >= 64) break;
    }
    return "\"" + sOut + "\"";
}

// One-decimal coordinate text, formatted by hand so the verdict does
// not depend on FloatToString width quirks.
string FormatCoord(float f)
{
    int nTenths;
    if (f >= 0.0) nTenths = FloatToInt(f * 10.0 + 0.5);
    else nTenths = FloatToInt(f * 10.0 - 0.5);
    int nWhole = nTenths / 10;
    int nFrac = nTenths % 10;
    if (nFrac < 0) nFrac = -nFrac;
    string s = IntToString(nWhole) + "." + IntToString(nFrac);
    if (nTenths < 0 && nWhole == 0) s = "-" + s;
    return s;
}

string InspectObject(object oObj)
{
    int nType = GetObjectType(oObj);
    string sType = "object";
    if (nType == OBJECT_TYPE_CREATURE) sType = "creature";
    else if (nType == OBJECT_TYPE_DOOR) sType = "door";
    else if (nType == OBJECT_TYPE_PLACEABLE) sType = "placeable";
    else if (nType == OBJECT_TYPE_WAYPOINT) sType = "waypoint";
    else if (nType == OBJECT_TYPE_ITEM) sType = "item";
    vector vPos = GetPositionFromLocation(GetLocation(oObj));
    string s = "inspect type=" + sType
        + " tag=" + GetTag(oObj)
        + " name=" + QuoteName(GetName(oObj))
        + " resref=" + GetResRef(oObj)
        + " area=" + GetTag(GetArea(oObj))
        + " pos=(" + FormatCoord(vPos.x) + "," + FormatCoord(vPos.y) + "," + FormatCoord(vPos.z) + ")";
    if (nType == OBJECT_TYPE_CREATURE)
    {
        int bPc = 0;
        if (GetIsPC(oObj)) bPc = 1;
        int bDm = 0;
        if (GetIsDM(oObj)) bDm = 1;
        s += " hp=" + IntToString(GetCurrentHitPoints(oObj)) + "/" + IntToString(GetMaxHitPoints(oObj))
            + " pc=" + IntToString(bPc)
            + " dm=" + IntToString(bDm)
            + " frozen=" + IntToString(GetLocalInt(oObj, "RGX_FROZEN"));
    }
    else if (nType == OBJECT_TYPE_DOOR)
    {
        s += " locked=" + IntToString(GetLocked(oObj)) + " open=" + IntToString(GetIsOpen(oObj));
    }
    else if (nType == OBJECT_TYPE_PLACEABLE)
    {
        s += " locked=" + IntToString(GetLocked(oObj));
    }
    return s;
}

string DoDmInspect(string sTargetTag)
{
    if (sTargetTag == "") return "inspect needs target_tag";
    object oObj = GetObjectByTag(sTargetTag);
    if (GetIsObjectValid(oObj))
    {
        SetBridgeDetail(InspectObject(oObj));
        return "";
    }
    object oArea = BridgeGetAreaByTag(sTargetTag);
    if (!GetIsObjectValid(oArea)) return "no such target: " + sTargetTag;
    int nCreatures = 0;
    int nPlaceables = 0;
    int nSeen = 0;
    object oIn = GetFirstObjectInArea(oArea);
    while (GetIsObjectValid(oIn) && nSeen < 1000)
    {
        int nType = GetObjectType(oIn);
        if (nType == OBJECT_TYPE_CREATURE) nCreatures++;
        else if (nType == OBJECT_TYPE_PLACEABLE) nPlaceables++;
        nSeen++;
        oIn = GetNextObjectInArea(oArea);
    }
    SetBridgeDetail("inspect type=area tag=" + sTargetTag
        + " name=" + QuoteName(GetName(oArea))
        + " creatures=" + IntToString(nCreatures)
        + " placeables=" + IntToString(nPlaceables));
    return "";
}

// TRUE for the four verbs this file owns. The poller branches on this
// before the stand-in actor gate.
int IsDmVerb(string sAction)
{
    return sAction == "jump" || sAction == "spawn" || sAction == "freeze" || sAction == "inspect";
}

// Dispatches one DM row. Returns "" on success (detail set), or the
// refusal reason. The fallback is unreachable through IsDmVerb but
// keeps the refusal vocabulary identical to the inhabitant path.
string DoDmAction(int nRowId, string sAction, string sActorTag, string sTargetTag, string sLocation, string sParam)
{
    if (sAction == "jump") return DoDmJump(sActorTag, sTargetTag, sLocation);
    if (sAction == "spawn") return DoDmSpawn(nRowId, sActorTag, sTargetTag, sLocation, sParam);
    if (sAction == "freeze") return DoDmFreeze(sTargetTag, sParam);
    if (sAction == "inspect") return DoDmInspect(sTargetTag);
    return "unknown action: " + sAction;
}
