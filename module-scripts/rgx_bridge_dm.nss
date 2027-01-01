// Rougaroux bridge: DM-verb consumer (jump / spawn / freeze / inspect /
// give / area_objects / pcattack). Reconciled 2026-12-15 (rougaroux docs/pack-order.md): this
// consumer is the base; give + inspect-nth folded in from rougaroux
// PR #30, with the idempotency/stack/verdict guards #30 lacked.
//
// Executes the DM verbs the MCP server queues into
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
// Interim verb (wire jump supersedes it): thin on purpose. The
// verdict says "queued", never landed: JumpTo* queues on the actor,
// landing is witnessed by the paired inspect row (nwn-dm-mcp #29).
string DoDmJump(string sActorTag, string sTargetTag, string sLocation)
{
    string sAmbiguous = ActorTagAmbiguity(sActorTag);
    if (sAmbiguous != "") return sAmbiguous;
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
        SetBridgeDetail("queued jump " + JumpeeLabel(oJumpee) + " to " + GetTag(GetArea(oTarget)) + " at " + sTargetTag);
        return "";
    }
    if (sLocation != "")
    {
        location lDest = ParseBridgeLocation(sLocation);
        if (!GetIsObjectValid(GetAreaFromLocation(lDest))) return "bad location: " + sLocation;
        AssignCommand(oJumpee, JumpToLocation(lDest));
        SetBridgeDetail("queued jump " + JumpeeLabel(oJumpee) + " to " + GetTag(GetAreaFromLocation(lDest)) + " (" + sLocation + ")");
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
        string sAmbiguous = ActorTagAmbiguity(sActorTag);
        if (sAmbiguous != "") return sAmbiguous;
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
        SetBridgeDetail("frozen indefinite " + sTargetTag);
        return "";
    }
    if (fSecs == 0.0)
    {
        DoUnfreeze(oTarget);
        SetBridgeDetail("unfrozen " + sTargetTag);
        return "";
    }
    ApplyFreeze(oTarget);
    DelayCommand(fSecs, DelayedUnfreeze(oTarget, nGen));
    SetBridgeDetail("frozen " + sParam + "s " + sTargetTag);
    return "";
}

// inspect - read one object (or area) back into the row's result.
// Interim verb (wire area/object lists supersede it): thin on purpose.
// The oid:<hex> field is load-bearing: player_resolve_tag parses it
// (bridge.py parse_inspect_result) to hand target verbs a live oid.
// The first reconciled consumer omitted it (2026-12-15 regression:
// tag-to-oid proven against the old consumer, dead against this one).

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
        + " oid:" + ObjectToString(oObj)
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

// Resolve the Nth object by tag (folded from rougaroux PR #30): PCs
// by iteration matching GetTag first (the #27 path), nth counting
// across the PC matches then the GetObjectByTag matches. Tags shared
// by several objects (RiverthrowVillager, Villager) were first-match
// only without it; later matches had no seat-reachable oid.
object ResolveBridgeObjectNth(string sTag, int nNth)
{
    object oPC = GetFirstPC();
    while (GetIsObjectValid(oPC))
    {
        if (GetTag(oPC) == sTag)
        {
            if (nNth == 0) return oPC;
            nNth--;
        }
        oPC = GetNextPC();
    }
    return GetObjectByTag(sTag, nNth);
}

string DoDmInspect(string sTargetTag, string sParam)
{
    if (sTargetTag == "") return "inspect needs target_tag";
    // param = nth match (empty = 0, first match). Garbage refuses
    // before any resolution: StringToInt("abc") is 0, which must not
    // silently mean first match.
    int nNth = 0;
    if (sParam != "")
    {
        if (!IsIntegerString(sParam)) return "bad nth: " + sParam;
        nNth = StringToInt(sParam);
        if (nNth < 0) return "inspect nth must be >= 0";
    }
    object oObj = ResolveBridgeObjectNth(sTargetTag, nNth);
    if (GetIsObjectValid(oObj))
    {
        SetBridgeDetail(InspectObject(oObj) + " nth=" + IntToString(nNth));
        return "";
    }
    if (nNth > 0) return "no such target: " + sTargetTag + " (nth " + IntToString(nNth) + ")";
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
    SetBridgeDetail("inspect type=area oid:" + ObjectToString(oArea)
        + " tag=" + sTargetTag
        + " name=" + QuoteName(GetName(oArea))
        + " creatures=" + IntToString(nCreatures)
        + " placeables=" + IntToString(nPlaceables)
        + " nth=0");
    return "";
}

