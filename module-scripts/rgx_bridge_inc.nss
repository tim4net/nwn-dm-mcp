// Rougaroux bridge: shared helpers for the queue consumer.
//
// Split out of rgx_bridge_poll.nss for the DM-action consumer (design:
// docs/dm-action-consumer-design.md). Holds the pieces both verb classes
// share: the stand-in actor tag, the hardened location parser, the
// claim/verdict SQL, BRIDGE log lines, DM-actor resolution, numeric
// validation, and the success-detail plumbing DM verbs use to report
// richer verdicts than "done: <action>".
//
// Include order: this file includes nwnx_sql; rgx_bridge_poll includes
// this file first, then rgx_bridge_dm. Do not include nwnx_sql again.
#include "nwnx_sql"

// The stand-in NPC the inhabitant verbs drive (Célie). DM verbs do not
// default to it: their default actor is the DM avatar (ResolveDmActor).
const string BRIDGE_ACTOR_TAG = "RGX_MOUTHPIECE";

// Module local carrying a DM verb's success detail from DoDmAction back
// to the poller, which composes the verdict as "done: <detail>".
const string RGX_BRIDGE_DETAIL = "RGX_BRIDGE_DETAIL";

// TRUE when s is a plain decimal number: optional leading '-', digits,
// at most one '.', at least one digit. StringToFloat alone is not a
// validator - it maps garbage to 0.0, which used to turn a malformed
// location into a silent teleport to the area origin.
int IsNumericString(string s)
{
    int nLen = GetStringLength(s);
    if (nLen == 0) return FALSE;
    int bSeenDigit = FALSE;
    int bSeenDot = FALSE;
    int i;
    for (i = 0; i < nLen; i++)
    {
        string c = GetSubString(s, i, 1);
        if (FindSubString("0123456789", c) >= 0)
        {
            bSeenDigit = TRUE;
        }
        else if (c == ".")
        {
            if (bSeenDot) return FALSE;
            bSeenDot = TRUE;
        }
        else if (c == "-" && i == 0)
        {
            // sign; a digit must still follow (checked below)
        }
        else
        {
            return FALSE;
        }
    }
    return bSeenDigit;
}

// TRUE when s is a plain integer: optional leading '-', at least one
// digit, nothing else, at most 9 digits. IsNumericString would let
// "1.5" through to StringToInt (which reads 1); nth/stack params
// must refuse garbage whole, never collapse to a plausible number.
// The digit cap keeps StringToInt inside int range: an uncapped
// huge digit string overflows and can wrap back into a plausible
// stack/nth value, defeating the bounds checked after conversion.
int IsIntegerString(string s)
{
    int nLen = GetStringLength(s);
    if (nLen == 0) return FALSE;
    int i = 0;
    if (GetSubString(s, 0, 1) == "-") i = 1;
    if (i >= nLen) return FALSE;
    if (nLen - i > 9) return FALSE;
    for (; i < nLen; i++)
    {
        if (FindSubString("0123456789", GetSubString(s, i, 1)) < 0)
            return FALSE;
    }
    return TRUE;
}

// Area-only resolution by tag (design decision 7). Stock EE nwscript.nss
// has no engine GetAreaByTag, so this iterates the module's areas and
// matches tags - unlike GetObjectByTag it can never return a non-area
// object that happens to share the tag. Returns OBJECT_INVALID when no
// area carries the tag.
object BridgeGetAreaByTag(string sTag)
{
    if (sTag == "") return OBJECT_INVALID;
    object oArea = GetFirstArea();
    while (GetIsObjectValid(oArea))
    {
        if (GetTag(oArea) == sTag) return oArea;
        oArea = GetNextArea();
    }
    return OBJECT_INVALID;
}

