# #6 Examine breakpoint session — gdb command file.
#
# Purpose: decide, from runtime state, why Examine (6, 5) draws zero
# (0x1B) replies across ~470 sends against proven-valid targets.
# The dispatcher gate is shared with working verbs, the target was
# valid, every static link re-verified — the remaining explanations
# are runtime states only a breakpoint can see.
#
# Symbols nm-confirmed 2026-12-06 20:05 CT on the running spike binary
# (md5 0fa8c362e21f38321ec8fb9f6d885949). Breakpoints are set by MANGLED
# SYMBOL NAME ONLY — never by raw address. The examine case sits at
# +0x1588 inside the dispatcher; do NOT break on that offset.
#
# Preconditions (Glimmer's plan, #dev msg 1579318014195793953):
#   window open, spike restarting, tap-lane clear, taptest3 seat.
#   ONLY the taptest3 probe seat in-world while the tap is attached.
#
# Attach rule — FIRST ATTACH ONLY, at a fresh spike boot, inside the
# run #94 window. Never attach mid-window while players are in-world:
# a second attach on the spike has frozen it before, and attaching
# pauses the process. The gdb packet tap is a separate concern; this
# file is the breakpoint session, not the tap.
#
# Attach shape (from the xps-1 host, nwserver pid from the container):
#   gdb -p <nwserver host pid> -x rig/examine_breakpoints.gdb
# The operator then sends examines ONLY from the taptest3 seat and
# reads the log against the known send times.
#
# Decision logic (the per-breakpoint decision tree itself is Glimmer's
# session plan — this file implements the trace that feeds it):
#   - Dispatcher hits in the examine-send window, ReadOBJECTIDServer
#     never fires  -> the examine case never runs (message not reaching
#     the case / dropped before dispatch).
#   - ReadOBJECTIDServer fires, GetGameObject never fires -> the oid
#     read path fails.
#   - GetGameObject fires, no sender breakpoint fires -> the case runs
#     but never reaches a sender (the drop is inside the case).
#   - A sender breakpoint fires -> examine reached the sender; the
#     reply should follow on the wire. The sender breakpoints STOP the
#     process so the operator can inspect before continuing.
#
# The dispatcher breakpoint prints the second argument (the unsigned
# char type byte) on every input message; its exact meaning is read off
# the log against the known examine-send times, not assumed here.

set pagination off

# 1. Dispatcher — trace every input message, do not stop.
break _ZN11CNWSMessage32HandlePlayerToServerInputMessageEP10CNWSPlayerh
commands
silent
printf "DISPATCHER player=%p typebyte=%u\n", $rdi, (unsigned char)$rsi
bt 3
continue
end

# 2. The examine case's only read — trace, do not stop.
break _ZN11CNWSMessage18ReadOBJECTIDServerEv
commands
silent
printf "READOBJECTID\n"
bt 3
continue
end

# 3. Target resolution — trace, do not stop.
break _ZN10CNWSPlayer13GetGameObjectEv
commands
silent
printf "GETGAMEOBJECT player=%p\n", $rdi
bt 3
continue
end

# 4. ExamineGui senders — STOP on first hit so the operator can
# inspect the reply construction before continuing.
break _ZN11CNWSMessage41SendServerToPlayerExamineGui_CreatureDataEP10CNWSPlayerj
commands
silent
printf "SENDER CreatureData player=%p oid=%u\n", $rdi, $esi
bt 8
end

break _ZN11CNWSMessage37SendServerToPlayerExamineGui_ItemDataEP10CNWSPlayerj
commands
silent
printf "SENDER ItemData player=%p oid=%u\n", $rdi, $esi
bt 8
end

break _ZN11CNWSMessage42SendServerToPlayerExamineGui_PlaceableDataEP10CNWSPlayerj
commands
silent
printf "SENDER PlaceableData player=%p oid=%u\n", $rdi, $esi
bt 8
end

break _ZN11CNWSMessage37SendServerToPlayerExamineGui_TrapDataEP10CNWSPlayerjP12CNWSCreaturei
commands
silent
printf "SENDER TrapData player=%p oid=%u creature=%p\n", $rdi, $esi, $rdx
bt 8
end

break _ZN11CNWSMessage38SendServerToPlayerExamineGui_DoorDataEP10CNWSPlayerj
commands
silent
printf "SENDER DoorData player=%p oid=%u\n", $rdi, $esi
bt 8
end

info breakpoints