// give - create an item on a recipient (folded from rougaroux PR #30;
// enqueue tool is dm_give, nwn-dm-mcp PR #79: param = item resref,
// message = stack size, target_tag = recipient). Recipient resolution
// covers creature tags, PC bridge tags, and PC names (GetObjectByTag
// cannot see PCs; a non-creature tagged with a PC name must not
// shadow that PC - the name fallback fires on invalid OR
// non-creature, and no PC match leaves the target untouched so the
// not-a-creature refusal stands verbatim).
//
// Idempotency (the guard #30 lacked, same shape as spawn): the item
// is created with deterministic tag RGX_GIVE_<rowid>; a requeued row
// finds that tag first - matching resref verdicts done "(already
// given)", different resref refuses. Create+marker are atomic.
// Residuals are witness legs, not assumptions (pack-order point 2):
// stackable merge may eat the tag when the recipient already holds
// the resref (fallback then: SetLocalInt on the recipient keyed by
// rowid set before create, at-most-once); an item consumed before
// requeue duplicates (accepted; a dropped item is caught by the
// global tag check). Stack is bounded both ends: garbage, <1, and
// >100 refuse before any state change.
string DoDmGive(int nRowId, string sTargetTag, string sMessage, string sParam)
{
    if (sParam == "") return "give needs a resref in param";
    if (GetStringLength(sParam) > 16) return "bad resref: " + sParam;
    if (sTargetTag == "") return "give needs target_tag";
    int nStack = 1;
    if (sMessage != "")
    {
        if (!IsIntegerString(sMessage)) return "bad stack: " + sMessage;
        nStack = StringToInt(sMessage);
        if (nStack < 1) return "bad stack: " + sMessage;
        if (nStack > 100) return "stack too large: " + sMessage;
    }
    object oTarget = ResolveBridgeObjectNth(sTargetTag, 0);
    if (!GetIsObjectValid(oTarget)
        || GetObjectType(oTarget) != OBJECT_TYPE_CREATURE)
    {
        object oPC = GetFirstPC();
        while (GetIsObjectValid(oPC))
        {
            if (GetName(oPC) == sTargetTag) { oTarget = oPC; break; }
            oPC = GetNextPC();
        }
    }
    if (!GetIsObjectValid(oTarget)) return "no such recipient: " + sTargetTag;
    if (GetObjectType(oTarget) != OBJECT_TYPE_CREATURE)
        return "give recipient is not a creature: " + sTargetTag;
    string sTag = "RGX_GIVE_" + IntToString(nRowId);
    object oExisting = GetObjectByTag(sTag);
    if (GetIsObjectValid(oExisting))
    {
        if (GetResRef(oExisting) == sParam)
        {
            // Name the item's actual possessor, not the row's
            // recipient: the item may have moved since the first
            // execution, and "to=<recipient>" would misstate where
            // it is now.
            object oPossessor = GetItemPossessor(oExisting);
            string sHeldBy = "none";
            if (GetIsObjectValid(oPossessor))
                sHeldBy = GetName(oPossessor);
            SetBridgeDetail("give " + sParam + " as " + sTag
                + " oid=" + ObjectToString(oExisting)
                + " held_by=" + sHeldBy
                + " stack=" + IntToString(GetItemStackSize(oExisting))
                + " (already given)");
            return "";
        }
        return "tag already exists: " + sTag;
    }
    object oItem = CreateItemOnObject(sParam, oTarget, nStack, sTag);
    if (!GetIsObjectValid(oItem)) return "resref not found: " + sParam;
    SetBridgeDetail("give " + sParam + " as " + GetTag(oItem)
        + " oid=" + ObjectToString(oItem)
        + " to=" + GetName(oTarget)
        + " stack=" + IntToString(GetItemStackSize(oItem)));
    return "";
}