// Parse "area_tag:x:y:z" into a location. Hardened over the deployed
// version: exactly three ':' separators, a non-empty area tag, and
// numeric coordinates (IsNumericString) are all required - a garbage
// coordinate now refuses instead of silently becoming 0.0. Returns a
// location whose area is OBJECT_INVALID when the format is bad or the
// area tag resolves to nothing (same failure shape as before; callers
// check GetAreaFromLocation).
location ParseBridgeLocation(string sLoc)
{
    location lBad = Location(OBJECT_INVALID, Vector(0.0, 0.0, 0.0), 0.0);
    int i1 = FindSubString(sLoc, ":");
    if (i1 <= 0) return lBad;
    int i2 = FindSubString(sLoc, ":", i1 + 1);
    if (i2 < 0) return lBad;
    int i3 = FindSubString(sLoc, ":", i2 + 1);
    if (i3 < 0) return lBad;
    if (FindSubString(sLoc, ":", i3 + 1) >= 0) return lBad;
    string sArea = GetSubString(sLoc, 0, i1);
    string sX = GetSubString(sLoc, i1 + 1, i2 - i1 - 1);
    string sY = GetSubString(sLoc, i2 + 1, i3 - i2 - 1);
    string sZ = GetSubString(sLoc, i3 + 1, GetStringLength(sLoc) - i3 - 1);
    if (!IsNumericString(sX)) return lBad;
    if (!IsNumericString(sY)) return lBad;
    if (!IsNumericString(sZ)) return lBad;
    object oArea = BridgeGetAreaByTag(sArea);
    if (!GetIsObjectValid(oArea)) return lBad;
    return Location(oArea, Vector(StringToFloat(sX), StringToFloat(sY), StringToFloat(sZ)), 0.0);
}

// One BRIDGE audit line. sTail is " done", " refused: <reason>",
// " claim lost", or a verdict-write failure note - the done/refused
// shapes are identical to the deployed consumer's lines.
void LogBridge(string sAction, int nId, string sTail)
{
    PrintString("BRIDGE [" + sAction + "] #" + IntToString(nId) + sTail);
}

// One verdict write attempt: the UPDATE, then a readback verify.
// Returns TRUE only when the row's persisted status is sStatus. The
// readback is the point: on the spike run a verdict UPDATE failed
// once with SQLite database-is-locked and the row stranded in
// 'processing' while the log printed done (Saskia's matrix run 4).
// Checking the execute result alone trusts one signal; reading the
// row back proves the verdict actually landed, whatever failed.
int WriteVerdict(int nId, string sStatus, string sResult)
{
    NWNX_SQL_PrepareQuery("UPDATE bridge_action_queue SET status = ?, result = ?, sent_at = CURRENT_TIMESTAMP WHERE id = " + IntToString(nId));
    NWNX_SQL_PreparedString(0, sStatus);
    NWNX_SQL_PreparedString(1, sResult);
    if (!NWNX_SQL_ExecutePreparedQuery()) return FALSE;
    NWNX_SQL_PrepareQuery("SELECT status FROM bridge_action_queue WHERE id = " + IntToString(nId));
    if (!NWNX_SQL_ExecutePreparedQuery()) return FALSE;
    if (!NWNX_SQL_ReadyToReadNextRow()) return FALSE;
    NWNX_SQL_ReadNextRow();
    return NWNX_SQL_ReadDataInActiveRow(0) == sStatus;
}

void RetryFinishRow(int nId, string sAction, string sStatus, string sResult, string sLogTail, int nAttemptsLeft);

// Delayed verdict retry: re-attempts the exact verdict write (never
// re-executes the action - a re-run speak would double-speak). The
// done/refused log line prints only after a verified write; when the
// retries run out the failure is logged honestly and the row stays
// 'processing', where rgx_bridge_init's load requeue remains the
// backstop - the containment that already worked on the spike run.
void RetryFinishRow(int nId, string sAction, string sStatus, string sResult, string sLogTail, int nAttemptsLeft)
{
    if (WriteVerdict(nId, sStatus, sResult))
    {
        LogBridge(sAction, nId, sLogTail);
        return;
    }
    if (nAttemptsLeft > 0)
    {
        DelayCommand(2.0, RetryFinishRow(nId, sAction, sStatus, sResult, sLogTail, nAttemptsLeft - 1));
        return;
    }
    LogBridge(sAction, nId, " verdict write failed (row left processing for load requeue)");
}

