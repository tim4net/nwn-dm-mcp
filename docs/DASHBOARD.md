# Player dashboard — spec (deferred build)

Requested by Tim, 2026-12-02 (voice call): "at some point, not now" — a
dashboard we can look at to see who is logged in, what their basic stats
are, where they are, who they are partied with, and how long they have
been logged in. Parked here so the wish and the data mapping are not lost.
Do not build until Tim says go.

## Fields Tim named, mapped to data sources that exist today

- **Who is logged in** — `dm_roster` (built 2026-12-02): name, first
  class, portrait resref, game object id, per-entry freshness age.
  Cross-check with the `dm_who` connection count. Caveat: departed
  characters linger as ghosts through the ~75–95 s server reap window;
  the roster prints ages precisely so a dashboard can show staleness
  instead of hiding it.
- **Basic stats** — roster carries class today. Deeper stats (level,
  HP, XP) are available from the character .bic in the server vault
  (the campaign harness already reads Juno's .bic server-side) and,
  when the module with Glimmer's DM-action consumer is loaded, from
  bridge `inspect` rows.
- **Where they are** — THE GAP. The (31, 03) roster wire carries no
  area or position (proven 2026-12-02; see SHARED-SESSION.md addendum).
  Area/position today only comes from module-side sources: bridge
  inspect (consumer module) or .bic position reads (position at last
  save, and a spike restart resets spawn to the module entry). A live
  "where" column waits on a wire or module source for current area.
- **Who they are partied with** — rides on the party-grouping test
  (ordered 2026-12-02, Eltharion + Tharivol). Party state evidence so
  far lives in engine-log party lines; a readable party source is an
  open question for that test to answer.
- **How long they have been logged in** — engine log join lines give
  join timestamps per account/public id; roster freshness ages bound
  the current session. Feasible today from log + roster combined.

## Shape (when Tim says go)

Read-only page fed by the MCP server on the XPS (dm_roster + log tail
+ vault .bic reads), refreshed on a short poll. No new wire work needed
for v1 except whatever "where" and "party" sources the open tests
prove out. Spike first, like everything else in this project.