// area_objects - enumerate live objects in one area (target_tag =
// area tag, param = optional type filter, message = optional offset
// into the matching set). Census lane (Dec 27 2026): a set trap in
// zomarr_blynorbb streamed no oid to setter/DM seats and its tag
// refused tag resolution, so neither inspect-by-tag nor the wire
// could name it; area enumeration is the server-side path that can.
// GetFirstObjectInArea is the iteration inspect-area already uses
// for its counts; whether it yields trigger objects (a set trap is
// a trigger) is the spike-witness question this verb exists to
// answer - the filter=all form reports every type it does yield,
// and trapped objects carry trap=<GetTrapBaseType> so a trap entry
// is recognisable even when its tag is empty. Page size is capped
// (40 entries) so one verdict row stays bounded; next=<offset|-1>
// is the continuation. Entry tag/resref "-" means empty.
string AreaObjectTypeName(int nType)
{
    if (nType == OBJECT_TYPE_CREATURE) return "creature";
    if (nType == OBJECT_TYPE_ITEM) return "item";
    if (nType == OBJECT_TYPE_TRIGGER) return "trigger";
    if (nType == OBJECT_TYPE_DOOR) return "door";
    if (nType == OBJECT_TYPE_AREA_OF_EFFECT) return "aoe";
    if (nType == OBJECT_TYPE_WAYPOINT) return "waypoint";
    if (nType == OBJECT_TYPE_PLACEABLE) return "placeable";
    if (nType == OBJECT_TYPE_STORE) return "store";
    if (nType == OBJECT_TYPE_ENCOUNTER) return "encounter";
    // No OBJECT_TYPE_SOUND constant exists in NWScript (the
    // set ends at ENCOUNTER / AREA_OF_EFFECT), so a sound
    // object reports as the "object" fallback and has no
    // type filter; do not invent a numeric value for it.
    return "object";
}

// Filter name -> OBJECT_TYPE_* value; -1 = all, -2 = unknown name.
int AreaObjectTypeFilter(string sFilter)
{
    if (sFilter == "" || sFilter == "all") return -1;
    if (sFilter == "creature") return OBJECT_TYPE_CREATURE;
    if (sFilter == "item") return OBJECT_TYPE_ITEM;
    if (sFilter == "trigger") return OBJECT_TYPE_TRIGGER;
    if (sFilter == "door") return OBJECT_TYPE_DOOR;
    if (sFilter == "aoe") return OBJECT_TYPE_AREA_OF_EFFECT;
    if (sFilter == "waypoint") return OBJECT_TYPE_WAYPOINT;
    if (sFilter == "placeable") return OBJECT_TYPE_PLACEABLE;
    if (sFilter == "store") return OBJECT_TYPE_STORE;
    if (sFilter == "encounter") return OBJECT_TYPE_ENCOUNTER;
    return -2;
}

string DoDmAreaObjects(string sTargetTag, string sMessage, string sParam)
{
    if (sTargetTag == "") return "area_objects needs target_tag (area tag)";
    int nFilter = AreaObjectTypeFilter(sParam);
    if (nFilter == -2) return "bad type filter: " + sParam;
    int nOffset = 0;
    if (sMessage != "")
    {
        if (!IsIntegerString(sMessage)) return "bad offset: " + sMessage;
        nOffset = StringToInt(sMessage);
        if (nOffset < 0) return "area_objects offset must be >= 0";
    }
    object oArea = BridgeGetAreaByTag(sTargetTag);
    if (!GetIsObjectValid(oArea)) return "no such area: " + sTargetTag;
    int nTotal = 0;
    int nShown = 0;
    int nSeen = 0;
    string sEntries = "";
    object oIn = GetFirstObjectInArea(oArea);
    while (GetIsObjectValid(oIn) && nSeen < 10000)
    {
        nSeen++;
        int nType = GetObjectType(oIn);
        if (nFilter == -1 || nType == nFilter)
        {
            if (nTotal >= nOffset && nShown < 40)
            {
                string sTag = GetTag(oIn);
                if (sTag == "") sTag = "-";
                string sResRef = GetResRef(oIn);
                if (sResRef == "") sResRef = "-";
                vector vPos = GetPositionFromLocation(GetLocation(oIn));
                if (nShown > 0) sEntries += "; ";
                sEntries += "oid:" + ObjectToString(oIn)
                    + " type=" + AreaObjectTypeName(nType)
                    + " tag=" + sTag
                    + " resref=" + sResRef
                    + " pos=(" + FormatCoord(vPos.x) + "," + FormatCoord(vPos.y) + "," + FormatCoord(vPos.z) + ")";
                if (GetIsTrapped(oIn))
                    sEntries += " trap=" + IntToString(GetTrapBaseType(oIn));
                nShown++;
            }
            nTotal++;
        }
        oIn = GetNextObjectInArea(oArea);
    }
    int nNext = -1;
    if (nOffset + nShown < nTotal) nNext = nOffset + nShown;
    string sFilterName = sParam;
    if (sFilterName == "") sFilterName = "all";
    int nScanTruncated = 0;
    if (GetIsObjectValid(oIn)) nScanTruncated = 1;
    SetBridgeDetail("area_objects area=" + sTargetTag
        + " oid:" + ObjectToString(oArea)
        + " filter=" + sFilterName
        + " total=" + IntToString(nTotal)
        + " offset=" + IntToString(nOffset)
        + " shown=" + IntToString(nShown)
        + " next=" + IntToString(nNext)
        + " scan_truncated=" + IntToString(nScanTruncated)
        + " entries=[" + sEntries + "]");
    return "";
}