// Marks one queue row finished: status 'done' or 'refused', with the
// result text and a sent_at stamp - and logs the outcome only once
// the verdict is verified persisted. A failed first write (database
// locked by a concurrent writer is the observed case) logs a retry
// note instead of done/refused and schedules RetryFinishRow.
void FinishRow(int nId, string sAction, string sStatus, string sResult, string sLogTail)
{
    if (WriteVerdict(nId, sStatus, sResult))
    {
        LogBridge(sAction, nId, sLogTail);
        return;
    }
    LogBridge(sAction, nId, " verdict write failed, retrying");
    DelayCommand(2.0, RetryFinishRow(nId, sAction, sStatus, sResult, sLogTail, 5));
}

// Claims one pending row before executing it: pending -> processing,
// guarded on the row still being pending. Returns TRUE when this poller
// owns the row (exactly one row updated). With a single poller the
// claim cannot be lost today; the guard is cheap insurance against a
// future second consumer and double-dispatch bugs, and it makes a
// crash mid-action visible in the DB (rgx_bridge_init requeues stuck
// 'processing' rows on load). Status strings are bound parameters; the
// id is an engine int.
int ClaimRow(int nId)
{
    NWNX_SQL_PrepareQuery("UPDATE bridge_action_queue SET status = ? WHERE id = " + IntToString(nId) + " AND status = ?");
    NWNX_SQL_PreparedString(0, "processing");
    NWNX_SQL_PreparedString(1, "pending");
    NWNX_SQL_ExecutePreparedQuery();
    return NWNX_SQL_GetAffectedRows() == 1;
}

// Success-detail plumbing: DM verbs SetBridgeDetail on success; the
// poller clears it before dispatch and composes "done: <detail>".
void SetBridgeDetail(string sDetail)
{
    SetLocalString(GetModule(), RGX_BRIDGE_DETAIL, sDetail);
}

string GetBridgeDetail()
{
    return GetLocalString(GetModule(), RGX_BRIDGE_DETAIL);
}

void ClearBridgeDetail()
{
    DeleteLocalString(GetModule(), RGX_BRIDGE_DETAIL);
}

// Duplicate-PC-tag guard (#27): the same character can be in world
// on two seats at once (rig + tester seat both carrying RGX_PC2,
// 2026-12-15), and first-match resolution then acts on whichever PC
// iteration reaches first - a location jump reported done while the
// intended PC never moved. Returns the refusal reason when more
// than one PC carries sTag, "" when the tag names at most one PC.
// Callers refuse before resolving; acting on an ambiguous actor is
// never better than refusing the row.
string ActorTagAmbiguity(string sTag)
{
    if (sTag == "") return "";
    int nMatches = 0;
    object oPc = GetFirstPC();
    while (GetIsObjectValid(oPc))
    {
        if (GetTag(oPc) == sTag) nMatches++;
        oPc = GetNextPC();
    }
    if (nMatches > 1)
        return "ambiguous actor tag: " + sTag + " (" + IntToString(nMatches) + " PCs)";
    return "";
}

// Resolves the actor a DM verb drives. Empty tag -> the DM avatar
// (first PC with GetIsDM); a given tag -> that object, whatever its
// type (callers distinguish "no such actor" from "not a creature" for
// their refusal text). OBJECT_INVALID when nothing resolves. A given
// tag resolves PCs by iteration first (GetObjectByTag cannot see PCs
// - the #27 refusal path), then falls back to GetObjectByTag.
object ResolveDmActor(string sActorTag)
{
    if (sActorTag != "")
    {
        object oPc = GetFirstPC();
        while (GetIsObjectValid(oPc))
        {
            if (GetTag(oPc) == sActorTag) return oPc;
            oPc = GetNextPC();
        }
        return GetObjectByTag(sActorTag);
    }
    object oPc = GetFirstPC();
    while (GetIsObjectValid(oPc))
    {
        if (GetIsDM(oPc)) return oPc;
        oPc = GetNextPC();
    }
    return OBJECT_INVALID;
}
