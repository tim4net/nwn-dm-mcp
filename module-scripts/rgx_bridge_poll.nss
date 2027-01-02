// Rougaroux bridge: heartbeat poller. Drains bridge_action_queue (the
// world SQLite DB, via NWNX_SQL) one row per heartbeat, oldest first.
//
// Two verb classes share the queue:
//   inhabitant verbs (move/speak/follow/wait/attack) drive the stand-in
//     NPC tagged RGX_MOUTHPIECE - Célie, until more agent NPCs exist.
//     Actions queue on the actor in order; the engine sequences them,
//     so a wait issued after a move runs after the move finishes.
//   DM verbs (jump/spawn/freeze/inspect/give/area_objects/pcattack) execute in-engine for the MCP
//     DM client (rgx_bridge_dm.nss). They branch before the stand-in
//     actor gate: spawn/freeze/inspect need no actor, and jump's
//     default actor is the DM avatar, not the stand-in. give needs
//     no actor at all (recipient is the target).
//
// Every row is claimed before execution (pending -> processing, see
// ClaimRow in rgx_bridge_inc.nss); a row the server cannot perform is
// marked 'refused' with the reason in `result`, never left pending and
// never faked: a stuck row would block every row behind it. Every
// dispatch/refusal is written to the server log as a BRIDGE line -
// the done/refused line only after the verdict write is read back
// verified (FinishRow in rgx_bridge_inc.nss retries a locked-DB
// write instead of logging a verdict that did not persist):
//   podman logs nwn-server | grep BRIDGE
//
// Design: docs/dm-action-consumer-design.md (this repo).
#include "rgx_bridge_inc"
#include "rgx_bridge_dm"

// Execute one inhabitant action on the actor. Returns "" on success,
// or the refusal reason when the server will not perform it. Body
// preserved from the deployed consumer; the only behavior change is
// underneath it - ParseBridgeLocation is now the hardened include
// version (garbage coordinates refuse instead of becoming 0.0, area
// resolution is area-only).
string DoBridgeAction(object oActor, string sAction, string sTargetTag, string sLocation, string sMessage, string sParam)
{
    object oTarget;
    if (sAction == "speak")
    {
        if (sMessage == "") return "speak needs a message";
        AssignCommand(oActor, SpeakString(sMessage));
        return "";
    }
    if (sAction == "move")
    {
        if (sTargetTag != "")
        {
            oTarget = GetObjectByTag(sTargetTag);
            if (!GetIsObjectValid(oTarget)) return "no such target: " + sTargetTag;
            AssignCommand(oActor, ActionMoveToObject(oTarget));
            return "";
        }
        if (sLocation != "")
        {
            location lDest = ParseBridgeLocation(sLocation);
            if (!GetIsObjectValid(GetAreaFromLocation(lDest))) return "bad location: " + sLocation;
            AssignCommand(oActor, ActionMoveToLocation(lDest));
            return "";
        }
        return "move needs target_tag or location";
    }
    if (sAction == "follow")
    {
        if (sTargetTag == "") return "follow needs target_tag";
        oTarget = GetObjectByTag(sTargetTag);
        if (!GetIsObjectValid(oTarget)) return "no such target: " + sTargetTag;
        float fDist = 2.0;
        if (sParam != "") fDist = StringToFloat(sParam);
        AssignCommand(oActor, ActionForceFollowObject(oTarget, fDist));
        return "";
    }
    if (sAction == "wait")
    {
        float fSecs = 6.0;
        if (sParam != "") fSecs = StringToFloat(sParam);
        AssignCommand(oActor, ActionWait(fSecs));
        return "";
    }
    if (sAction == "attack")
    {
        if (sTargetTag == "") return "attack needs target_tag";
        oTarget = GetObjectByTag(sTargetTag);
        if (!GetIsObjectValid(oTarget)) return "no such target: " + sTargetTag;
        if (GetObjectType(oTarget) != OBJECT_TYPE_CREATURE) return "attack target is not a creature: " + sTargetTag;
        AssignCommand(oActor, ActionAttack(oTarget));
        return "";
    }
    return "unknown action: " + sAction;
}

// Takes the oldest pending action and performs (or refuses) it.
// Returns FALSE when the queue is empty or the query fails.
int ProcessFirstPending()
{
    NWNX_SQL_PrepareQuery("SELECT id, actor_tag, action, target_tag, location, message, param FROM bridge_action_queue WHERE status = ? ORDER BY id ASC LIMIT 1");
    NWNX_SQL_PreparedString(0, "pending");
    if (!NWNX_SQL_ExecutePreparedQuery()) return FALSE;
    if (!NWNX_SQL_ReadyToReadNextRow()) return FALSE;
    NWNX_SQL_ReadNextRow();
    int nId = StringToInt(NWNX_SQL_ReadDataInActiveRow(0));
    string sActorTag = NWNX_SQL_ReadDataInActiveRow(1);
    string sAction = NWNX_SQL_ReadDataInActiveRow(2);
    string sTargetTag = NWNX_SQL_ReadDataInActiveRow(3);
    string sLocation = NWNX_SQL_ReadDataInActiveRow(4);
    string sMessage = NWNX_SQL_ReadDataInActiveRow(5);
    string sParam = NWNX_SQL_ReadDataInActiveRow(6);
    // Claim before execute: pending -> processing. A lost claim means
    // the row is no longer ours to run; log it and move on.
    if (!ClaimRow(nId))
    {
        LogBridge(sAction, nId, " claim lost");
        return TRUE;
    }
    // DM verbs branch before the stand-in actor gate below.
    if (IsDmVerb(sAction))
    {
        ClearBridgeDetail();
        string sDmRefusal = DoDmAction(nId, sAction, sActorTag, sTargetTag, sLocation, sMessage, sParam);
        if (sDmRefusal == "")
        {
            string sDetail = GetBridgeDetail();
            if (sDetail == "") sDetail = sAction;
            FinishRow(nId, sAction, "done", "done: " + sDetail, " done");
        }
        else
        {
            FinishRow(nId, sAction, "refused", sDmRefusal, " refused: " + sDmRefusal);
        }
        return TRUE;
    }
    if (sActorTag == "") sActorTag = BRIDGE_ACTOR_TAG;
    string sAmbiguous = ActorTagAmbiguity(sActorTag);
    if (sAmbiguous != "")
    {
        FinishRow(nId, sAction, "refused", sAmbiguous, " refused: " + sAmbiguous);
        return TRUE;
    }
    object oActor = GetObjectByTag(sActorTag);
    if (!GetIsObjectValid(oActor))
    {
        string sWhy = "no stand-in in world (tag " + sActorTag + ")";
        FinishRow(nId, sAction, "refused", sWhy, " refused: " + sWhy);
        return TRUE;
    }
    string sRefusal = DoBridgeAction(oActor, sAction, sTargetTag, sLocation, sMessage, sParam);
    if (sRefusal == "")
    {
        FinishRow(nId, sAction, "done", "done: " + sAction, " done");
    }
    else
    {
        FinishRow(nId, sAction, "refused", sRefusal, " refused: " + sRefusal);
    }
    return TRUE;
}

void main()
{
    // One action per heartbeat: actions take real time (a walk, a fight),
    // and stacking them would queue conflicting commands on the actor.
    // DM verbs are instant but keep the same pacing - uniform audit
    // shape, bounded per-heartbeat work (design §1).
    ProcessFirstPending();
}