// pcattack - script-forced ActionAttack on a PC actor. Witness
// bypass, not a wire verb: it proves discharge (ammo/hp), never
// gui-less parity, and every record of it must say script-forced.
// actor_tag is REQUIRED and must name a non-DM PC: the empty-tag
// DM-avatar default is refused here so a malformed row can never
// drive the DM seat. param = target nth (empty = 0), validated
// like inspect. The verdict says "queued", never discharged:
// ActionAttack queues on the actor (jump convention); discharge
// is witnessed externally (stack delta / hp / combat chat).
// Not idempotent: claim-before-execute is the only guard, a
// requeued row attacks again.
string DoDmPcAttack(string sActorTag, string sTargetTag, string sParam)
{
    if (sActorTag == "") return "pcattack needs actor_tag";
    if (sTargetTag == "") return "pcattack needs target_tag";
    int nNth = 0;
    if (sParam != "")
    {
        if (!IsIntegerString(sParam)) return "bad nth: " + sParam;
        nNth = StringToInt(sParam);
        if (nNth < 0) return "pcattack nth must be >= 0";
    }
    string sAmbiguous = ActorTagAmbiguity(sActorTag);
    if (sAmbiguous != "") return sAmbiguous;
    object oActor = ResolveDmActor(sActorTag);
    if (!GetIsObjectValid(oActor)) return "no such actor: " + sActorTag;
    if (!GetIsPC(oActor) || GetIsDM(oActor))
        return "pcattack actor is not a player character: " + sActorTag;
    object oTarget = ResolveBridgeObjectNth(sTargetTag, nNth);
    if (!GetIsObjectValid(oTarget)) return "no such target: " + sTargetTag;
    if (GetObjectType(oTarget) != OBJECT_TYPE_CREATURE)
        return "pcattack target is not a creature: " + sTargetTag;
    if (oTarget == oActor) return "pcattack target is the actor";
    if (GetArea(oTarget) != GetArea(oActor))
        return "pcattack target is in another area: " + sTargetTag;
    if (GetIsDead(oTarget)) return "pcattack target is dead: " + sTargetTag;
    float fDist = GetDistanceBetween(oActor, oTarget);
    AssignCommand(oActor, ClearAllActions());
    AssignCommand(oActor, ActionAttack(oTarget));
    SetBridgeDetail("pcattack script-forced actor=" + sActorTag
        + " target=" + sTargetTag
        + " oid:" + ObjectToString(oTarget)
        + " area=" + GetTag(GetArea(oActor))
        + " dist=" + FormatCoord(fDist)
        + " nth=" + IntToString(nNth));
    return "";
}

// TRUE for the seven verbs this file owns. Actor bypass is exactly
// inspect/spawn/give/freeze/jump/area_objects/pcattack: DM verbs never need a stand-in. The poller branches on this
// before the stand-in actor gate.
int IsDmVerb(string sAction)
{
    return sAction == "jump" || sAction == "spawn" || sAction == "freeze" || sAction == "inspect" || sAction == "give" || sAction == "area_objects" || sAction == "pcattack";
}

// Dispatches one DM row. Returns "" on success (detail set), or the
// refusal reason. The fallback is unreachable through IsDmVerb but
// keeps the refusal vocabulary identical to the inhabitant path.
string DoDmAction(int nRowId, string sAction, string sActorTag, string sTargetTag, string sLocation, string sMessage, string sParam)
{
    if (sAction == "jump") return DoDmJump(sActorTag, sTargetTag, sLocation);
    if (sAction == "spawn") return DoDmSpawn(nRowId, sActorTag, sTargetTag, sLocation, sParam);
    if (sAction == "freeze") return DoDmFreeze(sTargetTag, sParam);
    if (sAction == "inspect") return DoDmInspect(sTargetTag, sParam);
    if (sAction == "give") return DoDmGive(nRowId, sTargetTag, sMessage, sParam);
    if (sAction == "area_objects") return DoDmAreaObjects(sTargetTag, sMessage, sParam);
    if (sAction == "pcattack") return DoDmPcAttack(sActorTag, sTargetTag, sParam);
    return "unknown action: " + sAction;
}
