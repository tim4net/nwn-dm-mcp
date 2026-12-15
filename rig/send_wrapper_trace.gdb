# #6 Examine — send-wrapper trace session — gdb command file.
#
# Purpose: name the exact point where the 342-byte (0x1B) examine reply
# dies downstream of the CreatureData sender. The sender is exonerated
# 3/3 (tap follow-up 2026-12-07 14:13 CT: ENTER, GGO_OK, 68_OK, FLAG
# r15=0, SEND type=0x1b len=342); the desk read (INTERACT.md eighth
# pass, 2026-12-07 16:10 CT) shows the chain forwards unconditionally
# until PacketizeSmallMessageToPlayer's connection-table scan — which
# returns 1 even when no entry matches. So the trace discriminates on
# which functions are ENTERED, not on return values: a return of 1
# proves nothing anywhere in this chain.
#
# All breakpoints are TRACE-ONLY (printf + continue, never stopping).
# Lesson from pass 4, run 1: a stopping sender breakpoint loses the
# reply window (the seat disconnects before the continue).
#
# Symbols nm-confirmed on the spike binary copy (md5
# 0fa8c362e21f38321ec8fb9f6d885949). Offset breakpoints use the
# symbol+offset form; the comment gives the resolved address — verify
# with `info break` after sourcing that each lands where claimed.
#
# Preconditions (same as the examine session): window open, spike
# fresh-booted, tap-lane clear, taptest3 seat only. FIRST ATTACH ONLY,
# at a fresh spike boot, inside the run #94 window — never mid-window
# while players are in-world (Tharivol is in-world on 8798; an attach
# now would pause the process under him). The operator then sends ONE
# non-self examine from the taptest3 seat at a known time (same shape
# as the Dec 7 tap follow-up: 3 runs if the first is clean).
#
# Attach shape (from the xps-1 host, nwserver pid from the container):
#   gdb -p <nwserver host pid> -x rig/send_wrapper_trace.gdb
#
# Decision tree (INTERACT.md eighth pass; plan doc Step 2):
#   - WRAPPER never entered -> drop is in the sender's call path.
#   - WRAPPER entered, NETCALL reached, INTERNAL entered,
#     PACKETIZE entered, QUEUE fires -> frame is in the outgoing
#     queue; death is at/below the flush or in the client receive
#     path -> the raw-frame dump decides.
#   - PACKETIZE entered, QUEUE never fires -> no connection-table
#     entry matches CNWSPlayer+0x48 with state==1 -> dump the
#     table's +0x14 playerIds and +0x10 states at examine time.
#   - COMPRESS-FALLBACK fires instead of COMPRESS-FOUND -> same
#     no-match reading, corroborated from the compression side.
#   - A compress/deflate failure logs to the server log; check it
#     without the tap if the trace shows the compression branch
#     entered but PACKETIZE never entered.

set pagination off

# 1. WRAPPER entry — SendServerToPlayerMessage @0x5ad5d0.
#    Args: (this, playerId=esi, major=edx, minor=ecx, pData=r8, len=r9d).
break _ZN11CNWSMessage25SendServerToPlayerMessageEjhhPhj
commands
silent
printf "WRAPPER playerId=%u major=0x%x minor=0x%x pData=%p len=%u\n", $esi, (unsigned char)$edx, (unsigned char)$ecx, $r8, $r9d
continue
end

# 2. NETCALL — wrapper+0x26d = 0x5ad83d, the call to
#    CNetLayer::SendMessageToPlayer inside the wrapper. Args at the
#    call: (netlayer=rdi, playerId=esi, pData=rdx, len=ecx, flags=r8d=0).
break *(_ZN11CNWSMessage25SendServerToPlayerMessageEjhhPhj+0x26d)
commands
silent
printf "NETCALL playerId=%u pData=%p len=%u flags=%u\n", $esi, $rdx, $ecx, $r8d
continue
end

# 3. INTERNAL entry — CNetLayerInternal::SendMessageToPlayer @0x2ace00.
#    Args: (this=rdi, playerId=esi, pData=rdx, len=ecx, flags=r8d).
break _ZN17CNetLayerInternal19SendMessageToPlayerEjPhjj
commands
silent
printf "INTERNAL playerId=%u len=%u flags=%u\n", $esi, $ecx, $r8d
continue
end

# 4. COMPRESS-FOUND — Internal+0x101 = 0x2acf01: the connection-table
#    scan found an entry (state==1, playerId match, stream non-NULL);
#    the per-connection z_deflate path runs.
break *(_ZN17CNetLayerInternal19SendMessageToPlayerEjPhjj+0x101)
commands
silent
printf "COMPRESS-FOUND playerId=%u\n", $r14d
continue
end

# 5. COMPRESS-FALLBACK — Internal+0xa00 = 0x2ad800: scan missed (or
#    playerId == PLAYERID_INVALID); shared z_compress2 path. The
#    message still packetizes from here — this point alone is not a
#    drop, it is the no-match corroboration. (len is read from the
#    stack slot, since ecx is stale at this jump target.)
break *(_ZN17CNetLayerInternal19SendMessageToPlayerEjPhjj+0xa00)
commands
silent
printf "COMPRESS-FALLBACK playerId=%u len=%u\n", $r14d, *(unsigned int*)($rbp-0xe8)
continue
end

# 6. PACKETIZE entry — PacketizeSmallMessageToPlayer @0x2aa7e0 (the
#    342-byte message is a single frame: 342 <= 948 cap).
#    Args: (this=rdi, playerId=esi, pData=rdx, len=ecx, flags=r8d).
break _ZN17CNetLayerInternal29PacketizeSmallMessageToPlayerEjPhjj
commands
silent
printf "PACKETIZE playerId=%u len=%u flags=%u\n", $esi, $ecx, $r8d
continue
end

# 7. QUEUE — PlacePacketInSendQueues @0x2a5a70. Firing here means the
#    frame entered the connection's outgoing queue: the server-side
#    chain is exonerated. Args: (this=rdi, entryIndex=esi,
#    flags=edx, pFrame=rcx, len=r8d, prio=r9d).
break _ZN17CNetLayerInternal23PlacePacketInSendQueuesEjiPhji
commands
silent
printf "QUEUE entryIndex=%d pFrame=%p len=%u prio=%d\n", $esi, $rcx, $r8d, $r9d
continue
end
