// Rougaroux bridge: one-time setup on module load.
// Creates the bridge action queue + character journal tables in the world
// SQLite DB (via NWNX_SQL). Same conventions as rgx_dm_init: no string
// literals in DDL (the NWNX_SQL prepared-query layer mangles them),
// no column defaults - inserters set every value explicitly.
//
// Tables (see docs/bridge-hooks.md for the full contract):
//   bridge_action_queue - one row per agent action, drained by rgx_bridge_poll
//   bridge_journal      - character journal entries, written by the bridge
//                         service, readable in-world (conversation hook owed)
//
// Also requeues rows stuck in 'processing': a row in that state at load
// means the module died between claim and verdict. Requeueing is the
// at-least-once baseline; exactly-once effect comes from per-verb
// idempotency in the consumer (design §2).
#include "nwnx_sql"

void main()
{
    NWNX_SQL_PrepareQuery("CREATE TABLE IF NOT EXISTS bridge_action_queue ("
        + "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        + "created_at TEXT, "
        + "actor_tag TEXT, "
        + "action TEXT NOT NULL, "
        + "target_tag TEXT, "
        + "location TEXT, "
        + "message TEXT, "
        + "param TEXT, "
        + "status TEXT NOT NULL, "
        + "result TEXT, "
        + "sent_at TEXT)");
    NWNX_SQL_ExecutePreparedQuery();
    NWNX_SQL_PrepareQuery("CREATE TABLE IF NOT EXISTS bridge_journal ("
        + "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        + "created_at TEXT, "
        + "author TEXT, "
        + "entry TEXT NOT NULL, "
        + "status TEXT NOT NULL)");
    NWNX_SQL_ExecutePreparedQuery();
    // Count the stuck rows BEFORE requeueing them. The obvious source
    // for this number, NWNX_SQL_GetAffectedRows() after the UPDATE,
    // printed 0 on the spike run even when a stuck row demonstrably
    // requeued and completed (Saskia's matrix run 4) - and this log
    // line is the operator's only recovery visibility, so it must not
    // lie. A pre-count is unambiguous.
    int nStuck = 0;
    NWNX_SQL_PrepareQuery("SELECT COUNT(*) FROM bridge_action_queue WHERE status = ?");
    NWNX_SQL_PreparedString(0, "processing");
    if (NWNX_SQL_ExecutePreparedQuery() && NWNX_SQL_ReadyToReadNextRow())
    {
        NWNX_SQL_ReadNextRow();
        nStuck = StringToInt(NWNX_SQL_ReadDataInActiveRow(0));
    }
    NWNX_SQL_PrepareQuery("UPDATE bridge_action_queue SET status = ? WHERE status = ?");
    NWNX_SQL_PreparedString(0, "pending");
    NWNX_SQL_PreparedString(1, "processing");
    NWNX_SQL_ExecutePreparedQuery();
    PrintString("BRIDGE: requeued " + IntToString(nStuck) + " stuck processing rows");
    PrintString("BRIDGE: init complete (action queue + journal tables ready)");
}
