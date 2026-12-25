"""Session core: raw transport (NWNSession) plus a managed,
thread-held DM session (DMSession) for the MCP server.

The login + hold behaviour mirrors the gate-verified prototype
flow (prototype/dm_client.py run_gate):

  handshake (BNK1..BNK4, NULL PSK) -> fresh BNCS -> BNCR -> BNVS
  -> BNVR -> settings-flood replay -> vault character list
  (P 11 02) -> character select (p 11 03) + entry request
  (p 02 0f) -> in-world on P 31 03, held by control-frame
  ping-pong (~1.5 s) plus DATA acks. See INWORLD.md for what
  is proven about the entry leg and what still blocks it
  server-side.

The client connects to whatever host and port the operator
configures; there is no port-based refusal.
"""
import copy
import ipaddress
import math
import os
import queue
import socket
import struct
import threading
import traceback
import uuid
import time
import zlib
from collections import Counter, deque

from . import hydrogen
from .events import join_event, party_event, qualify_chat
from .hydrogen import XXClient, secretbox_decrypt, secretbox_encrypt
from .poll import poll_server
from .protocol import (BNCS_CONN_BYTE_PLAYER, BNVR_CODES,
                       CHAT_CHANNELS, OBJECT_INVALID,
                       PICKPOCKET_PREDICTED_FEEDBACK,
                       SKILL_PICKPOCKET,
                       PLAYER_CTX, PLAY_MODULE_LIST_REQUEST,
                       BARTER_MAJOR,
                       build_barter_accept,
                       build_barter_add_item,
                       build_barter_close,
                       build_barter_lock_list,
                       build_barter_move_item,
                       build_barter_remove_item,
                       build_barter_start,
                       build_barter_window,
                       build_bncs, build_bnvs,
                       build_character_select, build_chat_shout,
                       build_chat_tell, build_cheat_runscript,
                       build_dm_chat, build_dm_goto,
                       build_dm_heal, build_dm_kill,
                       build_dm_select, build_dm_setvar_int,
                       build_frame,
                       build_frame_multi,
                       build_input_attack,
                       build_input_cast_spell,
                       build_input_cast_spell_like_ability,
                       build_input_change_door_state,
                       build_dialog_reply,
                       build_input_dialog,
                       build_input_examine,
                       build_gui_container_open,
                       build_gui_container_page,
                       build_gui_inventory_open,
                       build_gui_inventory_panel,
                       build_input_use_item,
                       build_inventory_drop,
                       build_inventory_equip,
                       build_inventory_itemuse,
                       build_inventory_learn_scroll,
                       build_inventory_pickup,
                       build_inventory_repository_move,
                       build_inventory_toggle,
                       build_inventory_unequip,
                       build_store_buy, build_store_close,
                       build_store_identify,
                       build_store_panel, build_store_sell,
                       build_input_memorize_spell,
                       build_input_abort_drive_control,
                       build_input_drive_control,
                       build_input_follow,
                       build_input_unmemorize_spell,
                       build_death_respawn,
                       build_input_rest,
                       build_input_lock_object,
                       build_input_toggle_mode,
                       build_input_unlock_object,
                       USE_FORM_CLOSE_INVENTORY,
                       USE_FORM_LEFT_CLICK, USE_FORM_RADIAL,
                       build_input_use_feat,
                       build_input_use_object,
                       build_input_use_skill,
                       build_input_walk_to, build_levelup_begin,
                       build_levelup_submission, build_login_ifo,
                       build_login_load_character,
                       build_login_new_character,
                       build_party_accept, build_party_chat,
                       build_party_invite, build_party_list,
                       build_party_remove, build_party_transfer,
                       build_player_bnvs, build_player_chat,
                       build_player_quickchat,
                       bnvs_strings, bnvs_strings_player,
                       frame_checksum,
                       parse_bncr, parse_bnvr,
                       parse_character_list, parse_chat_message,
                       parse_client_area,
                       parse_dialog_entry_frame,
                       parse_dialog_replies_frame,
                       parse_dialog_reply_echo_frame,
                       parse_examine_reply,
                       parse_feedback_message, parse_frame,
                       parse_quickchat_bark,
                       parse_inventory_equip_reply,
                       parse_barter_reply,
                       parse_oid_flag_reply,
                       parse_store_confirm, parse_store_open,
                       parse_object_update,
                       parse_play_module_character)

# Post-login settle before casting (CAST_REST_RESEARCH.md):
# the 2026-12-07 bisect pinned the threshold at (12, 15] s
# after in-world entry - a cast sent earlier dies inside
# AddCastSpellActions at TGTNULL (GetGameObject returns NULL
# for the seat's own oid); casts at 15 s and 20 s queue and
# execute, spending the slot. 20 s carries margin over the
# 15 s minimum. Cast-only: the settled Use probes (Dec 7)
# showed Use queues but never executes, so there is no
# general post-login settle - use / rest / memorize send
# immediately.
CAST_SETTLE_SECONDS = 20.0

# Full EchoRequest (54, 2) signature: dir 'P', major 0x36,
# minor 0x02, u32 length 11, zeroed body word. Counted raw
# in dispatched buffers (DMSession) and inside inflated
# bundles (NWNSession) for the entry-limbo census.
ECHO_SIGNATURE = b"P\x36\x02\x0b\x00\x00\x00"

# Ceiling on one inflated compressed bundle (0x0F segment or
# 0x0E standalone). The announced u32 size is peer-controlled;
# the real client inflates with avail_out = announced size
# (INTERACT.md), so output past the announcement is already
# corruption, and an announcement past this cap is refused
# pre-inflate instead of letting a small deflate segment
# expand unbounded in memory. Observed live bundles are
# single-digit KiB. The cap is the u16 reframed-length field
# itself, not the 1 MiB transport cap it started as: a bundle
# between 64 KiB and 1 MiB inflated cleanly, then _emit_bundle
# masked its length into hdr[10:12] and the dispatch walk
# truncated it at the wrapped length (#107).
MAX_Z_BUNDLE_BYTES = 0xFFFF

# Transport bounds (#346). A compressed segment rides in
# 948-byte fragment frames; even a maximal 64 KiB bundle
# needs far fewer than 80 of them, so a peer-announced
# frame count past that - or buffered deflate bytes past
# the matching byte cap - is corruption, refused and
# counted instead of opening a segment that expects tens
# of thousands of continuations. The ack-pending queue
# is drained per dispatched buffer; its bound only bites
# when dispatch stops draining, and dropping the oldest
# fids keeps the cumulative ack advancing on the newest.
MAX_Z_SEGMENT_FRAMES = 80
MAX_Z_SEGMENT_BYTES = MAX_Z_SEGMENT_FRAMES * 948
MAX_Z_ACK_PENDING = 4096
# Largest plaintext whose secretbox form still fits one
# UDP datagram (65507 payload - 1 type - 4 session id -
# 36 secretbox header).
MAX_PLAINTEXT_BYTES = 65507 - 1 - 4 - 36


def _event_names_target(event, target):
    """Does a mask-0x40 witness event name `target`
    (roster form)? When the parser decoded the
    action-state group (#21), its embedded target oid
    is exact and decides alone - the raw DWORD census
    of the whole message can false-positive on any
    aligned-or-not dword that happens to mask to the
    target. The census stays as the fallback only for
    action shapes the parser does not decode yet
    (the attack witness form is still unproven)."""
    decoded = event.get("action_target_id")
    if decoded is not None:
        return decoded == target
    return target in event.get("oids", ())


class SessionError(Exception):
    """A session operation failed; message is safe to show."""


def _check_encodable_text(text, what):
    """Refuse text no UTF-8 encoder accepts (lone
    surrogates from an unpaired JSON escape) as a
    SessionError at the call site, instead of a bare
    UnicodeEncodeError in a builder - or worse, in
    the hold loop, where it disconnected the seat."""
    try:
        text.encode("utf-8")
    except (UnicodeEncodeError, AttributeError) as e:
        raise SessionError(
            f"{what} must be valid Unicode text "
            f"(no lone surrogates), got {text!r}") from e


def _message_walk(payload: bytes):
    """Walk a frame payload's messages; return (entries,
    end_pos). Entries are (offset, dir, major, minor,
    total_len) in wire order. end_pos is where the walk
    stopped: len(payload) on a clean end, otherwise the
    offset of the first message that would not frame
    (schema-less, truncated, or trailing bytes too short
    to hold a header). Callers that act on evidence must
    look at the remainder payload[end_pos:] explicitly -
    a silent break made clean-end and desync
    indistinguishable (#343)."""
    entries = []
    pos, n = 0, len(payload)
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            break
        entries.append((pos, payload[pos], payload[pos + 1],
                        payload[pos + 2], 1 + mlen))
        pos += 1 + mlen
    return entries, pos


def iter_message_kinds(payload: bytes):
    """Yield (dir, major, minor) for each message in a frame
    payload. Messages are [dir][major][minor][u32 LE length] +
    body, the length counting everything after the dir byte, so
    a message spans 1 + length bytes. Walking matters: a server
    frame can bundle several messages, and the character message
    is not always the first one - checking only the first message
    misses in-world transitions."""
    entries, _end = _message_walk(payload)
    for _off, d, maj, mino, _total in entries:
        yield d, maj, mino


# Signatures the dispatch fallback may recover from an
# unwalked remainder, mapped to their kinds. A hit counts
# only when the bytes after it frame as a plausible
# message (length field sane and inside the payload), so
# signature bytes inside chat text or a name cannot mint
# evidence (#343).
_FALLBACK_SIGNATURES = ((b"P\x31\x03", (0x31, 0x03)),
                        (b"P\x01\x03", (0x01, 0x03)),
                        (b"P\x36\x02", (0x36, 0x02)))


def _fallback_kinds(payload: bytes, start: int):
    """Kinds recovered from the unwalked remainder
    payload[start:]: signature hits whose following
    length field frames a message inside the payload.
    Walked bytes are never scanned - a parsed message
    body is payload content, not a header."""
    found = []
    n = len(payload)
    for sig, kind in _FALLBACK_SIGNATURES:
        pos = payload.find(sig, start)
        while pos != -1:
            if pos + 7 <= n:
                mlen = int.from_bytes(
                    payload[pos + 3:pos + 7], "little")
                if 6 <= mlen and pos + 1 + mlen <= n:
                    found.append(kind)
                    break
            pos = payload.find(sig, pos + 1)
    return found


def _validate_snapshot_args(limit, since_seq,
                            allow_none_limit=False):
    """Named refusal for snapshot limit/since_seq (#347):
    bool/float/str/zero/negative values used to alias or
    fail unnamed at the session boundary."""
    if limit is None:
        if not allow_none_limit:
            raise ValueError("limit must be a positive int, "
                             "got None")
    elif isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 1:
        raise ValueError(
            f"limit must be a positive int, got {limit!r}")
    if since_seq is not None and (
            isinstance(since_seq, bool)
            or not isinstance(since_seq, int) or since_seq < 0):
        raise ValueError(
            f"since_seq must be a non-negative int or None, "
            f"got {since_seq!r}")


def _iter_buffer_frames(buf: bytes):
    """Yield (frame_id, type, payload) for every frame in
    a received buffer. A datagram can batch several frames:
    only the first carries the 0x4D magic + id/ack fields,
    later headers are seven zero bytes followed by type /
    total / length (pinned from the lane2d capture,
    INTERACT.md pass 26) - so the walk must accept a
    zeroed header at any later offset, or it stops at
    frame 1 exactly like the single-frame parse this
    replaces (entry limbo, 2026-12-12: EchoRequest sent
    every ~6 s, seat ticks=0; the golden capture walks
    120 of 148 frames without this). The walk steps by
    the [10:12] length; fragment frames (the compressed
    forms) carry length 0 and run to the end of the
    buffer, capped at the 948-byte fragment payload so a
    full fragment batched ahead of another frame does
    not swallow it. On a framing surprise the un-walked
    remainder is yielded as one last frame with payload
    to the end of the buffer."""
    for fid, ftype, payload, note in \
            _iter_buffer_frames_marked(buf):
        if note != "dropped_tail":
            yield fid, ftype, payload


# Masked frame types this transport knows: data, the
# compressed-segment family, and control. Anything else
# at a walk boundary is payload zeros or corruption
# wearing a header (#343).
_KNOWN_FRAME_BASES = frozenset((0x08, 0x0A, 0x0E, 0x0F, 0x10))


def _iter_buffer_frames_marked(buf: bytes):
    """_iter_buffer_frames with a per-frame note: None for
    a clean frame, else one of "truncated" (length field
    overruns the buffer; payload is the remainder),
    "zero_length" (a zero-length non-control frame; the
    walk continues at the next header instead of
    discarding the rest of the datagram), "unknown_type"
    (masked type outside the known set), or
    "dropped_tail" (fid/ftype None, payload is the
    un-walked remainder the old walk dropped silently).
    The dispatcher censuses every note (#343)."""
    pos, n = 0, len(buf)
    while pos + 12 <= n and (buf[pos] == 0x4D
                             or buf[pos:pos + 7] == b"\x00" * 7):
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0:
            plen = min(948, n - (pos + 12))
        else:
            plen = lenf
        fid = int.from_bytes(buf[pos + 3:pos + 5], "big")
        if plen < 0 or pos + 12 + plen > n:
            yield fid, ftype, buf[pos + 12:], "truncated"
            return
        note = None
        if (ftype & 0x3F) not in _KNOWN_FRAME_BASES:
            note = "unknown_type"
        elif plen == 0 and (ftype & 0x3F) != 0x10:
            note = "zero_length"
        yield fid, ftype, buf[pos + 12:pos + 12 + plen], note
        pos += 12 + plen
    if pos < n:
        yield None, None, buf[pos:], "dropped_tail"


def _buffer_frame_ids(buf: bytes):
    """Yield the frame id of every frame in a received
    buffer (see _iter_buffer_frames for the walk)."""
    for fid, _ftype, _payload in _iter_buffer_frames(buf):
        yield fid


def _validate_transport_timeout(timeout, allow_zero):
    """Named refusal for transport timeouts (#346):
    bool/str/NaN/inf/negative values used to reach
    settimeout unchecked (None blocked forever)."""
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) \
            or timeout < 0 or (timeout == 0 and not allow_zero):
        raise ValueError(
            f"timeout must be a finite "
            f"{'non-negative' if allow_zero else 'positive'} "
            f"number of seconds, got {timeout!r}")


class NWNSession:
    """Raw encrypted transport to one server (one kx session)."""

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        # Named validation (#346): host/port/timeout used
        # to go straight into the socket calls, so a bool
        # port, a float port, timeout=None (blocking
        # forever), NaN or a negative each failed
        # differently or not at all, and a settimeout
        # failure leaked the bound socket.
        if not isinstance(host, str) or not host.strip() \
                or host != host.strip() \
                or any(c.isspace() for c in host):
            raise ValueError(
                f"host must be a non-empty hostname or IP, "
                f"got {host!r}")
        if isinstance(port, bool) or not isinstance(port, int) \
                or not 1 <= port <= 65535:
            raise ValueError(
                f"port must be an int in 1..65535, "
                f"got {port!r}")
        _validate_transport_timeout(timeout, allow_zero=False)
        self.addr = (host, port)
        # Source binding (#346): replies are accepted only
        # from the configured server address. Resolve a
        # hostname once here - sendto would resolve it on
        # every send anyway - so the recv path compares
        # plain IPs.
        try:
            self._server_ip = str(ipaddress.ip_address(host))
        except ValueError:
            try:
                self._server_ip = socket.gethostbyname(host)
            except OSError as e:
                raise ValueError(
                    f"host does not resolve: {host!r}") from e
        self._timeout = float(timeout)
        self._closed = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(("0.0.0.0", 0))
            self.sock.settimeout(self._timeout)
        except BaseException:
            self.sock.close()
            raise
        self.kx = None
        self.session_id = None
        self._reset_transport_state()

    def _reset_transport_state(self):
        """Fresh per-connection transport state: inflater,
        open/deduped segments, dedup identity, ack queue
        and every z census counter. __init__ and
        handshake() both start here, so a re-handshake can
        never inherit the prior connection's persistent
        zlib stream or dedup set (#346)."""
        # Net-layer compression (INTERACT.md pass 9): the
        # server compresses large server->client messages
        # with one zlib stream per connection (the
        # CNetLayerWindow deflate/inflate pair, reset only
        # when the window is initialized). A compressed
        # message arrives as a frame of type 0x0F - payload
        # [u32 LE uncompressed size] + deflate bytes - plus
        # type 0x08 continuation fragments when the
        # compressed form spans several frames ([8:10]
        # counts the message's frames). The stream is
        # persistent: later messages back-reference earlier
        # plaintext, so a repeated 342-byte ExamineGui panel
        # arrives as an 11-byte fragment. Type 0x0E is the
        # standalone form: a complete fresh zlib stream in
        # one frame. The 0x40 bit on any of these (0x4F /
        # 0x48 / 0x4E) marks the reliable-window copy: the
        # server retransmits unacknowledged frames with it
        # set, so expansions are deduplicated by frame id -
        # a retransmitted persistent segment fed twice
        # would desync the stream. recv_plaintext expands
        # compressed messages back into plain data frames
        # carrying the inflated bundle, in receive order,
        # so every consumer sees the traffic the GUI
        # client sees.
        self._zobj = zlib.decompressobj()
        self._zseg = None    # open segment's deflate bytes
        self._zsize = 0      # announced uncompressed size
        self._zfrags = 0     # continuation fragments owed
        self._zhdr = None    # the start frame's header
        self._zfid = 0       # the start frame's id
        self._znext = 0      # next continuation id expected
        self._zcont_fids = set()  # continuation ids consumed
        self._ztotal = 0     # open segment's frame count
        # Continuation payloads by slot offset (1..total-1)
        # so a reordered known-fid pair assembles in fid
        # order, not arrival order (#346); a batched
        # (fid=0) continuation fills the lowest empty slot.
        # _zbuffered tracks start+continuation bytes
        # against MAX_Z_SEGMENT_BYTES, and the batched
        # hash set refuses a retransmitted fid=0 fragment
        # appending twice.
        self._zparts = {}
        self._zbuffered = 0
        self._zbatch_hashes = set()
        self._zstart_sig = None
        # Deduped (already expanded) segments whose
        # retransmitted continuations are still owed:
        # swallowed by fid range without counting as
        # orphans, and WITHOUT touching the open segment
        # (PR #65 witness: the old single _zskip count
        # plus _zseg=None clobbered a new open segment
        # whenever a retransmitted start interleaved,
        # and the destroyed bundle's continuations fed
        # the swallow - dedup_hits=129 swallowed=67 on
        # the limbo entry vs 0/0 placed). Each entry:
        # {fid, total, remaining, seen, seq}. seq orders
        # starts so a fid=0 batched continuation falls
        # back by count to the most recently started
        # incomplete segment, open or deduped.
        self._zskips = []
        self._zseq = 0       # start-order counter
        self._zopen_seq = 0  # open segment's seq
        # Expanded frame ids (dedup), payload-bound
        # (#346): fid -> (crc32, len) of the start payload
        # that expanded, so a fid reused for different
        # content is not swallowed as a retransmission.
        self._zseen = {}
        self._zseen_order = deque()
        # Segments that failed to inflate: their fids are
        # recorded so a retransmission is swallowed, not
        # re-fed into the stream (#346).
        self._zfailed = {}
        self._zfailed_order = deque()
        self.z_messages = 0  # compressed messages expanded
        self.z_errors = 0    # segments that failed to inflate
        # Continuation (0x08/0x48) frames the expander could
        # not accept: no open segment, or a frame id other
        # than the next expected. Each one is a compressed
        # bundle that never surfaces - entry limbo census
        # 2026-12-12 showed 0x08/0x48 surviving expansion on
        # limbo entries while placed entries showed none,
        # so an echo riding such a bundle is invisible to
        # every plaintext counter. Counted, never dropped
        # silently again.
        self.z_orphans = 0
        # Dedup-swallow census (2026-12-12, PR #64 residual:
        # orphans eliminated, limbo entry still ticks=0
        # raw=0 with no 0x08/0x48 at all). Prime suspect:
        # a deduped start sets _zskip=total-1 and an
        # over-read total (batched/zeroed header) or a
        # retransmission carrying fewer continuations
        # leaves leftover _zskip eating the NEXT segment's
        # continuations silently - no orphan count, no
        # inflation, echo invisible. dedup_hits counts
        # 0x0F starts dropped via _zseen; swallowed counts
        # continuations consumed by _zskip; skip_leftover
        # counts pending dedup remainders evicted past
        # the _zskips bound (the over-count evidence).
        # Swallowed>0 on a limbo entry with raw=0 pins the
        # swallow; swallowed=0 kills it.
        self.z_dedup_hits = 0
        self.z_swallowed = 0
        self.z_skip_leftover = 0
        # Expanded-buffer census: echo signatures counted
        # inside each inflated bundle at emit time, beside
        # the per-recv-buffer raw count in _dispatch_buffer.
        # expanded_raw>0 with dispatch raw=0 / ticks=0 =
        # inflated but lost/unwalked downstream of emit;
        # expanded_raw=0 with swallowed=0 and orphans=0 =
        # never inflated, segment-start handling itself.
        self.z_expanded_buffers = 0
        self.z_expanded_raw_signatures = 0
        self.z_expanded_with_signature = 0
        # Ack coverage (PR #66 witness 2026-12-12: limbo
        # dedup_hits=163 swallowed=84, placed 0/0).
        # _zseen is only marked at emit, so a dedup hit is
        # a segment already expanded once and then
        # retransmitted - the server still counts it
        # unacked. The cumulative ack was noted only from
        # the POST-expansion buffer, whose bundle frame
        # carries the segment START fid: continuation fids
        # and every deduped/swallowed fid never advanced
        # the ack, so when compressed traffic was the
        # highest traffic the ack lagged the last fragment
        # and the reliable window retransmitted in a
        # storm. Every fid the expander walks is queued
        # here in receive order; _dispatch_buffer drains
        # it into _note_server_frame (duplicates of frames
        # that also survive expansion are no-ops there).
        # ack_fids_noted is the census count.
        self._z_ack_pending = []
        self._z_ack_pending_set = set()
        self.z_ack_fids_noted = 0
        # Ack-vs-retransmit census (PR #67 witness
        # 2026-12-12: ack fix live, limbo storm identical
        # dedup_hits=163 swallowed=84). One limbo witness
        # must show whether the cumulative ack covers the
        # deduped fid range and whether the deduped
        # bundles carried the echo. Re-inflating a deduped
        # segment is unreliable on the persistent stream
        # (fresh decompressobj: incorrect header check;
        # advanced-state copy errors on the first segment),
        # so the echo-signature count is recorded at emit
        # time keyed by start fid, evicted with _zseen,
        # and a dedup hit adds the recorded count.
        # dedup_fid_min/max are 0 when no dedup hit yet
        # (fid 0 is never a dedup hit).
        self._z_sig_by_fid = {}
        self.z_deduped_echo_signatures = 0
        self.z_dedup_fid_min = 0
        self.z_dedup_fid_max = 0
        # Inbound fid-to-payload-hash census (state-tap
        # witness 2026-12-12: three limbo entries all
        # promoted 1->2 server-side, EchoRequest sending
        # every ~6 s, ticks=0 -- promotion refuted, echo
        # lost in our receive path amid the dedup storm,
        # fids 3-16 repeating, last_ack frozen). Is a
        # repeated fid a true retransmit (identical
        # payload) or the server reusing the fid for new
        # content that dedup then swallows as seen?
        # Every fid-bearing frame the expander walk
        # touches is hashed (crc32 + length, payload
        # only -- the 0x40 retransmit bit is header);
        # repeats split same vs diff. diff>0 on limbo =
        # fid reuse eating new bundles; diff=0 = true
        # retransmits, echo never rides a deduped fid.
        # First hash per fid kept, bounded FIFO 4096;
        # diff examples capped at 16.
        self._fid_hash = {}
        self._fid_hash_order = deque()
        self.z_fid_frames = 0
        self.z_fid_repeats = 0
        self.z_fid_repeats_same = 0
        self.z_fid_repeats_diff = 0
        self.z_fid_diff_examples = []
        # Datagram-level census (PR #71 witness
        # 2026-12-12: fid reuse refuted -- limbo entry
        # 348 fid frames, 331 repeats all same-hash,
        # 0 diff, only 17 unique fids ever arrive,
        # while the state tap showed EchoRequest
        # sending every ~6 s). The echo either rides
        # an unreliable fid=0 frame that never
        # arrives, goes to a stale address, or sits
        # in a remainder the expander walk breaks
        # before -- all three invisible to the fid
        # census, which only counts frames the walk
        # touches. Count every buffer entering
        # _expand_compressed (recv_plaintext's only
        # path): buffers/bytes, non-0x4D buffers,
        # walk breaks + remainder bytes, fid=0
        # frames walked, and echo signatures found
        # in non-magic buffers / un-walked remainders.
        # remainder/non-magic signatures > 0 on limbo
        # = arrives-unwalked; all zero with dg_bytes
        # flat between retransmits = never arrives.
        # Break examples capped at 16.
        self.z_dg_buffers = 0
        self.z_dg_bytes = 0
        self.z_dg_frames_walked = 0
        self.z_dg_fid0_frames = 0
        self.z_dg_non_magic_buffers = 0
        self.z_dg_non_magic_bytes = 0
        self.z_dg_non_magic_echo_signatures = 0
        self.z_dg_walk_breaks = 0
        self.z_dg_remainder_bytes = 0
        self.z_dg_remainder_echo_signatures = 0
        self.z_dg_break_examples = []
        # Recv-level census (PR #72 witness 2026-12-12:
        # arrives-unwalked refuted -- limbo dg_buffers
        # 485 walked=680 breaks=0 remainder=0 non-magic
        # sig=0, fid repeats 376 all same-hash; the echo
        # never reaches the expander as new content).
        # The remaining split is above the expander:
        # dropped in _recv/recv_plaintext before
        # expansion, or the datagram never reaches the
        # socket at all. Both drop lanes were invisible:
        # _recv discarded the source address, and a
        # session-id mismatch trips the assert in
        # recv_plaintext, which the hold loop catches
        # and silently continues past. Count every
        # socket datagram with its source (capped dict),
        # bad type bytes, session mismatches, decrypt
        # failures (secretbox returns None), and echo
        # signatures in the decrypted plaintext BEFORE
        # expansion. Behavior unchanged: the assert
        # still fires, decrypt failure still propagates.
        # rx_datagrams flat between retransmits on limbo
        # with all drop counts zero = never reaches the
        # socket (server send queued behind the unacked
        # window, or sent to a stale address); any drop
        # count climbing at the ~6 s echo cadence names
        # the lane. Examples capped at 16.
        self.z_rx_datagrams = 0
        self.z_rx_bytes = 0
        self.z_rx_sources = {}
        self.z_rx_bad_type = 0
        self.z_rx_session_mismatch = 0
        self.z_rx_decrypt_failures = 0
        self.z_rx_pre_expansion_echo_signatures = 0
        self.z_rx_examples = []
        # Control-frame fid census (loopback-capture
        # witness 2026-12-12: limbo wire accounting exact,
        # 370 datagrams = rx_datagrams, post-entry wire an
        # exact 16-packet retransmit bundle every ~3.5 s
        # plus one 53-byte packet every ~5.5 s matching
        # frame_type 0x50 count 10; initial 74x 53-byte =
        # 0x10 count 74; no datagram at the ~6 s ECHO-SEND
        # cadence). 0x50 is control|0x40 -- the 0x40 bit
        # marks the reliable-window retransmit copy on
        # every frame type (0x4A/0x4F/0x48/0x4E) -- and
        # dispatch already prompt-acks it exactly like
        # 0x10 ((ftype & 0x3F) == 0x10). What is NOT known
        # is its fid/ack identity: same fid retransmitted
        # (server window still counts a control frame
        # unacked) vs fresh fid each cadence (new keepalive
        # marked reliable because the window is full), and
        # what ack value it carries -- the last client fid
        # the server net layer has consumed, which splits
        # server-not-acking-our-answers from
        # echo-held-behind-window. Count every frame the
        # expander walk touches per raw type byte: count,
        # fid min/max/unique/last, ack min/max/last; keep
        # the last 32 control-frame headers verbatim.
        # Unique-fid sets capped at 1024 per type.
        self.z_frame_type_fids = {}
        self.z_ctl_examples = []
        # Transport-hardening census (#346): every framing
        # refusal, segment loss, desync event and queue
        # bound the expander/recv path now counts instead
        # of passing silently. z_stream_desynced is the
        # refuse posture flag: once the persistent stream
        # errors, later persistent segments are refused by
        # count (standalone 0x0E still expands) until a
        # fresh handshake resets the stream.
        self.z_bad_checksum_frames = 0
        self.z_unknown_base_frames = 0
        self.z_oversize_fragments = 0
        self.z_bad_total_frames = 0
        self.z_short_compressed_frames = 0
        self.z_segment_overwrites = 0
        self.z_segment_oversize_drops = 0
        self.z_batched_continuation_duplicates = 0
        self.z_unbound_continuations = 0
        self.z_continuation_owner_conflicts = 0
        self.z_stream_desynced = False
        self.z_desync_events = 0
        self.z_desynced_segments_refused = 0
        self.z_failed_segments = 0
        self.z_failed_retransmits = 0
        self.z_dedup_evictions = 0
        self.z_dedup_fid_reuse = 0
        self.z_dedup_evicted_retransmits = 0
        self.z_ack_pending_dropped = 0
        self.z_rx_source_overflow = 0
        self.z_rx_foreign_source = 0
        self.z_fid_hash_evictions = 0
        self.z_empty_bundles_refused = 0

    def _ensure_transport_fields(self):
        """Defaults for the #346 fields on sessions built
        via __new__ in tests (the census helpers already
        lazily create their own fields the same way)."""
        defaults = {
            "_zparts": {}, "_zbuffered": 0,
            "_zbatch_hashes": set(), "_zstart_sig": None,
            "_zfailed": {},
            "_zfailed_order": deque(),
            "_z_ack_pending_set": set(),
            "z_bad_checksum_frames": 0,
            "z_unknown_base_frames": 0,
            "z_oversize_fragments": 0,
            "z_bad_total_frames": 0,
            "z_short_compressed_frames": 0,
            "z_segment_overwrites": 0,
            "z_segment_oversize_drops": 0,
            "z_batched_continuation_duplicates": 0,
            "z_unbound_continuations": 0,
            "z_continuation_owner_conflicts": 0,
            "z_stream_desynced": False,
            "z_desync_events": 0,
            "z_desynced_segments_refused": 0,
            "z_failed_segments": 0,
            "z_failed_retransmits": 0,
            "z_dedup_evictions": 0,
            "z_dedup_fid_reuse": 0,
            "z_dedup_evicted_retransmits": 0,
            "z_ack_pending_dropped": 0,
            "z_rx_source_overflow": 0,
            "z_rx_foreign_source": 0,
            "z_fid_hash_evictions": 0,
            "z_empty_bundles_refused": 0,
        }
        for name, value in defaults.items():
            if not hasattr(self, name):
                setattr(self, name, value)
        if isinstance(getattr(self, "_zseen", None), set):
            self._zseen = {fid: None for fid in self._zseen}

    def _mark_desync(self):
        self._ensure_transport_fields()
        if not self.z_stream_desynced:
            self.z_stream_desynced = True
            self.z_desync_events += 1

    def _note_failed(self, fid, sig):
        self._ensure_transport_fields()
        self.z_failed_segments += 1
        if not fid:
            return
        if fid not in self._zfailed:
            self._zfailed_order.append(fid)
        self._zfailed[fid] = sig
        while len(self._zfailed_order) > 1024:
            old = self._zfailed_order.popleft()
            self._zfailed.pop(old, None)

    @property

    def local_port(self) -> int:
        try:
            return self.sock.getsockname()[1]
        except OSError:
            return 0

    def _send(self, data: bytes):
        self.sock.sendto(data, self.addr)

    def _note_rx_drop(self, reason, data, source=None):
        if len(self.z_rx_examples) < 16:
            self.z_rx_examples.append({
                "reason": reason,
                "source": source,
                "len": len(data),
                "head": data[:12].hex()})

    def _recv(self) -> bytes:
        """Next datagram from the configured server
        address. Foreign-source datagrams are counted
        and discarded (#346: a BNK2/BNK4-shaped datagram
        from any UDP sender used to complete the
        handshake); the discard loop is bounded so a
        foreign flood cannot extend the wait forever."""
        self._ensure_transport_fields()
        if not hasattr(self, "z_rx_datagrams"):
            # __new__-constructed sessions in tests.
            self.z_rx_datagrams = 0
            self.z_rx_bytes = 0
            self.z_rx_sources = {}
            self.z_rx_bad_type = 0
            self.z_rx_session_mismatch = 0
            self.z_rx_decrypt_failures = 0
            self.z_rx_pre_expansion_echo_signatures = 0
            self.z_rx_examples = []
        foreign = 0
        while True:
            data, addr = self.sock.recvfrom(65535)
            self.z_rx_datagrams += 1
            self.z_rx_bytes += len(data)
            source = "%s:%s" % (addr[0], addr[1])
            if source in self.z_rx_sources:
                self.z_rx_sources[source] += 1
            elif len(self.z_rx_sources) < 16:
                self.z_rx_sources[source] = 1
            else:
                self.z_rx_source_overflow += 1
            self._rx_last_source = source
            expected_ip = getattr(self, "_server_ip", None)
            if expected_ip is None \
                    or (addr[0] == expected_ip
                        and addr[1] == self.addr[1]):
                return data
            self.z_rx_foreign_source += 1
            self._note_rx_drop("foreign_source", data, source)
            foreign += 1
            if foreign > 64:
                raise SessionError(
                    "more than 64 foreign-source datagrams "
                    "while waiting for the server")

    def handshake(self):
        """BNK1..BNK4 with a fresh random static keypair, NULL PSK."""
        if getattr(self, "_closed", False):
            raise SessionError("transport is closed")
        # Full reset first (#346): a re-handshake must not
        # inherit the prior persistent zlib stream, dedup
        # set, open segment or census, and a failed
        # re-handshake must not leave the old session_id
        # paired with the new kx.
        self._reset_transport_state()
        self.kx = None
        self.session_id = None
        try:
            pk, sk = hydrogen.keygen()
            kx = XXClient(pk, sk, psk=None)
            self._send(b"BNK1" + kx.packet1())
            resp = self._recv()
            if resp[:4] != b"BNK2" or len(resp) != 84:
                raise SessionError(
                    f"unexpected handshake reply "
                    f"({len(resp)} B, want BNK2/84)")
            packet3 = kx.finish(resp[4:])
            self._send(b"BNK3" + packet3)
            resp = self._recv()
            if resp[:4] != b"BNK4" or len(resp) != 8:
                raise SessionError(
                    f"unexpected handshake reply "
                    f"({len(resp)} B, want BNK4/8)")
            if resp[4:8] == b"\x00" * 4:
                raise SessionError(
                    "server minted a zero session id")
        except BaseException:
            self.kx = None
            self.session_id = None
            raise
        self.kx = kx
        self.session_id = resp[4:8]
        return self.kx.session

    def _require_handshake(self, what):
        if getattr(self, "_closed", False):
            raise SessionError("transport is closed")
        if getattr(self, "kx", None) is None \
                or getattr(self, "session_id", None) is None \
                or getattr(self.kx, "session", None) is None:
            raise SessionError(
                f"{what} before handshake completed")

    def send_plaintext(self, plain: bytes):
        self._require_handshake("send_plaintext")
        if not isinstance(plain, (bytes, bytearray,
                                  memoryview)):
            raise ValueError(
                f"plain must be bytes, got "
                f"{type(plain).__name__}")
        plain = bytes(plain)
        if len(plain) > MAX_PLAINTEXT_BYTES:
            raise ValueError(
                f"plain is {len(plain)} B, past the "
                f"{MAX_PLAINTEXT_BYTES} B single-datagram cap")
        tx = self.kx.session[1]
        cipher = secretbox_encrypt(plain, 0, PLAYER_CTX, tx)
        self._send(b"\x49" + self.session_id + cipher)

    def recv_plaintext(self, timeout: float = None) -> bytes:
        self._require_handshake("recv_plaintext")
        if timeout is not None:
            _validate_transport_timeout(timeout,
                                        allow_zero=True)
        gettimeout = getattr(self.sock, "gettimeout", None)
        prior = gettimeout() if gettimeout else self._timeout
        try:
            if timeout is not None:
                self.sock.settimeout(float(timeout))
            data = self._recv()
        finally:
            # Scoped timeout (#346): a per-call timeout
            # used to mutate the socket permanently.
            self.sock.settimeout(prior)
        # One counted refusal shape for the whole
        # malformed-datagram family (#346): empty, bad
        # type, truncated, session mismatch and decrypt
        # failure all raise SessionError after their
        # census counter - no asserts on peer bytes, no
        # IndexError/TypeError variants.
        source = getattr(self, "_rx_last_source", None)
        if len(data) < 5 or data[0] != 0x49:
            self.z_rx_bad_type += 1
            self._note_rx_drop("bad_type", data, source)
            raise SessionError(
                f"malformed datagram ({len(data)} B)")
        if data[1:5] != self.session_id:
            self.z_rx_session_mismatch += 1
            self._note_rx_drop("session_mismatch", data,
                               source)
            raise SessionError("session id mismatch")
        rx = self.kx.session[0]
        plain = secretbox_decrypt(data[5:], 0, PLAYER_CTX, rx)
        if plain is None:
            self.z_rx_decrypt_failures += 1
            self._note_rx_drop("decrypt_failure", data,
                               source)
            raise SessionError("decrypt failure")
        self.z_rx_pre_expansion_echo_signatures += \
            plain.count(ECHO_SIGNATURE)
        return self._expand_compressed(plain)

    @staticmethod

    def _fid_in_segment(fid, start_fid, total):
        """True when fid is a continuation id of the
        segment starting at start_fid spanning total
        frames (ids wrap at 16 bits)."""
        return total > 1 and 1 <= ((fid - start_fid)
                                   & 0xFFFF) < total

    def _route_continuation(self, fid, payload, buf, pos,
                            out):
        """Route a 0x08 continuation to the open segment
        or to a deduped segment's swallow, by fid range;
        fid=0 (batched, header zeroed) falls back by
        count to the most recently started incomplete
        segment. Returns (handled, out); unhandled is
        an orphan for the caller to count. A known-fid
        continuation in neither range is never appended
        to the open segment - that foreign append is
        the corruption half of the dedup-swallow loop."""
        self._ensure_transport_fields()
        dedup = None
        if fid:
            for d in self._zskips:
                if fid in d["seen"] or self._fid_in_segment(
                        fid, d["fid"], d["total"]):
                    dedup = d
                    break
        open_known = (self._zseg is not None and fid
                      and self._zfid
                      and (fid in self._zcont_fids
                           or self._fid_in_segment(
                               fid, self._zfid,
                               self._ztotal)))
        if fid and dedup is not None and open_known:
            # Both a deduped segment and the open segment
            # own this fid: open wins, but counted (#346).
            self.z_continuation_owner_conflicts += 1
        if fid and dedup is not None and not open_known:
            if out is None:
                out = bytearray(buf[:pos])
            self.z_swallowed += 1
            if fid not in dedup["seen"]:
                dedup["seen"].add(fid)
                dedup["remaining"] -= 1
                if dedup["remaining"] <= 0:
                    self._zskips.remove(dedup)
            return True, out
        if fid:
            # Open segment accepts its own fid range, or
            # any fid when its start rode batched (fid 0,
            # range unknown) and no deduped segment owns
            # this fid (handled above) - except a fid that
            # already expanded as a segment start, which
            # is provably foreign (#346).
            if self._zseg is None or not (
                    open_known or not self._zfid):
                return False, out
            if not self._zfid and fid in self._zseen:
                return False, out
            if out is None:
                out = bytearray(buf[:pos])
            if fid in self._zcont_fids:
                return True, out
            self._zcont_fids.add(fid)
            if self._zfid:
                slot = (fid - self._zfid) & 0xFFFF
            else:
                self.z_unbound_continuations += 1
                slot = self._lowest_empty_slot()
            self._znext = (fid + 1) & 0xFFFF
            return self._accept_continuation(
                slot, payload, out)
        # fid=0 batched continuation: count fallback to
        # the most recently started incomplete segment.
        candidates = [(d["seq"], d) for d in self._zskips]
        if self._zseg is not None:
            candidates.append((self._zopen_seq, None))
        if not candidates:
            return False, out
        _, dedup = max(candidates, key=lambda c: c[0])
        if out is None:
            out = bytearray(buf[:pos])
        sig = (zlib.crc32(payload), len(payload))
        if dedup is not None:
            hashes = dedup.setdefault("hashes", set())
            if sig in hashes:
                # Retransmitted batched fragment: do not
                # decrement twice and complete the swallow
                # early on duplicated bytes (#346).
                self.z_batched_continuation_duplicates += 1
                return True, out
            hashes.add(sig)
            self.z_swallowed += 1
            dedup["remaining"] -= 1
            if dedup["remaining"] <= 0:
                self._zskips.remove(dedup)
            return True, out
        if sig in self._zbatch_hashes:
            self.z_batched_continuation_duplicates += 1
            return True, out
        self._zbatch_hashes.add(sig)
        return self._accept_continuation(
            self._lowest_empty_slot(), payload, out)

    def _lowest_empty_slot(self):
        for slot in range(1, self._ztotal):
            if slot not in self._zparts:
                return slot
        return None

    def _clear_open_segment(self):
        self._zseg = None
        self._zparts = {}
        self._zbuffered = 0
        self._zbatch_hashes = set()
        self._zfrags = 0

    def _accept_continuation(self, slot, payload, out):
        """Buffer one continuation in its fid slot
        (#346): reordered known-fid fragments assemble
        in fid order at emit, buffered bytes are capped
        against the announced segment bound, and an
        oversize segment is dropped counted with the
        stream marked desynced instead of buffering
        unboundedly until inflate."""
        if slot is None or slot in self._zparts:
            return True, out
        if self._zbuffered + len(payload) \
                > MAX_Z_SEGMENT_BYTES:
            self.z_segment_oversize_drops += 1
            self._note_failed(
                self._zfid,
                getattr(self, "_zstart_sig", None))
            self._clear_open_segment()
            self._mark_desync()
            return True, out
        self._zparts[slot] = bytes(payload)
        self._zbuffered += len(payload)
        self._zfrags -= 1
        if self._zfrags <= 0:
            self._emit_segment(out)
        return True, out

    def _queue_skip(self, fid, total):
        """Swallow a refused/deduped segment's
        continuations by fid range, bounded (#346:
        remaining is capped at the segment frame bound
        even when the peer announced more)."""
        if not fid or total <= 1:
            return
        if any(d["fid"] == fid for d in self._zskips):
            return
        self._zseq += 1
        self._zskips.append({
            "fid": fid,
            "total": min(total, MAX_Z_SEGMENT_FRAMES),
            "remaining": min(total - 1,
                             MAX_Z_SEGMENT_FRAMES - 1),
            "seen": set(), "hashes": set(),
            "seq": self._zseq})
        while len(self._zskips) > 32:
            old = self._zskips.pop(0)
            self.z_skip_leftover += old["remaining"]

    def _expand_compressed(self, buf: bytes) -> bytes:
        """Expand net-layer compressed frames in a received
        buffer (see __init__): 0x0F start frames and their
        0x08 continuations are replaced, in place, by one
        plain data frame carrying the inflated message
        bundle; 0x0E standalone frames inflate through a
        fresh stream the same way. The 0x40 bit (0x4F /
        0x48 / 0x4E) is the reliable-window copy of a
        frame: expansions are deduplicated by frame id,
        and a continuation is accepted by fragment count
        while a segment is open (exact-id repeats are
        dropped as retransmissions). The sequential-id
        rule this replaces orphaned every continuation of
        a segment whose start rode batched in a datagram
        (zeroed header, fid read as 0, so the expected
        next id was 1) or whose continuation rode batched
        (fid 0), and any fid gap from an interleaved
        frame - entry limbo 2026-12-12: limbo census
        0x08:4 / 0x48:60 with no 0x0F/0x4F ever counted,
        raw echo signatures 0, because the bundle never
        inflated. A datagram can batch several frames;
        the walk steps frame to frame by the [10:12]
        length (fragment frames carry length 0, capped
        at the 948-byte fragment payload so a batched
        follower is not swallowed).
        Buffers with no compressed frames are returned
        unchanged, and on any framing surprise the
        un-walked remainder passes through verbatim -
        receive never does worse than the pre-fix client,
        which silently dropped every compressed frame
        (the ExamineGui death, INTERACT.md passes 1-8)."""
        if not isinstance(buf, (bytes, bytearray,
                                memoryview)):
            raise ValueError(
                f"buf must be bytes, got "
                f"{type(buf).__name__}")
        buf = bytes(buf)
        self._ensure_transport_fields()
        self._note_datagram(buf)
        if len(buf) < 12 or buf[0] != 0x4D:
            self.z_dg_non_magic_buffers += 1
            self.z_dg_non_magic_bytes += len(buf)
            self.z_dg_non_magic_echo_signatures += \
                buf.count(ECHO_SIGNATURE)
            return buf
        out = None
        pos = 0
        n = len(buf)
        while pos + 12 <= n:
            if buf[pos] != 0x4D \
                    and buf[pos:pos + 7] != b"\x00" * 7:
                # Neither magic nor a batched zeroed
                # header: not a frame boundary (#346).
                # Remainder passes through verbatim,
                # counted as a walk break.
                self._note_walk_break(buf, pos,
                                      "bad_frame_magic")
                break
            fid = int.from_bytes(buf[pos + 3:pos + 5], "big")
            ftype = buf[pos + 7]
            base = ftype & 0x3F
            total = int.from_bytes(buf[pos + 8:pos + 10], "big")
            lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
            if base in (0x0F, 0x08) and lenf == 0:
                plen = min(948, n - (pos + 12))
            else:
                plen = lenf
            if plen < 0 or pos + 12 + plen > n:
                self._note_walk_break(buf, pos,
                                      "plen_overrun")
                break
            self.z_dg_frames_walked += 1
            self._note_frame_type(
                ftype, fid,
                int.from_bytes(buf[pos + 5:pos + 7],
                               "big"),
                plen)
            if not fid:
                self.z_dg_fid0_frames += 1
            if fid and fid not in self._z_ack_pending_set:
                # Bounded, duplicate-free ack queue (#346):
                # duplicates append once, and past the cap
                # the oldest fid drops counted.
                if len(self._z_ack_pending) \
                        >= MAX_Z_ACK_PENDING:
                    oldest = self._z_ack_pending.pop(0)
                    self._z_ack_pending_set.discard(oldest)
                    self.z_ack_pending_dropped += 1
                self._z_ack_pending.append(fid)
                self._z_ack_pending_set.add(fid)
                self.z_ack_fids_noted += 1
            payload = buf[pos + 12:pos + 12 + plen]
            if buf[pos] == 0x4D and int.from_bytes(
                    buf[pos + 1:pos + 3], "big") \
                    != frame_checksum(
                        buf[pos:pos + 12 + plen]):
                # Census only: captured live traffic
                # carries checksum mismatches on compressed
                # frames, so this never refuses (#346).
                self.z_bad_checksum_frames += 1
            if base not in _KNOWN_FRAME_BASES:
                self.z_unknown_base_frames += 1
            hash_status = None
            if fid:
                hash_status = self._note_fid_hash(
                    fid, base, payload)
            if base in (0x0F, 0x08) and lenf > 948:
                # A nonzero fragment length past the
                # 948-byte fragment cap is corruption; one
                # corrupt length must not jump the walk
                # over real frames (#346). Drop the frame
                # counted, keep walking after it.
                self.z_oversize_fragments += 1
                if out is None:
                    out = bytearray(buf[:pos])
                pos += 12 + plen
                continue
            if base == 0x0F:
                if out is None:
                    out = bytearray(buf[:pos])
                sig = (zlib.crc32(payload), len(payload))
                if len(payload) < 4:
                    # Short start: counted refusal, never
                    # copied verbatim or vanished depending
                    # on neighbours (#346).
                    self.z_short_compressed_frames += 1
                    self._queue_skip(fid, total)
                elif total < 1 \
                        or total > MAX_Z_SEGMENT_FRAMES:
                    self.z_bad_total_frames += 1
                    self._queue_skip(fid, total)
                elif fid and self._zseg is not None \
                        and fid == self._zfid \
                        and sig == self._zstart_sig:
                    # Retransmission of the open segment's
                    # own start: drop, keep reassembling.
                    self.z_dedup_hits += 1
                elif fid and fid in self._zfailed \
                        and self._zfailed[fid] in (sig, None):
                    # Failed segment retransmitted: swallow,
                    # never re-feed the stream (#346).
                    self.z_failed_retransmits += 1
                    self._queue_skip(fid, total)
                elif fid and fid in self._zseen \
                        and self._zseen[fid] in (sig, None):
                    # Reliable-window retransmission of a
                    # segment already expanded: drop it and
                    # swallow its continuations by fid
                    # range - they are not orphans. Never
                    # touch the open segment: a retransmitted
                    # start interleaving a new segment used
                    # to destroy it (see _zskips).
                    self.z_dedup_hits += 1
                    self.z_deduped_echo_signatures += \
                        self._z_sig_by_fid.get(fid, 0)
                    if not self.z_dedup_fid_min \
                            or fid < self.z_dedup_fid_min:
                        self.z_dedup_fid_min = fid
                    if fid > self.z_dedup_fid_max:
                        self.z_dedup_fid_max = fid
                    self._queue_skip(fid, total)
                elif fid and fid not in self._zseen \
                        and fid not in self._zfailed \
                        and hash_status == "same":
                    # Same fid+payload seen before but no
                    # longer in the dedup set: a retransmit
                    # after dedup eviction. Swallow counted
                    # instead of re-feeding the persistent
                    # stream (#346).
                    self.z_dedup_evicted_retransmits += 1
                    self._queue_skip(fid, total)
                else:
                    if fid and fid in self._zseen:
                        # Fid reused for different content:
                        # payload-bound dedup lets it expand
                        # as the new segment it is (#346).
                        self.z_dedup_fid_reuse += 1
                    if self._zseg is not None:
                        # New start overwriting an open
                        # segment: the destroyed bundle is
                        # counted and the stream marked
                        # desynced, never silently replaced
                        # (#346).
                        self.z_segment_overwrites += 1
                        self._note_failed(
                            self._zfid, self._zstart_sig)
                        self._clear_open_segment()
                        self._mark_desync()
                    self._zseq += 1
                    self._zhdr = bytes(buf[pos:pos + 12])
                    self._zfid = fid
                    self._ztotal = total
                    self._zopen_seq = self._zseq
                    self._zsize = int.from_bytes(
                        payload[:4], "little")
                    self._zseg = bytearray(payload[4:])
                    self._zparts = {}
                    self._zbuffered = len(payload) - 4
                    self._zbatch_hashes = set()
                    self._zstart_sig = sig
                    self._zfrags = total - 1
                    self._znext = (fid + 1) & 0xFFFF
                    self._zcont_fids = set()
                    if self._zfrags == 0:
                        self._emit_segment(out)
            elif base == 0x08:
                handled, out = self._route_continuation(
                    fid, payload, buf, pos, out)
                if not handled:
                    # Orphan continuation: no segment open
                    # and no deduped segment owns this
                    # fid - the start was lost or
                    # reordered behind it. The bundle it
                    # belongs to can never inflate; count
                    # it (z_orphans), never append it to
                    # a foreign open segment.
                    self.z_orphans += 1
                    if out is not None:
                        out += buf[pos:pos + 12 + plen]
            elif base == 0x0E:
                if out is None:
                    out = bytearray(buf[:pos])
                sig = (zlib.crc32(payload), len(payload))
                if len(payload) < 4:
                    self.z_short_compressed_frames += 1
                elif fid and fid in self._zfailed \
                        and self._zfailed[fid] in (sig, None):
                    self.z_failed_retransmits += 1
                elif fid and fid in self._zseen \
                        and self._zseen[fid] in (sig, None):
                    self.z_dedup_hits += 1
                elif fid and fid not in self._zseen \
                        and fid not in self._zfailed \
                        and hash_status == "same":
                    self.z_dedup_evicted_retransmits += 1
                else:
                    if fid and fid in self._zseen:
                        self.z_dedup_fid_reuse += 1
                    self._emit_standalone(
                        out, buf[pos:pos + 12], fid, payload,
                        sig)
            elif out is not None:
                chunk = buf[pos:pos + 12 + plen]
                if chunk[:7] == b"\x00" * 7:
                    # Batched follower copied verbatim would
                    # lead the expanded buffer with a zeroed
                    # header once the segment ahead of it is
                    # held for reassembly; restore the magic
                    # + checksum so the output buffer is
                    # canonical frames throughout (the fid
                    # stays 0 - it was never on the wire).
                    chunk = b"\x4d" + chunk[1:]
                    csum = frame_checksum(chunk)
                    chunk = (chunk[:1]
                             + csum.to_bytes(2, "big")
                             + chunk[3:])
                out += chunk
            pos += 12 + plen
        else:
            if pos < n:
                self._note_walk_break(buf, pos,
                                      "short_tail")
        if out is None:
            return buf
        out += buf[pos:]
        return bytes(out)

    def _note_datagram(self, buf):
        """Datagram census (see __init__): every buffer
        entering the expander, walked or not."""
        if not hasattr(self, "z_dg_buffers"):
            # __new__-constructed sessions in tests.
            self.z_dg_buffers = 0
            self.z_dg_bytes = 0
            self.z_dg_frames_walked = 0
            self.z_dg_fid0_frames = 0
            self.z_dg_non_magic_buffers = 0
            self.z_dg_non_magic_bytes = 0
            self.z_dg_non_magic_echo_signatures = 0
            self.z_dg_walk_breaks = 0
            self.z_dg_remainder_bytes = 0
            self.z_dg_remainder_echo_signatures = 0
            self.z_dg_break_examples = []
        self.z_dg_buffers += 1
        self.z_dg_bytes += len(buf)

    def _note_walk_break(self, buf, pos, reason):
        """Walk stopped at pos with bytes un-walked:
        count the remainder and any echo signature
        sitting in it (arrives-unwalked evidence)."""
        remainder = buf[pos:]
        self.z_dg_walk_breaks += 1
        self.z_dg_remainder_bytes += len(remainder)
        self.z_dg_remainder_echo_signatures += \
            remainder.count(ECHO_SIGNATURE)
        if len(self.z_dg_break_examples) < 16:
            self.z_dg_break_examples.append({
                "reason": reason, "pos": pos,
                "remainder": len(remainder),
                "head": remainder[:12].hex()})

    def _note_frame_type(self, ftype, fid, ack, plen):
        """Per-type fid/ack census (see __init__): every
        frame the expander walk touches, keyed by the raw
        type byte so 0x10 and its reliable copy 0x50 stay
        separate. Control headers kept verbatim (last 32)
        because their fid/ack sequence is the pin."""
        if not hasattr(self, "z_frame_type_fids"):
            # __new__-constructed sessions in tests.
            self.z_frame_type_fids = {}
            self.z_ctl_examples = []
        key = "0x%02x" % ftype
        rec = self.z_frame_type_fids.get(key)
        if rec is None:
            rec = {"count": 0, "fid_min": fid,
                   "fid_max": fid, "fid_last": fid,
                   "fids": set(), "ack_min": ack,
                   "ack_max": ack, "ack_last": ack,
                   "plen_max": plen}
            self.z_frame_type_fids[key] = rec
        rec["count"] += 1
        rec["fid_min"] = min(rec["fid_min"], fid)
        rec["fid_max"] = max(rec["fid_max"], fid)
        rec["fid_last"] = fid
        if len(rec["fids"]) < 1024:
            rec["fids"].add(fid)
        rec["ack_min"] = min(rec["ack_min"], ack)
        rec["ack_max"] = max(rec["ack_max"], ack)
        rec["ack_last"] = ack
        rec["plen_max"] = max(rec["plen_max"], plen)
        if (ftype & 0x3F) == 0x10:
            self.z_ctl_examples.append(
                {"type": key, "fid": fid, "ack": ack,
                 "plen": plen})
            del self.z_ctl_examples[:-32]

    def frame_type_fids_snapshot(self):
        """JSON-safe copy of the per-type fid census:
        unique fid set rendered as its size."""
        out = {}
        for key, rec in getattr(
                self, "z_frame_type_fids", {}).items():
            out[key] = {
                "count": rec["count"],
                "fid_min": rec["fid_min"],
                "fid_max": rec["fid_max"],
                "fid_last": rec["fid_last"],
                "fid_unique": len(rec["fids"]),
                "ack_min": rec["ack_min"],
                "ack_max": rec["ack_max"],
                "ack_last": rec["ack_last"],
                "plen_max": rec["plen_max"]}
        return out

    def _note_fid_hash(self, fid, base, payload):
        """Inbound fid census (see __init__): first
        payload hash per fid wins; a repeat with a
        different hash is fid reuse for new content."""
        if not hasattr(self, "z_fid_frames"):
            # __new__-constructed sessions in tests.
            self._fid_hash = {}
            self._fid_hash_order = deque()
            self.z_fid_frames = 0
            self.z_fid_repeats = 0
            self.z_fid_repeats_same = 0
            self.z_fid_repeats_diff = 0
            self.z_fid_diff_examples = []
        self.z_fid_frames += 1
        sig = (zlib.crc32(payload), len(payload))
        first = self._fid_hash.get(fid)
        self._ensure_transport_fields()
        if first is None:
            self._fid_hash[fid] = sig
            self._fid_hash_order.append(fid)
            while len(self._fid_hash_order) > 4096:
                old = self._fid_hash_order.popleft()
                self._fid_hash.pop(old, None)
                # Eviction counted (#346): repeat-diff
                # evidence for the evicted fid resets, and
                # the census must say how often.
                self.z_fid_hash_evictions += 1
            return "new"
        self.z_fid_repeats += 1
        if first == sig:
            self.z_fid_repeats_same += 1
            return "same"
        self.z_fid_repeats_diff += 1
        if len(self.z_fid_diff_examples) < 16:
            self.z_fid_diff_examples.append({
                "fid": fid,
                "base": f"0x{base:02x}",
                "first_len": first[1],
                "new_len": sig[1]})
        return "diff"

    def drain_ack_fids(self):
        """Fids the expander consumed since the last
        drain, in receive order, for the cumulative ack
        (see _z_ack_pending)."""
        self._ensure_transport_fields()
        pending = self._z_ack_pending
        self._z_ack_pending = []
        self._z_ack_pending_set = set()
        return pending

    def _note_expanded(self, fid, sig=None):
        if not fid:
            return
        self._ensure_transport_fields()
        if fid not in self._zseen:
            self._zseen_order.append(fid)
        self._zseen[fid] = sig
        while len(self._zseen_order) > 1024:
            old = self._zseen_order.popleft()
            if old in self._zseen:
                del self._zseen[old]
                # Eviction counted (#346): a retransmit
                # past this point is the desync risk dedup
                # exists to prevent.
                self.z_dedup_evictions += 1
            self._z_sig_by_fid.pop(old, None)

    def _emit_bundle(self, out: bytearray, hdr_src: bytes,
                     bundle: bytes, fid: int = 0):
        """Append a plain data frame carrying an inflated
        bundle. The frame keeps the compressed frame's
        id/ack (and its 0x40 in-world bit as 0x4A), so the
        hold loop's dispatch and ack bookkeeping see the
        frame the GUI client would have seen."""
        self._ensure_transport_fields()
        if not bundle:
            # An empty bundle is never a successful
            # message (#346).
            self.z_empty_bundles_refused += 1
            return
        self.z_expanded_buffers += 1
        sigs = bundle.count(ECHO_SIGNATURE)
        if fid:
            self._z_sig_by_fid[fid] = sigs
        self.z_expanded_raw_signatures += sigs
        if sigs:
            self.z_expanded_with_signature += 1
        hdr = bytearray(hdr_src)
        # A batched start's header is seven zero bytes;
        # restore the magic so dispatch walks the bundle.
        hdr[0] = 0x4D
        hdr[7] = 0x4A if hdr[7] & 0x40 else 0x0A
        hdr[8:10] = (1).to_bytes(2, "big")
        # No mask: _inflate_announced caps bundles at
        # MAX_Z_BUNDLE_BYTES == 0xFFFF, so the length
        # always fits the u16 field exactly (#107).
        hdr[10:12] = len(bundle).to_bytes(2, "big")
        frame = bytes(hdr) + bundle
        csum = frame_checksum(frame)
        out += frame[:1] + csum.to_bytes(2, "big") + frame[3:]

    def _feed_discard(self, zobj, data):
        """Feed deflate bytes through the persistent
        inflater discarding output, bounded. Returns
        True when every byte was consumed, so the stream
        stays in sync even though the bundle itself is
        refused (#346)."""
        try:
            rest = data
            discarded = 0
            while rest:
                chunk = zobj.decompress(rest, 65536)
                discarded += len(chunk)
                if discarded > 4 * MAX_Z_BUNDLE_BYTES:
                    return False
                rest = zobj.unconsumed_tail
                if not chunk and not rest:
                    break
            return not zobj.unconsumed_tail
        except zlib.error:
            return False

    def _inflate_announced(self, zobj, data: bytes,
                           size: int,
                           require_eof: bool = False,
                           persistent: bool = False):
        """Inflate `data` expecting exactly the announced
        `size` bytes, or return None (counting z_errors).
        Output is capped at size + 1 so a segment that
        expands past its announcement - or announces past
        MAX_Z_BUNDLE_BYTES (the u16 reframed-length field)
        - never materializes unbounded in memory, and a
        size mismatch is refused instead of emitted: an
        over-announced bundle would corrupt the reframed
        walk anyway. A standalone (0x0E) stream must also
        reach zlib EOF: a stream truncated after producing
        exactly `size` bytes (adler/end marker missing)
        otherwise emitted as if whole. The persistent
        segment stream is ongoing by design, so no EOF is
        required there.

        Desync posture (#346): a refused persistent
        segment whose bytes are still fed/discarded keeps
        the stream in sync; a zlib error, or bytes that
        cannot be fully consumed, marks the stream
        desynced and later persistent segments are
        refused by count until a fresh handshake."""
        self._ensure_transport_fields()
        if size == 0 or size > MAX_Z_BUNDLE_BYTES:
            self.z_errors += 1
            if size == 0:
                self.z_empty_bundles_refused += 1
            if persistent and not self._feed_discard(
                    zobj, data):
                self._mark_desync()
            return None
        try:
            bundle = zobj.decompress(data, size + 1)
        except zlib.error:
            # A lost fragment desyncs the stream for good;
            # count it, flag desync, and keep receiving
            # rather than kill the session's hold loop.
            self.z_errors += 1
            if persistent:
                self._mark_desync()
            return None
        if len(bundle) != size or zobj.unconsumed_tail \
                or zobj.unused_data \
                or (require_eof and not zobj.eof):
            self.z_errors += 1
            if persistent and zobj.unconsumed_tail \
                    and not self._feed_discard(
                        zobj, zobj.unconsumed_tail):
                self._mark_desync()
            return None
        return bundle

    def _emit_segment(self, out: bytearray):
        """Inflate the completed segment through the
        connection's persistent zlib stream."""
        self._ensure_transport_fields()
        seg = bytes(self._zseg) + b"".join(
            self._zparts[slot]
            for slot in sorted(self._zparts))
        fid, sig = self._zfid, self._zstart_sig
        self._clear_open_segment()
        if self.z_stream_desynced:
            # Refuse posture (#346): do not feed a
            # poisoned stream and report each later
            # segment as fresh corruption.
            self.z_desynced_segments_refused += 1
            self._note_failed(fid, sig)
            return
        bundle = self._inflate_announced(
            self._zobj, seg, self._zsize, persistent=True)
        if bundle is None:
            self._note_failed(fid, sig)
            return
        self.z_messages += 1
        self._note_expanded(fid, sig)
        self._emit_bundle(out, self._zhdr, bundle, fid=fid)

    def _emit_standalone(self, out: bytearray, hdr: bytes,
                         fid: int, payload: bytes,
                         sig=None):
        """Inflate a standalone (0x0E) compressed frame:
        [u32 size] + a complete fresh zlib stream."""
        self._ensure_transport_fields()
        size = int.from_bytes(payload[:4], "little")
        bundle = self._inflate_announced(
            zlib.decompressobj(), payload[4:], size,
            require_eof=True)
        if bundle is None:
            self._note_failed(fid, sig)
            return
        self.z_messages += 1
        self._note_expanded(fid, sig)
        self._emit_bundle(out, hdr, bundle, fid=fid)

    def close(self):
        # Clear handshake state (#346): send/recv after
        # close refuse by name instead of failing as bare
        # OSError against stale kx/session_id.
        self._closed = True
        self.kx = None
        self.session_id = None
        try:
            self.sock.close()
        except OSError:
            pass


def _empty_dispatch_census():
    """Per-connection census of dispatch surprises (#343):
    every frame/message the walk could not cleanly route,
    counted where status surfaces it instead of vanishing.
    A witness that cannot distinguish a quiet server from
    a dropped frame is worth nothing."""
    return {"truncated_frames": 0, "zero_length_frames": 0,
            "dropped_tail_bytes": 0,
            "unknown_frame_types": {},
            "unrouted_data_frames": {},
            "message_walk_desyncs": 0,
            "message_remainder_bytes": 0,
            "fallback_kinds": 0,
            "non_magic_buffers": 0,
            "hold_loop_errors": 0}


def _empty_z_census():
    return {"messages": 0, "errors": 0, "orphans": 0,
            "dedup_hits": 0, "swallowed": 0,
            "skip_leftover": 0, "expanded_buffers": 0,
            "expanded_raw_signatures": 0,
            "expanded_with_signature": 0,
            "ack_fids_noted": 0,
            "deduped_echo_signatures": 0,
            "dedup_fid_min": 0, "dedup_fid_max": 0,
            "last_ack": 0xFFFF, "ack_frames_sent": 0,
            "fid_frames": 0, "fid_repeats": 0,
            "fid_repeats_same": 0, "fid_repeats_diff": 0,
            "fid_diff_examples": [],
            "dg_buffers": 0, "dg_bytes": 0,
            "dg_frames_walked": 0, "dg_fid0_frames": 0,
            "dg_non_magic_buffers": 0,
            "dg_non_magic_bytes": 0,
            "dg_non_magic_echo_signatures": 0,
            "dg_walk_breaks": 0, "dg_remainder_bytes": 0,
            "dg_remainder_echo_signatures": 0,
            "dg_break_examples": [],
            "rx_datagrams": 0, "rx_bytes": 0,
            "rx_sources": {}, "rx_bad_type": 0,
            "rx_session_mismatch": 0,
            "rx_decrypt_failures": 0,
            "rx_pre_expansion_echo_signatures": 0,
            "rx_examples": [],
            "frame_type_fids": {}, "ctl_examples": [],
            "bad_checksum_frames": 0,
            "unknown_base_frames": 0,
            "oversize_fragments": 0,
            "bad_total_frames": 0,
            "short_compressed_frames": 0,
            "segment_overwrites": 0,
            "segment_oversize_drops": 0,
            "batched_continuation_duplicates": 0,
            "unbound_continuations": 0,
            "continuation_owner_conflicts": 0,
            "stream_desynced": False,
            "desync_events": 0,
            "desynced_segments_refused": 0,
            "failed_segments": 0,
            "failed_retransmits": 0,
            "dedup_evictions": 0,
            "dedup_fid_reuse": 0,
            "dedup_evicted_retransmits": 0,
            "ack_pending_dropped": 0,
            "rx_source_overflow": 0,
            "rx_foreign_source": 0,
            "fid_hash_evictions": 0,
            "empty_bundles_refused": 0}


class DMSession:
    """One managed DM session: connect() blocks until in-world,
    then a background thread holds the session until disconnect().
    All post-login sends happen on the hold thread, so frame-id
    allocation stays single-threaded (chat goes through a queue).
    """

    # Subclass hooks: the player session enters the world by a
    # different route and may legitimately stay connected in
    # the character-list lobby (PLAYER.md).
    _require_in_world = True
    # The DM fail-fast in connect() (a configured character
    # is required) applies to the DM session only: a player
    # session legitimately defaults to the first listed
    # character.
    _character_required = True
    # Delay between the character load going out and the
    # (3, 2) ModuleLoaded message that follows it (see
    # _tick). The live probes that established the message
    # sent it seconds after the load; one second keeps the
    # load itself fully dispatched first.
    MODULE_LOADED_DELAY_S = 1.0

    def __init__(self):
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._in_world_evt = threading.Event()
        self._chat_queue = queue.Queue()
        self._raw_queue = queue.Queue()
        self._thread = None
        self._sess = None
        # public-ish state, read via status()
        self.state = "disconnected"
        self.host = None
        self.port = None
        self.account = None
        self.server_name = None
        self.module = None
        self.connected_at = None
        self.in_world_at = None
        self.server_status_at = None
        self.last_error = None
        self.frames_in = 0
        self.frames_out = 0
        # Control (0x10) ack frames sent this connection:
        # with last_ack in the z census, one limbo witness
        # shows whether a covering ack actually went on
        # the wire while the server retransmitted.
        self.ack_frames_sent = 0
        self.chats_sent = 0
        # Raw echo census (2026-12-12, PR #63 residual):
        # frame-iteration counts some echoes (ticks=1) and
        # misses others (ticks=0, answers stop at 2), so
        # count the full EchoRequest signature
        # 50 36 02 0b000000 in EVERY plaintext buffer
        # before dispatch, plus a frame-type census.
        # raw > stream_ticks = echo arrived in plaintext
        # but was not walked (fragment/compressed frame
        # or desync the tail scan misses); raw == 0 while
        # the server sends = never arrived in plaintext.
        self.raw_echo_signatures = 0
        self.frame_type_census = {}
        # Dispatch-surprise census (#343): truncated /
        # zero-length / unknown-type frames, dropped tails,
        # message-walk desyncs, fallback recoveries,
        # unrouted data, hold-loop containment.
        self.dispatch_census = _empty_dispatch_census()
        # Outbound census (2026-12-12, PR #68 residual):
        # ack lane closed -- last_ack covered the deduped
        # range, 123 ack frames sent, deduped bundles carry
        # no echo, yet the server retransmitted the entry
        # set and (54, 2) never started. Next discriminator
        # is what WE send on a limbo entry vs a placed one:
        # outbound frame types + outbound (major, minor)
        # message counts, counted at the send sites so a
        # witness read after disconnect still shows them.
        self.out_frame_type_census = {}
        self.out_message_census = {}
        # (4, 3) send headers (2026-12-12, PR #69
        # residual): placed vs limbo outbound census
        # identical except (4, 3) retry repeats, so the
        # next discriminator is the (4, 3) frame header
        # -- fid + ack at send time, in send order. An
        # ack trailing the entry set or a fid colliding
        # with the flood sequence is droppable by the
        # server without a word; identical headers on
        # placed and limbo close the client side.
        self.area_loaded_send_headers = []
        # Transport compression census snapshot (z_messages /
        # z_errors / z_orphans from NWNSession), refreshed on
        # every dispatched buffer so it survives disconnect:
        # the census counts POST-expansion buffers, so 0x08
        # frames in frame_type_census are orphans the
        # expander dropped, and these three numbers say how
        # much compressed traffic never surfaced.
        self.z_census = _empty_z_census()
        # character-list / entry state (INWORLD.md): after the
        # flood the server sends the DM vault character list
        # (P 11 02); when it names a character the session
        # selects it (p 11 03) and asks to enter the world
        # with the staged character (p 02 0f,
        # Login_LoginIFOCharacter, empty body).
        self.characters = []
        # PlayModule roster (31, 03): object_id -> entry dict
        # with a seen_at stamp. Filled from the join-time push
        # and from dm_roster pulls; see _record_roster.
        self.roster = {}
        # Incoming party traffic (major 14 messages and party
        # chat (9, 6)), recorded as (major, minor, body) by
        # _record_party: the witness that grouping happened.
        self.party_messages = deque(maxlen=200)
        self.party_messages_total = 0
        self._area_generation = 0
        self.recorder_errors = {}
        self.repository_conflicts = 0
        # Incoming chat (major 9), parsed by _record_chat into
        # a bounded ring, newest last: what this session has
        # heard. This is the receiving half of chat - the
        # witness that another seat's sent chat was delivered
        # (AUTH.md SS7). QuickChat barks (22, 0) get their
        # OWN ring, same cap: ambient NPC barks arrive on a
        # ~10 s cadence, and sharing the chat ring let bark
        # noise (parsed or unparsed) evict real chat text
        # (Glimmer wart on #153, 2026-12-16). chat_snapshot
        # merges the two rings by seq, so the witness
        # surface is unchanged; only eviction is separate.
        self.chat_log = deque(maxlen=200)
        self.bark_log = deque(maxlen=200)
        self._chat_seq = 0
        # Server text messages (18, 0x0b): module/server
        # texts pushed to the seat (on-enter notices,
        # feedback strings), recorded by
        # _record_server_messages. Part of the perception
        # record: the module layer can reach a protocol
        # seat with text even though no object stream
        # follows (2026-12-03 census). The ring is bounded
        # at 50, so every entry carries a monotonic seq and
        # server_messages_total counts all received: ring
        # eviction must be gap-detectable on the perception
        # surface, never silent (#259, mirroring chat seq).
        self.server_messages = deque(maxlen=50)
        self.server_messages_total = 0
        # Major-18 census (#282): only (18, 0x0B)
        # feedback was recorded; other (18, x) minors
        # (the combat-traffic candidates the knockdown/
        # taunt flip bars name) were dropped unseen, so
        # arrival itself was unwitnessable. Count by
        # minor + bounded body samples; no parser is
        # claimed for unpinned minors.
        self.major18_total = 0
        self.major18_by_minor = {}
        self.major18_samples = deque(maxlen=10)
        # The game-object stream (5, 1), decoded by
        # _record_object_stream into a per-object table:
        # object_id -> {kind, wire_oid, position, target,
        # seen_at, updates}. The stream is elicited by
        # (3, 2) ModuleLoaded after the load (see _tick);
        # its records are event-driven - an entry sync for
        # the area's objects, then an update per change -
        # so an entry here is where the object was when it
        # last changed, not a live feed (PLAYER.md,
        # Perception).
        self.object_stream = {}
        self.object_stream_messages = 0
        # Unparsed (5, 1) tails (#39 spawn witness): the
        # parser stops its walk at a record type it does
        # not know (only 'U' Update / 0x49 PlayerUpdate are
        # decoded), so a post-entry spawn Add would land
        # here instead of vanishing. Counted by record
        # type, last few kept with raw hex: tails present
        # at a spawn = decode the Add; no tails at a spawn
        # = the server never sent it (replication gate).
        self.object_stream_unparsed = {}
        self.object_stream_unparsed_samples = deque(maxlen=10)
        # Post-PlayerUpdate remainders (#39 witness):
        # last few rest_hex samples, so a record bundled
        # after a 0x49 in the same (5, 1) is diffable
        # against the plain PlayerUpdate body shapes.
        self.object_stream_player_update_samples = \
            deque(maxlen=10)
        # Latest decoded (5, 1) repository contents
        # (store/container open): {"received_at", "items"}
        # with item oids from parse_repository_items.
        # Contents are diff-streamed per repository tag
        # (C container / R inventory / I slots / M store,
        # lowercase = another creature), so they are also
        # kept per tag - {tag: {"received_at", "items":
        # {object_id: item}}} with A/D/M ops applied -
        # or opening the store would overwrite the
        # inventory oids sell needs.
        self.repository_items = None
        self.repository_items_by_tag = {}
        # Recent (5, 1) UpdateObject records carrying a
        # mask-0x40 group, kept as witness events for the
        # interaction verbs: {received_at, object_id, mask,
        # action_target_id, oids}. action_target_id is
        # the parser-decoded embedded target oid of the
        # mask-0x42 action-state record (#21, INTERACT.md
        # pass 3) and decides witness matches exactly;
        # oids (every DWORD in the message body masked to
        # roster form) is the fallback census for action
        # shapes the parser does not decode yet. The
        # total counts every retained event this
        # connection so deque eviction is gap-detectable
        # on the perception surface (#279 flee witness:
        # break-combat reads as no new actor action
        # event during/after the drive-away, which is
        # only meaningful if eviction cannot hide one).
        self.object_update_events = deque(maxlen=100)
        self.object_update_events_total = 0
        # Monotonic witness seq (#361): unlike the total,
        # never reset on reconnect, so an attack-witness
        # baseline taken at queue time cannot be re-crossed
        # by a fresh connection reusing low seqs.
        self._object_update_seq = 0
        # Delete tombstones (#281): a popped entry alone
        # cannot witness a disappearance - stealth
        # perceiver lose/reacquire and a detectable
        # vanishing both read as the Delete itself, so
        # retain it (bounded, total counts eviction).
        self.object_stream_deletes = deque(maxlen=100)
        self.object_stream_deletes_total = 0
        self.object_stream_player_update_samples_total = 0
        # Post-AreaLoaded housekeeping ticks (54, 2),
        # counted by _record_server_messages. The stream
        # starts only after the client answers (4, 3); the
        # 5-byte body carries no object or position data.
        self.stream_ticks = 0
        self._area_loaded_sent = False
        # (4, 3) AreaLoaded answers sent this connection:
        # the scheduled entry answer plus one re-answer
        # per post-entry (4, 1) ClientArea (PlayerSession).
        self.area_loaded_answers = 0
        # Current area from the latest (4, 1) ClientArea
        # (parse_client_area + received_at), or None before
        # the first one. Latest wins unconditionally: entry
        # can carry two (pre-restore, then restore area),
        # and each cross-area transition announces the new
        # area - latching the first would strand the seat
        # reporting a stale area (run #94 T3, 2026-12-08).
        self.current_area = None
        self.client_area_messages = 0
        # Entry timeline witness (2026-12-12): ordered
        # (4, 1) receipts / (4, 3) answers / first (54, 2)
        # tick, so a limbo entry can be read seat-side as
        # "committing (4, 1) never arrived" vs "(4, 1)
        # arrived before the entry answer and was not
        # answered" vs "answers sent, stream never
        # started". Answers/retries/ticks alone (the
        # 2026-12-12 three-seat limbo verbatim) cannot
        # separate those.
        self.entry_timeline = deque(maxlen=64)
        self.first_stream_tick_at = None
        # Seat event emission (events.py): when configured,
        # the recorders below hand qualifying items to the
        # sink the moment they are parsed - the frame-time
        # event stream a wake hook long-polls. Unconfigured
        # (the default) the session records exactly as before.
        # Set via configure_events(); survives reconnects.
        self.event_config = None
        self.event_sink = None
        self.selected_character = None
        self._selected_name = None
        self._pinned_own_oid = None
        self._want_character = None
        self._select_sent = False
        self._ifo_sent = False
        self._ifo_confirmed = False
        self._direct_load_sent = False
        # In-world detection evidence (see _maybe_mark_in_world):
        # latched sightings, re-evaluated whenever entry is
        # requested or new evidence lands, so a (31, 03) that
        # arrives before the entry request cannot strand the
        # session (2026-12-02 race: the DM joined server-side
        # twice while the client timed out waiting).
        self._3103_seen_at = None
        self._entry_requested_at = None
        self._world_traffic_at = None
        self._module_loaded_sent = False
        self._module_loaded_due_at = None
        self._list_received = False
        # hold-thread-owned frame bookkeeping
        self._next_id = 0
        self._last_ack = 0xFFFF
        self._seen_server_ids = set()

    # ------------------------------------------------------------ connect

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0,
                character: str = None):
        if not character and self._character_required:
            # Fail fast: the DM vault list is empty by
            # construction on this build, so without a
            # configured character the direct load is never
            # sent and the session idles in the lobby until
            # the in-world timeout (Dec 3, 2026: two
            # dm_connect attempts burned 120 s each this way).
            raise SessionError(
                "DM entry needs a character resref: pass "
                "'character' or set NWN_DM_CHARACTER - the DM "
                "vault list is empty by construction, so there "
                "is no default to fall back to")
        with self._state_lock:
            if self.state not in ("disconnected",):
                raise SessionError(
                    f"already {self.state}; disconnect first")
            self.state = "connecting"
            self.last_error = None
        self.host, self.port, self.account = host, port, account
        self._want_character = character
        self.characters = []
        self.roster = {}
        self.party_messages = deque(maxlen=200)
        self.party_messages_total = 0
        self._area_generation = 0
        self.recorder_errors = {}
        self.repository_conflicts = 0
        self.chat_log = deque(maxlen=200)
        self.bark_log = deque(maxlen=200)
        self._chat_seq = 0
        self.server_messages = deque(maxlen=50)
        self.server_messages_total = 0
        # Major-18 census (#282): only (18, 0x0B)
        # feedback was recorded; other (18, x) minors
        # (the combat-traffic candidates the knockdown/
        # taunt flip bars name) were dropped unseen, so
        # arrival itself was unwitnessable. Count by
        # minor + bounded body samples; no parser is
        # claimed for unpinned minors.
        self.major18_total = 0
        self.major18_by_minor = {}
        self.major18_samples = deque(maxlen=10)
        self.object_stream = {}
        self.object_stream_messages = 0
        # Unparsed (5, 1) tails (#39 spawn witness): the
        # parser stops its walk at a record type it does
        # not know (only 'U' Update / 0x49 PlayerUpdate are
        # decoded), so a post-entry spawn Add would land
        # here instead of vanishing. Counted by record
        # type, last few kept with raw hex: tails present
        # at a spawn = decode the Add; no tails at a spawn
        # = the server never sent it (replication gate).
        self.object_stream_unparsed = {}
        self.object_stream_unparsed_samples = deque(maxlen=10)
        # Post-PlayerUpdate remainders (#39 witness):
        # last few rest_hex samples, so a record bundled
        # after a 0x49 in the same (5, 1) is diffable
        # against the plain PlayerUpdate body shapes.
        self.object_stream_player_update_samples = \
            deque(maxlen=10)
        # Latest decoded (5, 1) repository contents
        # (store/container open): {"received_at", "items"}
        # with item oids from parse_repository_items.
        # Contents are diff-streamed per repository tag
        # (C container / R inventory / I slots / M store,
        # lowercase = another creature), so they are also
        # kept per tag - {tag: {"received_at", "items":
        # {object_id: item}}} with A/D/M ops applied -
        # or opening the store would overwrite the
        # inventory oids sell needs.
        self.repository_items = None
        self.repository_items_by_tag = {}
        self.object_update_events = deque(maxlen=100)
        self.object_update_events_total = 0
        # Delete tombstones (#281): a popped entry alone
        # cannot witness a disappearance - stealth
        # perceiver lose/reacquire and a detectable
        # vanishing both read as the Delete itself, so
        # retain it (bounded, total counts eviction).
        self.object_stream_deletes = deque(maxlen=100)
        self.object_stream_deletes_total = 0
        self.object_stream_player_update_samples_total = 0
        self.stream_ticks = 0
        self.raw_echo_signatures = 0
        self.frame_type_census = {}
        self.out_frame_type_census = {}
        self.out_message_census = {}
        self.area_loaded_send_headers = []
        self.z_census = _empty_z_census()
        self.dispatch_census = _empty_dispatch_census()
        self.ack_frames_sent = 0
        # Cumulative ack bookkeeping is per-connection:
        # the server frame-id space restarts every
        # connection, so a _last_ack carried over from a
        # previous connection in the same daemon acks
        # fids the server has not sent yet this
        # connection. PR #74 witness 2026-12-12: entry 1
        # placed (ticks=13, server fids to 118), entry 2
        # same daemon limbo (ticks=0/90 s) with every
        # (4, 3) answer header ack=118 while the entry
        # bundle fids ran 2-17 -- the server acked our
        # answers fid by fid (0x50 control ack 75->90)
        # yet retransmitted the bundle anyway and the
        # echo never arrived: its reliable window never
        # accepted our stale cumulative ack, so new
        # reliable deliveries stayed queued behind the
        # unacked entry bundle. Placed-first-entry-after-
        # daemon-restart, limbo-second-entry is the
        # signature all day. Reset with the rest of the
        # per-connection census.
        self._reset_ack_bookkeeping()
        self._area_loaded_sent = False
        # (4, 3) AreaLoaded answers sent this connection:
        # the scheduled entry answer plus one re-answer
        # per post-entry (4, 1) ClientArea (PlayerSession).
        self.area_loaded_answers = 0
        # Current area from the latest (4, 1) ClientArea
        # (parse_client_area + received_at), or None before
        # the first one. Latest wins unconditionally: entry
        # can carry two (pre-restore, then restore area),
        # and each cross-area transition announces the new
        # area - latching the first would strand the seat
        # reporting a stale area (run #94 T3, 2026-12-08).
        self.current_area = None
        self.client_area_messages = 0
        # Entry timeline witness (2026-12-12): ordered
        # (4, 1) receipts / (4, 3) answers / first (54, 2)
        # tick, so a limbo entry can be read seat-side as
        # "committing (4, 1) never arrived" vs "(4, 1)
        # arrived before the entry answer and was not
        # answered" vs "answers sent, stream never
        # started". Answers/retries/ticks alone (the
        # 2026-12-12 three-seat limbo verbatim) cannot
        # separate those.
        self.entry_timeline = deque(maxlen=64)
        self.first_stream_tick_at = None
        self.selected_character = None
        self._selected_name = None
        self._pinned_own_oid = None
        self._select_sent = False
        self._ifo_sent = False
        self._direct_load_sent = False
        self._reset_entry_evidence()
        self._module_loaded_sent = False
        self._module_loaded_due_at = None
        self._list_received = False
        try:
            # A cleartext poll first: names the server for status,
            # and fails fast if the target does not answer at all.
            try:
                info = poll_server(host, port, account, public_id,
                                   timeout=3.0)
                self.server_name = info.get("server_name")
                self.module = info.get("module")
            except (socket.timeout, OSError):
                pass  # login itself is the real reachability test

            sess = NWNSession(host, port)
            self._sess = sess
            sess.handshake()
            self._login(sess, account, public_id, cdkey, password)
            self.connected_at = time.time()
            with self._state_lock:
                self.state = "connected"
            # Settings flood: without it the server never sends the
            # character message (AUTH.md SS6). Replayed verbatim;
            # our DATA frame ids continue after the flood's.
            for fr_bytes in flood_frames:
                sess.send_plaintext(fr_bytes)
                self.frames_out += 1
                # Flood frames are pre-built verbatim:
                # type at [7], payload at [12:] (build_frame
                # layout). Count them so the outbound census
                # sums to frames_out.
                if len(fr_bytes) >= 12:
                    self._note_outbound(fr_bytes[7],
                                        fr_bytes[12:])
                time.sleep(0.01)
            self._next_id = len(flood_frames)
        except Exception as e:
            with self._state_lock:
                self.state = "disconnected"
                self.last_error = f"{type(e).__name__}: {e}"
            if self._sess is not None:
                self._sess.close()
                self._sess = None
            if isinstance(e, SessionError):
                raise
            raise SessionError(self.last_error) from e

        self._stop.clear()
        self._in_world_evt.clear()
        self._thread = threading.Thread(target=self._hold_loop,
                                        name="nwn-dm-hold",
                                        daemon=True)
        self._thread.start()
        if not self._in_world_evt.wait(timeout=in_world_timeout):
            # Last re-check against latched evidence before
            # calling it: a (31, 03) that raced ahead of the
            # entry request must not strand a session the
            # server already has in-world.
            self._maybe_mark_in_world()
        if not self._in_world_evt.is_set():
            err = ("logged in but did not reach in-world state "
                   f"within {in_world_timeout:.0f}s (no P 31 03 "
                   "character message)")
            if self._require_in_world:
                self.disconnect()
                raise SessionError(err)
            with self._state_lock:
                self.last_error = err
        return self.status()

    def _login(self, sess, account, public_id, cdkey, password):
        client_random = int.from_bytes(os.urandom(4), "little")
        sess.send_plaintext(build_bncs(account, public_id,
                                       sess.local_port,
                                       client_random))
        reply = sess.recv_plaintext()
        if reply[:4] == b"BNCS" and len(reply) == 8:
            raise SessionError(
                "server refused the login: a previous session for "
                "this CD key is still being reaped (the server "
                "reaps a vanished client after ~75-95 s; wait and "
                "retry)")
        if reply[:4] != b"BNCR" or len(reply) < 40:
            raise SessionError(
                f"unexpected login reply ({len(reply)} B)")
        challenges = parse_bncr(reply)
        if len(challenges) != 3:
            raise SessionError(
                f"expected 3 BNCR challenges, got "
                f"{len(challenges)}")
        s1, s2, s3 = bnvs_strings(cdkey, public_id, password,
                                  challenges)
        sess.send_plaintext(build_bnvs(s1, s2, s3))
        bnvr = sess.recv_plaintext()
        if bnvr[:4] != b"BNVR":
            raise SessionError("no BNVR verdict from server (a "
                               "missing password is dropped "
                               "silently this way)")
        verdict, code = parse_bnvr(bnvr)
        if verdict != "success":
            meaning = BNVR_CODES.get(code, "unknown reason")
            raise SessionError(
                f"login rejected by server (BNVR code {code}: "
                f"{meaning})")

    # ------------------------------------------------------------ hold loop

    # Net-layer fragmentation (INWORLD.md Door 1, traced
    # from the real client): a frame carries at most 948
    # payload bytes (960-byte frame cap minus the 12-byte
    # header); a longer message rides as N frames whose
    # headers carry the total count and each frame's own
    # payload length (protocol.build_frame_multi). The
    # server's receive window is 16 frames, so a burst is
    # paced: a short pause between frames and a longer
    # one every FRAGMENT_BATCH frames keeps an unacked
    # burst inside the window while the server drains it.
    FRAGMENT_CHUNK = 948
    FRAGMENT_BATCH = 12
    FRAGMENT_FRAME_PAUSE_S = 0.015
    FRAGMENT_BATCH_PAUSE_S = 0.4

    def _reset_ack_bookkeeping(self):
        """Per-connection cumulative-ack reset (see
        connect): server frame ids restart every
        connection, so the ack and seen set must too."""
        self._last_ack = 0xFFFF
        self._seen_server_ids = set()

    def _note_server_frame(self, fid):
        """Register a received server frame id and advance
        the cumulative ack our frames carry. The ack is
        the highest id received this connection; the seen
        set restarts if the id wraps past 0xFFFF."""
        if not fid:
            return
        if self._last_ack != 0xFFFF \
                and fid < self._last_ack - 32768:
            self._seen_server_ids.clear()
            self._last_ack = fid
        elif self._last_ack == 0xFFFF or fid > self._last_ack:
            self._last_ack = fid
        self._seen_server_ids.add(fid)

    def _note_outbound(self, ftype, payload=None):
        key = f"0x{ftype:02x}"
        self.out_frame_type_census[key] = \
            self.out_frame_type_census.get(key, 0) + 1
        if payload is not None:
            if len(payload) >= 3 and payload[0] == 0x70:
                mkey = f"{payload[1]},{payload[2]}"
            else:
                mkey = "raw"
            self.out_message_census[mkey] = \
                self.out_message_census.get(mkey, 0) + 1

    def _send_data(self, ftype, payload):
        if len(payload) > self.FRAGMENT_CHUNK:
            return self._send_data_fragmented(ftype, payload)
        frame = build_frame(self._next_id, self._last_ack, ftype,
                            payload)
        if payload[:3] == b"p\x04\x03" \
                and len(self.area_loaded_send_headers) < 32:
            self.area_loaded_send_headers.append(
                {"fid": self._next_id,
                 "ack": self._last_ack})
        self._sess.send_plaintext(frame)
        self._next_id = (self._next_id + 1) & 0xFFFF
        self.frames_out += 1
        self._note_outbound(ftype, payload)
        return time.time()

    def _send_data_fragmented(self, ftype, payload):
        """Send one message as a multi-frame burst. Until
        2026-12-04 _send_data emitted ANY payload as a
        single frame (build_frame hardcodes a frame count
        of 1 and caps the length byte at 255), so every
        message over the 960-byte frame cap - in practice
        only the (02, 0x13) character upload - went out as
        one oversized frame and died in the server's net
        layer before dispatch (CHARGEN_RESEARCH.md SS5
        L3). Small messages keep the established
        single-frame form byte-for-byte."""
        chunks = [payload[i:i + self.FRAGMENT_CHUNK]
                  for i in range(0, len(payload),
                                 self.FRAGMENT_CHUNK)]
        total = len(chunks)
        for idx, chunk in enumerate(chunks):
            frame = build_frame_multi(self._next_id,
                                      self._last_ack, ftype,
                                      chunk, total)
            self._sess.send_plaintext(frame)
            self._next_id = (self._next_id + 1) & 0xFFFF
            self.frames_out += 1
            self._note_outbound(
                ftype, payload if idx == 0 else None)
            if idx + 1 < total:
                if (idx + 1) % self.FRAGMENT_BATCH == 0:
                    time.sleep(self.FRAGMENT_BATCH_PAUSE_S)
                else:
                    time.sleep(self.FRAGMENT_FRAME_PAUSE_S)
        return time.time()

    def _send_control(self):
        self._sess.send_plaintext(
            build_frame(0, self._last_ack, 0x10))
        self.frames_out += 1
        self.ack_frames_sent += 1
        self._note_outbound(0x10)
        return time.time()

    def _dispatch_buffer(self, plain: bytes) -> bool:
        """Dispatch every frame in one received buffer;
        return True when a control frame was among them.
        Iterating frames is the entry-limbo fix
        (2026-12-12): the single-frame parse this replaces
        dispatched only the buffer-leading frame (with an
        unbounded payload), so messages riding frame 2+ of
        a batched datagram - EchoRequest (54, 2) among
        them - never reached the recorders while perception
        from frame 1 stayed live."""
        control_seen = False
        # Census BEFORE dispatch (see field note): the
        # raw count must include buffers/frames dispatch
        # never walks, or it cannot discriminate.
        self.raw_echo_signatures += plain.count(
            ECHO_SIGNATURE)
        if self._sess is not None:
            # Ack every fid the expander consumed, not
            # only the frames that survive expansion:
            # continuation and deduped/swallowed fids
            # otherwise never advance the cumulative ack
            # and the server retransmits the segment
            # (PR #66 dedup storm). Receive order keeps
            # the wrap logic in _note_server_frame sane.
            # Drained before the census snapshot so
            # last_ack in the snapshot covers this buffer.
            for fid in self._sess.drain_ack_fids():
                self._note_server_frame(fid)
            self.z_census = {
                "messages": self._sess.z_messages,
                "errors": self._sess.z_errors,
                "orphans": self._sess.z_orphans,
                "dedup_hits": self._sess.z_dedup_hits,
                "swallowed": self._sess.z_swallowed,
                "skip_leftover":
                    self._sess.z_skip_leftover,
                "expanded_buffers":
                    self._sess.z_expanded_buffers,
                "expanded_raw_signatures":
                    self._sess.z_expanded_raw_signatures,
                "expanded_with_signature":
                    self._sess.z_expanded_with_signature,
                "ack_fids_noted":
                    self._sess.z_ack_fids_noted,
                "deduped_echo_signatures":
                    self._sess.z_deduped_echo_signatures,
                "dedup_fid_min":
                    self._sess.z_dedup_fid_min,
                "dedup_fid_max":
                    self._sess.z_dedup_fid_max,
                "last_ack": self._last_ack,
                "ack_frames_sent": self.ack_frames_sent,
                "fid_frames": self._sess.z_fid_frames,
                "fid_repeats": self._sess.z_fid_repeats,
                "fid_repeats_same":
                    self._sess.z_fid_repeats_same,
                "fid_repeats_diff":
                    self._sess.z_fid_repeats_diff,
                "fid_diff_examples": list(
                    self._sess.z_fid_diff_examples),
                "dg_buffers": self._sess.z_dg_buffers,
                "dg_bytes": self._sess.z_dg_bytes,
                "dg_frames_walked":
                    self._sess.z_dg_frames_walked,
                "dg_fid0_frames":
                    self._sess.z_dg_fid0_frames,
                "dg_non_magic_buffers":
                    self._sess.z_dg_non_magic_buffers,
                "dg_non_magic_bytes":
                    self._sess.z_dg_non_magic_bytes,
                "dg_non_magic_echo_signatures":
                    self._sess
                    .z_dg_non_magic_echo_signatures,
                "dg_walk_breaks":
                    self._sess.z_dg_walk_breaks,
                "dg_remainder_bytes":
                    self._sess.z_dg_remainder_bytes,
                "dg_remainder_echo_signatures":
                    self._sess
                    .z_dg_remainder_echo_signatures,
                "dg_break_examples": list(
                    self._sess.z_dg_break_examples),
                "rx_datagrams":
                    getattr(self._sess,
                            "z_rx_datagrams", 0),
                "rx_bytes":
                    getattr(self._sess, "z_rx_bytes", 0),
                "rx_sources": dict(getattr(
                    self._sess, "z_rx_sources", {})),
                "rx_bad_type":
                    getattr(self._sess,
                            "z_rx_bad_type", 0),
                "rx_session_mismatch":
                    getattr(self._sess,
                            "z_rx_session_mismatch", 0),
                "rx_decrypt_failures":
                    getattr(self._sess,
                            "z_rx_decrypt_failures", 0),
                "rx_pre_expansion_echo_signatures":
                    getattr(
                        self._sess,
                        "z_rx_pre_expansion_echo_"
                        "signatures", 0),
                "rx_examples": list(getattr(
                    self._sess, "z_rx_examples", [])),
                "frame_type_fids":
                    self._sess.frame_type_fids_snapshot()
                    if hasattr(
                        self._sess,
                        "frame_type_fids_snapshot")
                    else {},
                "ctl_examples": list(getattr(
                    self._sess, "z_ctl_examples", [])),
                # #346 transport-hardening census.
                **{key: getattr(
                    self._sess, "z_" + key,
                    False if key == "stream_desynced" else 0)
                   for key in (
                       "bad_checksum_frames",
                       "unknown_base_frames",
                       "oversize_fragments",
                       "bad_total_frames",
                       "short_compressed_frames",
                       "segment_overwrites",
                       "segment_oversize_drops",
                       "batched_continuation_duplicates",
                       "unbound_continuations",
                       "continuation_owner_conflicts",
                       "stream_desynced", "desync_events",
                       "desynced_segments_refused",
                       "failed_segments",
                       "failed_retransmits",
                       "dedup_evictions", "dedup_fid_reuse",
                       "dedup_evicted_retransmits",
                       "ack_pending_dropped",
                       "rx_source_overflow",
                       "rx_foreign_source",
                       "fid_hash_evictions",
                       "empty_bundles_refused")}}
        for fid, ftype, payload, note in \
                _iter_buffer_frames_marked(plain):
            if note == "dropped_tail":
                # Un-walked remainder: censused, never
                # silently discarded (#343).
                self.dispatch_census["dropped_tail_bytes"] \
                    += len(payload)
                continue
            self.frames_in += 1
            key = f"0x{ftype:02x}"
            self.frame_type_census[key] = \
                self.frame_type_census.get(key, 0) + 1
            if note == "truncated":
                self.dispatch_census["truncated_frames"] += 1
            elif note == "zero_length":
                self.dispatch_census[
                    "zero_length_frames"] += 1
            elif note == "unknown_type":
                # Payload zeros or corruption wearing a
                # header: census only. Its fid must not
                # advance the cumulative ack and its
                # payload must not reach the recorders.
                unk = self.dispatch_census[
                    "unknown_frame_types"]
                unk[key] = unk.get(key, 0) + 1
                continue
            # Cumulative ack bookkeeping: register
            # every frame id in the buffer (datagrams
            # batch frames; compressed traffic arrives
            # as fragments) and advance the ack to the
            # highest id received. The exact-sequence
            # rule this replaces only ever inspected the
            # buffer-leading frame and deadlocked on the
            # first gap: the ack starved, the server's
            # reliable window jammed retransmitting the
            # entry set, and new reliable deliveries -
            # ExamineGui replies among them - were never
            # sent (INTERACT.md pass 9).
            self._note_server_frame(fid)
            if (ftype & 0x3F) == 0x0A \
                    and payload[:1] != b"P":
                # Data-shaped frame we cannot route (empty
                # or not P-leading): censused by type, so
                # known non-data and failed routing stay
                # distinguishable (#343).
                unr = self.dispatch_census[
                    "unrouted_data_frames"]
                unr[key] = unr.get(key, 0) + 1
            if (ftype & 0x3F) == 0x0A \
                    and payload[:1] == b"P":
                entries, walked_end = _message_walk(payload)
                kinds = [(maj, mino)
                         for _off, d, maj, mino, _total
                         in entries if d == 0x50]
                fallback = []
                if walked_end < len(payload):
                    # The walk desynced (a schema-less
                    # message in the bundle): recover the
                    # signatures we act on from the
                    # unwalked remainder only - (36, 02)
                    # included: an echo behind a
                    # schema-less message is still the
                    # stream-start witness (2026-12-12
                    # limbo pin). This runs whenever a
                    # remainder exists, not only when the
                    # walk found nothing: a valid first
                    # message used to mask everything
                    # behind the desync (#343). Walked
                    # bytes are never scanned, so chat
                    # text cannot mint evidence.
                    self.dispatch_census[
                        "message_walk_desyncs"] += 1
                    self.dispatch_census[
                        "message_remainder_bytes"] += \
                        len(payload) - walked_end
                    fallback = _fallback_kinds(
                        payload, walked_end)
                    self.dispatch_census["fallback_kinds"] \
                        += len(fallback)
                # A (31, 03) only confirms THIS session's
                # entry when the session actually asked to
                # enter (select/IFO or a direct load). The
                # server also pushes (31, 03) for OTHER
                # characters to sessions still sitting in
                # the character-list lobby; flipping on
                # those masked a real entry failure during
                # the 2026-12-02 party test (lobby sessions
                # reported in-world with no character
                # loaded, so their party messages went
                # nowhere). But the push can also race
                # AHEAD of the entry request - same bundle
                # as the character list, or before the
                # select is sent - and filtering it out
                # then strands the session: the server has
                # the character in-world, no second push
                # comes, and connect() times out (spike
                # log 2026-12-02 14:55/14:59 CT). So the
                # sighting is latched and re-evaluated by
                # _maybe_mark_in_world whenever entry is
                # requested or new evidence lands; the
                # roster (which names the pushed
                # characters) tells our own push from a
                # lobby neighbour's.
                self._note_kinds(kinds, fallback)
                if (0x01, 0x03) in kinds \
                        or (0x01, 0x03) in fallback:
                    self.server_status_at = time.time()
                self._handle_data_payload(payload)
            # 0x50 is control|0x40, the reliable-window
            # copy (limbo census 0x50:10): it wants the
            # same prompt ack reply as 0x10, not the
            # 1.5 s hold-loop timer.
            if (ftype & 0x3F) == 0x10:
                control_seen = True
        return control_seen

    def _note_hold_loop_error(self, where, exc):
        """Record a contained hold-loop failure (#343):
        census + last_error, seat stays connected."""
        self.dispatch_census["hold_loop_errors"] += 1
        self.last_error = (f"hold loop {where}: "
                           f"{type(exc).__name__}: {exc}")
        traceback.print_exc()

    def _hold_loop(self):
        sess = self._sess
        sess.sock.settimeout(0.5)
        last_send = time.time()
        try:
            while not self._stop.is_set():
                now = time.time()
                # Outbound chat queued by say()
                try:
                    text = self._chat_queue.get_nowait()
                except queue.Empty:
                    text = None
                if text is not None:
                    # Per-message containment (#343): a
                    # chat build/send failure records and
                    # censuses, it does not kill the seat.
                    try:
                        last_send = self._send_data(
                            0x4A, self._build_chat(text))
                        self.chats_sent += 1
                    except Exception as e:
                        self._note_hold_loop_error(
                            "chat send", e)
                # Outbound raw messages queued by request_roster()
                try:
                    raw = self._raw_queue.get_nowait()
                except queue.Empty:
                    raw = None
                if raw is not None:
                    last_send = self._send_data(0x4A, raw)
                self._tick(now)
                if now - last_send >= 1.5:
                    last_send = self._send_control()
                try:
                    plain = sess.recv_plaintext(timeout=0.5)
                except socket.timeout:
                    continue
                except (SessionError, AssertionError, OSError):
                    # Counted malformed-datagram refusal
                    # (#346): skip the datagram, keep the
                    # seat connected.
                    if self._stop.is_set():
                        break
                    continue
                if not plain or plain[0] != 0x4D:
                    # Censused, not silently dropped: a
                    # non-magic buffer is either corruption
                    # or a shape dispatch does not know,
                    # and status must say which count it
                    # reached (#343).
                    if plain:
                        self.dispatch_census[
                            "non_magic_buffers"] += 1
                    continue
                # Per-buffer containment (#343): one
                # recorder raising on a malformed payload
                # skips that buffer; the seat stays
                # connected and the next buffer dispatches.
                try:
                    if self._dispatch_buffer(plain):
                        last_send = self._send_control()
                except Exception as e:
                    self._note_hold_loop_error("dispatch", e)
        except Exception as e:
            # A hold-loop exception used to drop the seat silently
            # (state flipped to disconnected, no reason anywhere).
            # Record it where status surfaces it and log the trace.
            self.last_error = f"hold loop: {type(e).__name__}: {e}"
            traceback.print_exc()
        finally:
            with self._state_lock:
                if self.state != "disconnecting":
                    self.state = "disconnected"
            sess.close()

    # ---------------------------------------------------- subclass hooks

    def _tick(self, now):
        """Per-iteration hold-loop hook (called roughly every
        half second while connected). The base session sends
        the (3, 2) ModuleLoaded message once, shortly after
        the character load: the real client sends it when it
        has loaded the module, and live probes (2026-12-04,
        PLAYER.md Perception) show the server's major-5
        object-update stream to a seat stays shut until it
        arrives - the entry (5, 1) burst and later
        other-creature updates appear only in sessions that
        sent it after the load (the same message sent in the
        character-list lobby, before any load, changed
        nothing). Subclasses drive their own timers on top
        (the player session's delayed entry request)."""
        if not self._module_loaded_sent \
                and self._module_loaded_due_at is not None \
                and now >= self._module_loaded_due_at:
            self._send_data(0x4A, MODULE_LOADED)
            self._module_loaded_sent = True

    def _build_chat(self, text: str) -> bytes:
        return build_dm_chat(text)

    # ------------------------------------------- in-world detection

    def _entry_requested(self) -> bool:
        return (self._ifo_sent or self._direct_load_sent
                or self._select_sent)

    def _reset_entry_evidence(self):
        """Clear the per-connection entry evidence latches.
        server_status_at belongs here too (#343): it was
        initialised once and survived reconnect, so a
        reconnected seat reported the previous connection
        status time as its own."""
        self._ifo_confirmed = False
        self._3103_seen_at = None
        self._entry_requested_at = None
        self._world_traffic_at = None
        self.server_status_at = None

    def _mark_entry_requested(self):
        """Stamp the first entry request and re-evaluate the
        latched detection evidence against it."""
        if self._entry_requested_at is None:
            self._entry_requested_at = time.time()
        self._maybe_mark_in_world()

    def _note_kinds(self, kinds, fallback_kinds=()):
        """Latch in-world detection evidence from one DATA
        payload's message kinds, then re-evaluate. Called on
        the hold thread before _handle_data_payload records
        the payload's contents. `kinds` are walked kinds in
        wire order; `fallback_kinds` were recovered from an
        unwalked remainder by signature scan - they may
        latch the (31, 03) sighting (the limbo shape) but
        never feed the world-traffic leg, or one
        payload-embedded byte run could supply both
        in-world evidence legs (#343)."""
        now = time.time()
        if self._3103_seen_at is None and (
                (0x31, 0x03) in kinds
                or (0x31, 0x03) in fallback_kinds):
            self._3103_seen_at = now
        # World traffic: allowlisted majors only (the
        # area/object stream, chat, script traffic). Any
        # unknown framed kind used to latch this leg, so
        # one garbage header after an entry request flipped
        # the seat in-world with no area ever flowing.
        if self._world_traffic_at is None and any(
                _is_world_traffic(k) for k in kinds):
            self._world_traffic_at = now
        self._maybe_mark_in_world()

    def _merge_characters(self, chars):
        """Merge a (11, 02) vault list into self.characters
        by resref instead of replacing it wholesale: a
        partial/second list that omits the selected resref
        must not erase the own name/oid surface (#107,
        2026-12-15 baseline own=(unknown) oid=None)."""
        by_resref = {resref.lower(): i for i, (name, resref)
                     in enumerate(self.characters)}
        batch_seen = set()
        for name, resref in chars:
            key = resref.lower()
            if key in batch_seen:
                # Duplicate resref inside one list (#319):
                # first entry wins, never silent last-wins.
                # The parser refuses such lists outright;
                # this guards direct callers.
                continue
            batch_seen.add(key)
            if key in by_resref:
                self.characters[by_resref[key]] = (name, resref)
            else:
                by_resref[key] = len(self.characters)
                self.characters.append((name, resref))
            if self.selected_character \
                    and key == self.selected_character.lower() \
                    and not getattr(self, "_selected_name", None):
                self._selected_name = name

    def _own_name(self):
        """Selected character display name: the name latched
        at select/direct-load time wins, else the current
        vault-list match for the selected resref."""
        latched = getattr(self, "_selected_name", None)
        if latched:
            return latched
        for name, resref in self.characters:
            if self.selected_character \
                    and resref.lower() \
                    == self.selected_character.lower():
                return name
        return None

    def _roster_has_self(self) -> bool:
        """True when the roster names this session's selected
        character: proof that a (31, 03) push was ours, not
        a lobby neighbour's. Needs the character list's
        name for the selected resref; a direct-loaded
        character with no list entry cannot be matched this
        way and relies on the other evidence rules."""
        own_name = self._own_name()
        if not own_name:
            return False
        with self._state_lock:
            return any(e.get("name") == own_name
                       for e in self.roster.values())

    def _maybe_mark_in_world(self):
        """Fire the in-world event when the latched evidence
        confirms THIS session's entry. Entry must have been
        requested; then any of these confirms it:

        - a (31, 03) sighted at/after the entry request
          (the original guard's path);
        - the roster naming our selected character (an
          early (31, 03) was ours - the race case);
        - world traffic at/after the entry request (the
          area/object stream only flows once loaded).

        A pre-entry (31, 03) for another character satisfies
        none of these, so lobby sessions still cannot flip
        in-world on a neighbour's push. Chat buffering does
        not wait on any of this: _record_chat runs from
        session start, so the witness survives detection
        lag either way."""
        if self._in_world_evt.is_set() \
                or not self._entry_requested():
            return
        req = self._entry_requested_at
        confirmed = (
            (self._3103_seen_at is not None
             and req is not None
             and self._3103_seen_at >= req)
            or self._roster_has_self()
            or (self._world_traffic_at is not None
                and req is not None
                and self._world_traffic_at >= req))
        if not confirmed:
            return
        self.in_world_at = time.time()
        with self._state_lock:
            self.state = "in-world"
        self._in_world_evt.set()

    # ---------------------------------------------------- seat events

    def configure_events(self, config, sink):
        """Attach (or, with None, detach) this seat's event
        emission: a SeatEventConfig saying what qualifies and
        the EventSink that streams it (events.py). Called by
        the server layer at connect time from configuration;
        rigs may call it directly. Emission happens in the
        recorders, on the hold thread, at frame-parse time.
        Both None detaches; a half-None, swapped, or non-sink
        pair is refused at attach (#347) instead of surfacing
        later as silently lost wake events."""
        if config is None and sink is None:
            self.event_config = None
            self.event_sink = None
            return
        if config is None or sink is None:
            raise ValueError(
                "configure_events needs both config and sink, "
                "or both None to detach")
        if not isinstance(getattr(config, "seat", None), str) \
                or not hasattr(config, "emit_joins") \
                or not hasattr(config, "emit_party") \
                or callable(getattr(config, "emit", None)):
            raise ValueError(
                "configure_events config must be a "
                "SeatEventConfig, got "
                f"{type(config).__name__}")
        if not callable(getattr(sink, "emit", None)):
            raise ValueError(
                "configure_events sink must provide emit(), "
                f"got {type(sink).__name__}")
        self.event_config = config
        self.event_sink = sink

    def _emit(self, event, ts=None):
        """Hand one built event to the sink. Never raises:
        the sink already swallows write errors, and a bug in
        qualification must not kill the hold loop either."""
        if event is None or self.event_sink is None:
            return
        try:
            self.event_sink.emit(event, ts=ts)
        except Exception:
            pass

    def _emit_qualified(self, qualify, ts=None):
        """Qualify AND emit inside the never-raises guard
        (#347): qualification used to run as an argument
        before _emit was entered, so a qualification bug
        raised exactly where the guard promises it must
        not. qualify is a zero-arg callable building the
        event (or None)."""
        if self.event_sink is None:
            return
        try:
            event = qualify()
        except Exception:
            return
        self._emit(event, ts=ts)

    def _run_recorders(self, names, payload):
        """Run recorders with per-recorder containment and a
        named census (#347): one recorder raising mid-payload
        must not skip every later recorder, and the loss must
        be countable on the perception surface."""
        for name in names:
            try:
                getattr(self, "_record_" + name)(payload)
            except Exception:
                with self._state_lock:
                    self.recorder_errors[name] = \
                        self.recorder_errors.get(name, 0) + 1

    # ------------------------------------------------------------ roster

    def _record_roster(self, payload: bytes):
        """Record every PlayModule character message (31, 03)
        in a DATA payload into self.roster. The server pushes
        these unsolicited - the joining session is sent the
        existing in-world characters plus its own, existing
        sessions are sent the new arrival - and answers a
        (31, 01) pull with a single entry, the most recently
        joined character's (probed live, 2026-12-02, from
        both seats). Entries are keyed by game object id and
        stamped; nothing expires them client-side, because
        the protocol has no leave message - a departed
        character lingers in the server's list through its
        reap window (~75-95 s), and roster_snapshot ages say
        how fresh each entry is."""
        fresh = []
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) != (0x31, 0x03):
                continue
            entry = parse_play_module_character(
                payload[off:off + total])
            if entry is None:
                continue
            entry = dict(entry)
            entry["seen_at"] = time.time()
            # Check-and-insert atomically (#347): the same
            # new oid twice in one bundle used to be fresh
            # twice (two join events), and the emitted entry
            # aliased the stored dict.
            with self._state_lock:
                is_new = entry["object_id"] not in self.roster
                self.roster[entry["object_id"]] = entry
            if is_new:
                fresh.append(copy.deepcopy(entry))
        # A push for a character this seat had not recorded
        # is a join, emitted at frame time (events.py). The
        # join-time full set therefore reports everyone who
        # was already in-world, the seat itself included
        # (tagged "self"); a refresh of a known entry is not
        # news. There is no leave event - the wire has none.
        for entry in fresh:
            self._emit_qualified(
                lambda e=entry: join_event(self.event_config, e),
                ts=entry["seen_at"])

    def request_roster(self):
        """Ask the server for the PlayModule character list
        (bare (31, 01), PLAY_MODULE_LIST_REQUEST). The reply
        is a single (31, 03) - the most recently joined
        character's - arriving on the hold thread and
        recorded by _record_roster; give it a moment before
        reading roster_snapshot()."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot request the roster while session "
                    f"is {self.state}")
        self._raw_queue.put(PLAY_MODULE_LIST_REQUEST)

    def _record_party(self, payload: bytes):
        """Record incoming party traffic in a DATA payload:
        every server party message (major 14) and every party
        chat message, as (major, minor, body bytes). Party
        chat is SENT as (9, 6) but RECEIVED as (18, 6) -
        server-to-player chat rides major 18 (live-proven
        2026-12-02 from the loot system message's framing);
        both are recorded. The party list message carries the
        member object ids, and party chat is only delivered
        to party members, so these records witness a formed
        party from the wire."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if maj == 0x0E or (maj, mino) in ((0x09, 0x06),
                                             (0x12, 0x06)):
                body = payload[off + 7:off + total]
                with self._state_lock:
                    self.party_messages_total += 1
                    self.party_messages.append(
                        (self.party_messages_total,
                         maj, mino, body))
                self._emit_qualified(
                    lambda: party_event(self.event_config,
                                        maj, mino, body))

    def party_snapshot(self, limit=None, since_seq=None) -> list:
        """The recorded incoming party traffic: one dict per
        message with seq, major, minor and the body as hex.
        Bounded ring (200) with a monotonic seq and
        party_messages_total (#347), so eviction is
        gap-detectable; limit/since_seq are the polling form
        (a length-slice of the snapshot is not, once the
        ring rolls)."""
        _validate_snapshot_args(limit, since_seq,
                                allow_none_limit=True)
        with self._state_lock:
            msgs = list(self.party_messages)
        if since_seq is not None:
            msgs = [m for m in msgs if m[0] > since_seq]
        if limit is not None and len(msgs) > limit:
            msgs = msgs[-limit:]
        return [{"seq": seq, "major": maj, "minor": mino,
                 "body": body.hex()}
                for seq, maj, mino, body in msgs]

    def _record_chat(self, payload: bytes):
        """Record every incoming chat message (major 9) in a
        DATA payload into self.chat_log. Parsed entries carry
        channel, speaker and text (protocol.parse_chat_message);
        a message on a known chat minor whose body does not
        parse is still recorded - channel, raw bytes, no text -
        because a delivery witness that silently drops its
        failures is worth nothing.

        Recording runs from session start, independent of
        in-world detection: a session whose entry confirmation
        raced or lagged still holds every message it heard,
        and chat_snapshot serves the ring in any state.

        QuickChat barks ride (22, 0), not major 9 (#129
        Leg B re-pin, 2026-12-16): they land as channel
        "quickchat" with speaker_id + voice_id and no
        text, so an observer seat can witness a voice
        line through player_chat. A (22, 0) body the
        bark parser does not pin is still recorded raw,
        never dropped. Barks (parsed and unparsed alike)
        go to bark_log, NOT chat_log: ambient NPC barks
        on a ~10 s cadence must not evict real chat from
        its 200-entry ring, and real chat must not evict
        the bark witness either - separate caps, one
        merged snapshot (Glimmer wart on #153,
        2026-12-16)."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x16, 0x00):
                raw = payload[off:off + total]
                bark = parse_quickchat_bark(raw[7:])
                if bark is None:
                    entry = {"channel": "quickchat",
                             "minor": mino,
                             "speaker_id": None,
                             "speaker_name": None,
                             "text": None,
                             "voice_id": None,
                             "unparsed": True}
                else:
                    entry = {"channel": "quickchat",
                             "minor": mino,
                             "speaker_id":
                                 bark["speaker_id"],
                             "speaker_name": None,
                             "text": None,
                             "voice_id": bark["voice_id"],
                             "out_of_table":
                                 bark["out_of_table"],
                             "tail_byte":
                                 bark["tail_byte"],
                             "tail_byte_validated":
                                 bark["tail_byte_validated"]}
                    if "trailing_byte" in bark:
                        entry["trailing_byte"] = \
                            bark["trailing_byte"]
                entry["received_at"] = time.time()
                entry["raw"] = raw.hex()
                with self._state_lock:
                    self._chat_seq += 1
                    entry["seq"] = self._chat_seq
                    self.bark_log.append(entry)
                self._emit_qualified(
                    lambda e=dict(entry): qualify_chat(
                        self.event_config, e),
                    ts=entry["received_at"])
                continue
            if maj != 0x09 or mino not in CHAT_CHANNELS:
                continue
            raw = payload[off:off + total]
            entry = parse_chat_message(raw)
            if entry is None:
                entry = {"channel": CHAT_CHANNELS[mino],
                         "minor": mino, "speaker_id": None,
                         "speaker_name": None, "text": None,
                         "unparsed": True}
            entry = dict(entry)
            entry["received_at"] = time.time()
            entry["raw"] = raw.hex()
            with self._state_lock:
                self._chat_seq += 1
                entry["seq"] = self._chat_seq
                self.chat_log.append(entry)
            # Frame-time emission for the seat's wake feed
            # (events.py): qualifying chat - addressed to
            # the seat, or naming it - leaves the session
            # the moment it is parsed, not on a later poll.
            self._emit_qualified(
                lambda e=dict(entry): qualify_chat(
                    self.event_config, e),
                ts=entry["received_at"])

    def chat_snapshot(self, limit: int = 20,
                      since_seq: int = None) -> list:
        """The chat this session has heard: one dict per
        message, oldest first, at most `limit` of the most
        recent, each with age_s (seconds since it arrived)
        and seq (this session's monotonic hearing order).
        With since_seq, only entries heard after that seq
        are returned - the polling form of the witness.
        The rings are bounded separately (200 chat + 200
        QuickChat barks, merged here by seq); older
        messages are gone, not archived. Works in any
        session state: what was heard stays readable
        after a disconnect."""
        _validate_snapshot_args(limit, since_seq)
        now = time.time()
        with self._state_lock:
            entries = [copy.deepcopy(e) for e in self.chat_log]
            entries += [copy.deepcopy(e) for e in self.bark_log]
        entries.sort(key=lambda e: e.get("seq", 0))
        if since_seq is not None:
            entries = [e for e in entries
                       if e.get("seq", 0) > since_seq]
        if len(entries) > limit:
            entries = entries[-limit:]
        for e in entries:
            e["age_s"] = round(now - e.pop("received_at"), 1)
            if isinstance(e.get("position"), tuple):
                e["position"] = [round(v, 2)
                                 for v in e["position"]]
        return entries

    def _record_server_messages(self, payload: bytes):
        """Record server text messages (18, 0x0b) - the
        module/server text channel (on-enter notices,
        script feedback) - and count the post-AreaLoaded
        housekeeping ticks (54, 2). Both ride DATA payloads
        the chat and roster recorders ignore; together they
        complete the census of what reaches a protocol seat
        (2026-12-03: these, roster pushes, chat, and the
        small status ticks are the whole list)."""
        walked_end = 0
        for off, d, maj, mino, total in _walk_messages(payload):
            walked_end = off + total
            if d != 0x50:
                continue
            if maj == 0x12:
                raw18 = payload[off:off + total]
                with self._state_lock:
                    self.major18_total += 1
                    self.major18_by_minor[mino] = \
                        self.major18_by_minor.get(mino, 0) + 1
                    self.major18_samples.append({
                        "minor": mino,
                        "body_len": max(0, len(raw18) - 7),
                        "body_hex": raw18[7:7 + 128].hex(),
                        "received_at": time.time()})
            if (maj, mino) == (0x12, 0x0B):
                raw = payload[off:off + total]
                text, truncated = _printable_text_info(raw[7:])
                entry = {"received_at": time.time(),
                         "text": text,
                         "text_truncated": truncated,
                         "raw": raw.hex()}
                with self._state_lock:
                    self.server_messages_total += 1
                    entry["seq"] = self.server_messages_total
                    self.server_messages.append(entry)
            elif (maj, mino) == (0x36, 0x02):
                self._note_stream_tick()
        if walked_end < len(payload):
            # The walk desynced (a schema-less message in
            # the bundle) before covering the payload: an
            # EchoRequest in the unwalked tail is still the
            # stream-start witness, so scan the tail for
            # its signature - the same fallback the hold
            # loop applies to (31, 03)/(01, 03) kinds
            # (2026-12-12 limbo pin). Walked bytes are
            # excluded, so a counted echo never double-counts.
            # Framing-anchored recovery only (#347): raw
            # signature bytes inside chat text or a name in
            # the tail must not mint ticks / stamp the
            # entry-timeline witness.
            for kind in _fallback_kinds(payload, walked_end):
                if kind == (0x36, 0x02):
                    self._note_stream_tick()

    def _note_stream_tick(self):
        """Count one (54, 2) EchoRequest tick, stamping the
        first into the entry timeline."""
        with self._state_lock:
            self.stream_ticks += 1
            if self.first_stream_tick_at is None:
                self.first_stream_tick_at = time.time()
                self.entry_timeline.append({
                    "at": self.first_stream_tick_at,
                    "kind": "first_tick_54_2",
                    "answers": self.area_loaded_answers,
                    "client_area_messages":
                        self.client_area_messages})

    def _note_area_transition(self, parsed):
        """Bump the area generation when the announced area
        actually changes (#347): object-stream and
        repository entries carry the generation they were
        recorded in, so prior-area state is marked
        stale_area instead of posing as current perception.
        Caller holds _state_lock (or is single-threaded)."""
        cur = self.current_area
        if cur is None or cur.get("resref") != parsed.get("resref") \
                or cur.get("area_oid") != parsed.get("area_oid"):
            self._area_generation += 1

    def _record_client_area(self, payload: bytes):
        """Record (4, 1) ClientArea announces into
        self.current_area (latest wins - see the field's
        note in __init__). Bodies the parser rejects are
        counted but never replace a known area: a truncated
        announce must not blank perception back to
        'unknown'."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) != (0x04, 0x01):
                continue
            parsed = parse_client_area(
                payload[off + 7:off + total])
            now = time.time()
            with self._state_lock:
                self.client_area_messages += 1
                self.entry_timeline.append({
                    "at": now,
                    "kind": "client_area_4_1",
                    "resref": (parsed or {}).get("resref"),
                    "parsed": parsed is not None,
                    # Answers already sent when this (4, 1)
                    # landed: 0 = pre-entry-answer receipt
                    # (not answered by design); the post-entry
                    # re-answer, if any, is the next timeline
                    # entry.
                    "answers_before": self.area_loaded_answers,
                    "area_loaded_sent": self._area_loaded_sent,
                    "ticks": self.stream_ticks})
                if parsed is not None:
                    parsed["received_at"] = now
                    self._note_area_transition(parsed)
                    self.current_area = parsed

    def _record_object_stream(self, payload: bytes):
        """Record every game-object update (5, 1) in a DATA
        payload into self.object_stream, decoded by
        protocol.parse_object_update: area-object ids from
        the entry sync, and per-creature records carrying
        the creature's position (and movement target while
        it has one). A record with a position replaces the
        stored position AND target (a positioned update
        with no target group is an arrival - the target is
        spent); a record without one only refreshes the
        object's seen stamp. Records the parser cannot
        decode are counted in the message total but add no
        entries - the census and the table never invent
        objects."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) != (0x05, 0x01):
                continue
            raw = payload[off:off + total]
            records = parse_object_update(raw)
            now = time.time()
            with self._state_lock:
                self.object_stream_messages += 1
                if not records:
                    continue
                for rec in records:
                    if not isinstance(rec, dict) \
                            or not rec.get("kind"):
                        self.recorder_errors[
                            "object_stream_record"] = \
                            self.recorder_errors.get(
                                "object_stream_record", 0) + 1
                        continue
                    if rec["kind"] == "repository_items":
                        items = copy.deepcopy(
                            rec.get("items") or [])
                        self.repository_items = {
                            "received_at": now,
                            "area_generation":
                                self._area_generation,
                            "items": items}
                        for it in items:
                            slot = self.\
                                repository_items_by_tag\
                                .setdefault(
                                    it.get("tag"),
                                    {"received_at": now,
                                     "items": {}})
                            slot["received_at"] = now
                            slot["area_generation"] = \
                                self._area_generation
                            oid = it.get("object_id")
                            # Unknown-oid / oid-0 ops are
                            # counted, not silently dropped
                            # (#347): latest and by-tag views
                            # diverging must be censused.
                            if it.get("op") == "A" and oid:
                                slot["items"][oid] = \
                                    copy.deepcopy(it)
                            elif it.get("op") == "D" and oid \
                                    and oid in slot["items"]:
                                slot["items"].pop(oid, None)
                            elif it.get("op") == "M" and oid \
                                    and oid in slot["items"]:
                                slot["items"][oid] = {
                                    **slot["items"][oid],
                                    "grid": copy.deepcopy(
                                        it.get("grid"))}
                            else:
                                self.repository_conflicts += 1
                        continue
                    if rec["kind"] == "unparsed_tail":
                        rt = rec["record_type"]
                        self.object_stream_unparsed[rt] = \
                            self.object_stream_unparsed.get(
                                rt, 0) + 1
                        self.object_stream_unparsed_samples\
                            .append({
                                "received_at": now,
                                "record_type": rt,
                                "tail_len": rec["tail_len"],
                                "tail_hex": rec["tail_hex"],
                                "strings": rec.get(
                                    "strings", []),
                                "header_hex":
                                    raw[:7].hex(),
                                "raw_hex": raw.hex()})
                        continue
                    if rec["kind"] == "bundled_delete":
                        # Despawn Delete bundled after a
                        # PlayerUpdate (#90): drop the
                        # entry so a despawned/killed
                        # creature does not linger in
                        # perception. Never creates an
                        # entry for an unknown oid.
                        was_present = self.object_stream.pop(
                            rec["object_id"], None) \
                            is not None
                        self.object_stream_deletes.append({
                            "received_at": now,
                            "object_id": rec["object_id"],
                            "was_present": was_present})
                        self.object_stream_deletes_total += 1
                        continue
                    if rec["kind"] == "player_update":
                        self.object_stream_player_update_samples\
                            .append({
                                "received_at": now,
                                "object_id": rec["object_id"],
                                "rest_len": rec.get(
                                    "rest_len", 0),
                                "rest_hex": rec.get(
                                    "rest_hex", ""),
                                "mask": rec.get("mask"),
                                "body_len": rec.get(
                                    "body_len"),
                                "bundled_hex": rec.get(
                                    "bundled_hex"),
                                "header_hex":
                                    raw[:7].hex(),
                                "raw_hex": raw.hex()})
                        self.object_stream_player_update_samples_total += 1
                        # Never mint a creature entry for the
                        # own oid (#347); refresh an existing
                        # entry stamp only.
                        existing = self.object_stream.get(
                            rec.get("object_id"))
                        if existing is not None:
                            existing["seen_at"] = now
                            existing["updates"] = \
                                existing.get("updates", 0) + 1
                            existing["area_generation"] = \
                                self._area_generation
                        continue
                    if rec["kind"] == "area_object":
                        oid = rec.get("object_id")
                        entry = self.object_stream.get(oid)
                        if entry is None:
                            entry = {"object_id": oid,
                                     "wire_oid": oid,
                                     "kind": "area",
                                     "position": None,
                                     "target": None,
                                     "updates": 0}
                            self.object_stream[oid] = entry
                        # Last record wins (#347): an
                        # area_object for a creature-created
                        # oid relabels it.
                        entry["kind"] = "area"
                        entry["wire_oid"] = oid
                        if rec.get("position"):
                            entry["position"] = list(
                                rec["position"])
                    else:
                        oid = rec.get("object_id")
                        entry = self.object_stream.get(oid)
                        if entry is None:
                            entry = {"object_id": oid,
                                     "wire_oid": rec.get("wire_oid"),
                                     "kind": "creature",
                                     "position": None,
                                     "target": None,
                                     "updates": 0}
                            self.object_stream[oid] = entry
                        if rec.get("wire_oid") is not None:
                            entry["wire_oid"] = rec["wire_oid"]
                        if rec["kind"] == "update_object":
                            entry["kind"] = "creature"
                        if rec["kind"] == "update_object" \
                                and rec.get("position") is not None:
                            entry["position"] = \
                                list(rec["position"])
                            entry["target"] = (
                                list(rec["target"])
                                if rec["target"] is not None
                                else None)
                        if rec["kind"] == "update_object":
                            # Last-seen undecoded groups
                            # (#278): an observer diffing
                            # seated vs standing needs the
                            # mask and candidate bytes on
                            # the entry itself, not only in
                            # the evictable witness deque.
                            entry["last_mask"] = rec["mask"]
                            entry["position_opaque_hex"] = \
                                rec.get(
                                    "position_opaque_hex")
                            entry["ff_group_hex"] = \
                                rec.get("ff_group_hex")
                            # Exact last record (#281): the
                            # accepted mode-toggle refresh is
                            # a position-only record, excluded
                            # from the witness deque, so the
                            # on/off mode-state diff needs the
                            # bytes on the entry itself.
                            entry["last_record_hex"] = \
                                rec.get("record_hex")
                        if rec["kind"] == "bundled_add":
                            # Spawn Add bundled after a
                            # PlayerUpdate (#39): the
                            # entry is a creature only
                            # for subtype 5; position
                            # and name ride the Add.
                            entry["kind"] = (
                                "creature"
                                if rec.get("subtype") == 5
                                else "area")
                            if rec.get("position"):
                                entry["position"] = list(
                                    rec["position"])
                            if rec.get("name"):
                                entry["name"] = rec["name"]
                    entry["seen_at"] = now
                    entry["area_generation"] = \
                        self._area_generation
                    entry["updates"] = \
                        entry.get("updates", 0) + 1
                # Witness events for the interaction verbs:
                # an UpdateObject record with a mask-0x40
                # group (the use action-state record is the
                # mask-0x42 case) - keep the message's DWORD
                # census so a queued use can check whether
                # the record named its target (the oid rides
                # inside the undecoded group; INTERACT.md
                # pass 3). Unknown mask bits (outside the
                # decoded 0x47) retain too (#278): a seated
                # state riding an undecoded bit must not
                # vanish for lacking 0x40. Known position-
                # only movement (0x07) stays out, so the
                # deque is not flooded by plain walks.
                for rec in records:
                    if rec.get("kind") == "update_object" \
                            and ((rec.get("mask") or 0) & 0x40
                                 or (rec.get("mask") or 0)
                                 & ~0x47):
                        oids = set()
                        for i in range(7, len(raw) - 3):
                            (v,) = struct.unpack_from(
                                "<I", raw, i)
                            oids.add(v & 0x7FFFFFFF)
                        self._object_update_seq = getattr(
                            self, "_object_update_seq", 0) + 1
                        self.object_update_events.append({
                            "seq": self._object_update_seq,
                            "generation": getattr(
                                self, "_witness_generation", 0),
                            "received_at": now,
                            "object_id": rec["object_id"],
                            "mask": rec["mask"],
                            "action_target_id":
                                rec.get("action_target_id"),
                            "position_opaque_hex":
                                rec.get(
                                    "position_opaque_hex"),
                            "ff_group_hex":
                                rec.get("ff_group_hex"),
                            "record_hex":
                                rec.get("record_hex"),
                            "header_hex": raw[:7].hex(),
                            "raw_hex": raw.hex(),
                            "oids": oids})
                        self.object_update_events_total += 1

    @staticmethod
    def _action_event_summary(e, now=None):
        """Tool-surface view of one object_update_event:
        actor, mask, decoded action target, candidate
        bytes, age. Raw frame and the DWORD census stay
        internal (bulk, and the census is a fallback
        matcher, not a witness read)."""
        if now is None:
            now = time.time()
        return {
            "object_id": e["object_id"],
            "mask": e["mask"],
            "action_target_id": e.get("action_target_id"),
            "position_opaque_hex":
                e.get("position_opaque_hex"),
            "ff_group_hex": e.get("ff_group_hex"),
            "record_hex": e.get("record_hex"),
            "age_s": round(now - e["received_at"], 1)}

    @staticmethod
    def _entry_witness_summary(entry):
        """Mode-state diff view of one stream entry
        (#281): mask, candidate bytes, exact record.
        None for an absent entry; .get throughout so a
        hand-built entry (tests, area sync) still reads."""
        if entry is None:
            return None
        return {
            "object_id": entry.get("object_id"),
            "kind": entry.get("kind"),
            "updates": entry.get("updates"),
            "position": entry.get("position"),
            "last_mask": entry.get("last_mask"),
            "position_opaque_hex":
                entry.get("position_opaque_hex"),
            "ff_group_hex": entry.get("ff_group_hex"),
            "last_record_hex":
                entry.get("last_record_hex")}

    def object_stream_snapshot(self) -> list:
        """The decoded object stream: one dict per object
        the stream has reported, freshest last-writer-wins,
        each with age_s (seconds since its last update).
        Sorted by object id descending, like the roster."""
        now = time.time()
        with self._state_lock:
            entries = [copy.deepcopy(e)
                       for e in self.object_stream.values()]
            generation = self._area_generation
        for e in entries:
            seen = e.pop("seen_at", now)
            e["age_s"] = round(now - seen, 1)
            e["stale_area"] = \
                e.get("area_generation", generation) != generation
        entries.sort(key=lambda e: -e["object_id"])
        return entries

    def _pin_own_object_id(self):
        """Pin this seat own oid at in-world entry (ported
        from the deployed tree, #107). PC oids are assigned
        downward from 0x7fffffff in join order, so at OUR
        entry the lowest roster oid carrying our name is us;
        the pin may move DOWN for 60 s after entry (our own
        roster entry arriving late), then locks so a later
        same-named joiner cannot steal it."""
        own_name = self._own_name()
        if not own_name:
            return
        with self._state_lock:
            matches = [e["object_id"]
                       for e in self.roster.values()
                       if e.get("name") == own_name]
            pinned = getattr(self, "_pinned_own_oid", None)
            # Revalidate (#347): a pin stuck to a departed
            # same-name oid must not outlive its roster
            # entry, even past the 60 s move-down window.
            if pinned is not None and pinned not in matches:
                self._pinned_own_oid = None
                pinned = None
            if pinned is not None and self.in_world_at \
                    and time.time() - self.in_world_at > 60:
                return
            if matches and (pinned is None
                            or min(matches) < pinned):
                self._pinned_own_oid = min(matches)

    def _same_name_object_ids(self):
        """Every roster oid carrying our character name,
        sorted; >1 means a same-name duplicate is in-world
        and the pinned own oid is a guess to surface, not
        a settled fact."""
        own_name = self._own_name()
        if not own_name:
            return []
        with self._state_lock:
            return sorted(e["object_id"]
                          for e in self.roster.values()
                          if e.get("name") == own_name)

    def _own_object_id(self):
        """Own game object id: pinned at entry, else lowest
        same-name roster oid, else None."""
        self._pin_own_object_id()
        pinned = getattr(self, "_pinned_own_oid", None)
        if pinned is not None:
            return pinned
        matches = self._same_name_object_ids()
        return min(matches) if matches else None

    def _own_perceived_position_info(self):
        """Best own-feet position this seat can perceive,
        as ((x, y, z), source, age_s) or None. Sources,
        freshest first: the (5, 1) object-stream entry
        for our own oid (event-driven - where we were
        when it last changed), else the latest (4, 1)
        ClientArea landing position (stale if we have
        since moved). Age rides along (#353) so callers
        can bound staleness instead of trusting a landing
        of unknown vintage; a missing stamp reads age
        None (unknown, not fresh). Positions are shape/
        finiteness-validated; an exact (0, 0, 0) reads as
        unknown: it is the handler origin default, never
        a trustworthy own-feet."""
        own_oid = self._own_object_id()
        now = time.time()
        with self._state_lock:
            entry = (self.object_stream.get(own_oid)
                     if own_oid is not None else None)
            entry = dict(entry) if entry else None
            area = (dict(self.current_area)
                    if self.current_area else None)
        if entry:
            xyz = _movement_position(entry.get("position"))
            if xyz is not None and xyz != (0.0, 0.0, 0.0):
                seen = entry.get("seen_at")
                age = round(now - seen, 1) if isinstance(
                    seen, (int, float)) and not isinstance(
                    seen, bool) else None
                return xyz, "object_stream", age
        if area:
            xyz = _movement_position(area.get("position"))
            if xyz is not None and xyz != (0.0, 0.0, 0.0):
                received = area.get("received_at")
                age = round(now - received, 1) \
                    if isinstance(received, (int, float)) \
                    and not isinstance(received, bool) \
                    else None
                return xyz, "area_landing", age
        return None

    def _own_perceived_position(self):
        """((x, y, z), source) or None - see
        _own_perceived_position_info for the age."""
        info = self._own_perceived_position_info()
        return (info[0], info[1]) if info else None

    def perception_snapshot(self) -> dict:
        """What this session can currently perceive of the
        world, assembled from everything the wire actually
        delivers to a protocol seat (spike census,
        2026-12-03; PLAYER.md, Perception):

        - the PlayModule roster: who is in-world (name,
          first class, portrait, object id) - no area, no
          position;
        - heard chat: full-form deliveries carry the
          speaker's true position (cross-checked against
          the server's own location record), so a speaker
          is perceivable, positioned, at the moment they
          speak. (A seat's own shout echo is NOT a
          position source: its tail read (0, 0, 0) while
          the server held the creature at (40, 40) -
          own position comes from the module's location
          record, see PLAYER.md, Placement);
        - server text messages (18, 0x0b);
        - the (54, 2) tick stream state;
        - the game-object stream (5, 1), once elicited by
          (3, 2) ModuleLoaded: the area's object ids on
          entry, and other creatures' positions as they
          change (decoded by _record_object_stream -
          event-driven, so a position is where the
          creature was when it last changed).

        (3, 1) ModuleInfo and (4, 1) ClientArea DO arrive
        on this build (census 2026-12-08: one (3, 1) and
        three (4, 1) in a single session - entry, then one
        per cross-area jump); an earlier census that never
        saw them was wrong. The (4, 1) is parsed
        (parse_client_area, pass 30) and surfaces as
        `area`: the seat's current area resref + display
        name + landing position, latest announce wins.
        NOT delivered: a continuous position feed and any
        own-position stream."""
        now = time.time()
        own_name = self._own_name()
        own_oid = self._own_object_id()
        same_name_ids = self._same_name_object_ids()
        heard = []
        # Single lock, deep copies (#347): one returned dict
        # must be one moment, and mutating it must not reach
        # live seat state.
        with self._state_lock:
            chat_entries = [copy.deepcopy(e)
                            for e in self.chat_log]
            server_texts = [copy.deepcopy(e)
                            for e in self.server_messages]
            server_texts_total = self.server_messages_total
            ticks = self.stream_ticks
            area_loaded = self._area_loaded_sent
            area = (copy.deepcopy(self.current_area)
                    if self.current_area else None)
            area_messages = self.client_area_messages
            state = self.state
            server_name = self.server_name
            module = self.module
            selected_character = self.selected_character
            module_loaded_sent = self._module_loaded_sent
            generation = self._area_generation
            recorder_errors = dict(self.recorder_errors)
            repository_conflicts = self.repository_conflicts
            party_total = self.party_messages_total
            roster_raw = [copy.deepcopy(e)
                          for e in self.roster.values()]
            objects_raw = [copy.deepcopy(e)
                           for e in self.object_stream.values()]
            repository_items = copy.deepcopy(
                self.repository_items)
            repository_by_tag = copy.deepcopy(
                self.repository_items_by_tag)
            stream_messages = self.object_stream_messages
            unparsed = {
                (f"0x{rt:02x}" if rt is not None else "none"): n
                for rt, n in
                self.object_stream_unparsed.items()}
            unparsed_samples = [{
                "record_type": e["record_type"],
                "tail_len": e["tail_len"],
                "tail_hex": e["tail_hex"],
                "strings": copy.deepcopy(e.get("strings", [])),
                "header_hex": e.get("header_hex"),
                "raw_hex": e.get("raw_hex"),
                "age_s": round(now - e["received_at"], 1)}
                for e in self.object_stream_unparsed_samples]
            player_update_samples = [{
                "object_id": e["object_id"],
                "rest_len": e["rest_len"],
                "rest_hex": e["rest_hex"],
                "mask": e.get("mask"),
                "body_len": e.get("body_len"),
                "bundled_hex": e.get("bundled_hex"),
                "header_hex": e.get("header_hex"),
                "raw_hex": e.get("raw_hex"),
                "age_s": round(now - e["received_at"], 1)}
                for e in
                self.object_stream_player_update_samples]
            action_events = [
                self._action_event_summary(e, now)
                for e in list(self.object_update_events)[-20:]]
            action_events_total = \
                self.object_update_events_total
            deletes = [{
                "object_id": e["object_id"],
                "was_present": e["was_present"],
                "age_s": round(now - e["received_at"], 1)}
                for e in
                list(self.object_stream_deletes)[-20:]]
            major18_total = self.major18_total
            major18_by_minor = {
                f"0x{k:02x}": v for k, v in
                sorted(self.major18_by_minor.items())}
            major18_samples = [{
                "minor": e["minor"],
                "body_len": e["body_len"],
                "body_hex": e["body_hex"],
                "age_s": round(now - e["received_at"], 1)}
                for e in self.major18_samples]
            deletes_total = \
                self.object_stream_deletes_total
            player_update_total = \
                self.object_stream_player_update_samples_total
        characters = []
        for e in roster_raw:
            seen = e.pop("seen_at", now)
            e["age_s"] = round(now - seen, 1)
            e["stale"] = (now - seen) > 120
            characters.append(e)
        characters.sort(key=lambda e: -e["object_id"])
        objects = []
        for e in objects_raw:
            seen = e.pop("seen_at", now)
            e["age_s"] = round(now - seen, 1)
            e["stale_area"] = \
                e.get("area_generation", generation) != generation
            objects.append(e)
        objects.sort(key=lambda e: -e["object_id"])
        for e in chat_entries:
            if e.get("position"):
                heard.append({
                    "speaker_name": e.get("speaker_name"),
                    "speaker_id": e.get("speaker_id"),
                    "position": [round(v, 2)
                                 for v in e["position"]],
                    "text": e.get("text"),
                    "channel": e.get("channel"),
                    "age_s": round(now - e["received_at"], 1),
                })
        texts = []
        for e in server_texts:
            entry = {"text": e["text"],
                     "text_truncated":
                         bool(e.get("text_truncated")),
                     "age_s": round(now - e["received_at"], 1)}
            if e.get("seq") is not None:
                entry["seq"] = e["seq"]
            # The (18, 0x0B) body starts after the 7-byte
            # frame header; its first WORD is the feedback
            # id. Casts #1-7 were judged on printable text
            # alone, so a bare feedback id (no string) was
            # invisible to the probes - the (6, 0x12)
            # refusal path sends feedback 22 with no text,
            # and only the id distinguishes it from a
            # silent early death. Keep the raw parse
            # defensive: entries without a raw frame (older
            # captures) simply carry no id.
            raw = e.get("raw")
            if raw:
                try:
                    fb = parse_feedback_message(
                        bytes.fromhex(raw)[7:])
                except Exception:
                    fb = None
                if fb is not None:
                    entry["feedback_id"] = fb["id"]
                    if fb.get("name"):
                        entry["feedback_name"] = fb["name"]
            texts.append(entry)
        return {
            "state": state,
            "server_name": server_name,
            "module": module,
            "own": {"name": own_name,
                    "resref": selected_character,
                    "object_id": own_oid,
                    "object_id_ambiguous":
                        len(same_name_ids) > 1,
                    "same_name_object_ids": same_name_ids},
            "area": (
                {"resref": area["resref"],
                 "name": area["name"],
                 "position": [round(v, 2)
                              for v in area["position"]],
                 "facing": round(area["facing"], 3),
                 "area_oid": area["area_oid"],
                 "age_s": round(now - area["received_at"], 1)}
                if area else None),
            "characters": characters,
            "objects": objects,
            "heard_positions": heard,
            "server_texts": texts,
            # Ring-eviction witness (#259): total received
            # this connection vs the bounded list above, so
            # a truncated server_texts cannot pose as the
            # complete record. dropped = evicted from ring.
            "server_texts_total": server_texts_total,
            "server_texts_dropped":
                max(0, server_texts_total - len(texts)),
            "server_texts_truncated":
                server_texts_total > len(texts),
            "stream": {"area_loaded_sent": area_loaded,
                       "ticks_54_2": ticks,
                       "object_messages_5_1": stream_messages,
                       "client_area_messages_4_1":
                           area_messages,
                       "module_loaded_sent":
                           module_loaded_sent,
                       "recorder_errors": recorder_errors,
                       "repository_conflicts":
                           repository_conflicts,
                       "party_messages_total": party_total,
                       "unparsed_tails_5_1": unparsed,
                       "unparsed_tail_samples":
                           unparsed_samples,
                       "player_update_rest_samples":
                           player_update_samples,
                       "object_update_events":
                           action_events,
                       "object_update_events_total":
                           action_events_total,
                       "object_stream_deletes": deletes,
                       "object_stream_deletes_total":
                           deletes_total,
                       "player_update_rest_samples_total":
                           player_update_total,
                       "major18_messages_total":
                           major18_total,
                       "major18_by_minor":
                           major18_by_minor,
                       "major18_samples":
                           major18_samples,
                       "repository_items": (
                           {"age_s": round(
                               now - repository_items[
                                   "received_at"], 1),
                            "stale_area":
                                repository_items.get(
                                    "area_generation",
                                    generation) != generation,
                            "items": repository_items["items"]}
                           if repository_items
                           else None),
                       "repository_items_by_tag": {
                           tag: {"age_s": round(
                                     now - slot[
                                         "received_at"], 1),
                                 "stale_area":
                                     slot.get(
                                         "area_generation",
                                         generation)
                                     != generation,
                                 "items": list(
                                     slot["items"].values())}
                           for tag, slot in
                           repository_by_tag.items()}},
        }

    def roster_snapshot(self) -> list:
        """The recorded roster: one dict per character the
        server has reported, freshest data last-writer-wins,
        each with age_s (seconds since the server last
        reported it). Sorted by object id descending - the
        server assigns PC object ids downward from
        0x7fffffff, so this is roughly join order."""
        now = time.time()
        with self._state_lock:
            entries = [copy.deepcopy(e)
                       for e in self.roster.values()]
        for e in entries:
            seen = e.pop("seen_at", now)
            e["age_s"] = round(now - seen, 1)
            # Past the server reap window (~75-95 s) a
            # lingering entry is explicitly stale (#347),
            # not current fact distinguished only by age.
            e["stale"] = (now - seen) > 120
        entries.sort(key=lambda e: -e["object_id"])
        return entries

    def _handle_data_payload(self, payload: bytes):
        """Called on the hold thread for each DATA frame whose
        payload starts with a 'P' message. The DM session
        watches for the vault character list (P 11 02) and
        answers it with the select + entry request
        (_maybe_select), and records the server's entry
        confirmation (P 02 10) when it arrives (INWORLD.md)."""
        self._run_recorders(
            ("roster", "party", "chat", "server_messages",
             "client_area", "object_stream"), payload)
        # The entry confirmation is a bare 3-byte message
        # (no length field), which the message walker cannot
        # frame; match its signature only at a message
        # boundary (payload start or the end of a walked
        # message), so the same bytes inside chat text or a
        # name cannot mint the confirmation (#343).
        if self._ifo_sent and not self._ifo_confirmed:
            entries, walked_end = _message_walk(payload)
            boundaries = {0, walked_end}
            boundaries.update(off + total
                              for off, _d, _maj, _mino, total
                              in entries)
            if any(payload[pos:pos + 3] == b"P\x02\x10"
                   for pos in boundaries):
                self._ifo_confirmed = True
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:
                chars = parse_character_list(
                    payload[off:off + total])
                # None is a malformed list (#319), not the
                # well-formed empty list: it must not merge,
                # select, or fire the direct load below.
                if chars is not None:
                    self._list_received = True
                if chars:
                    self._merge_characters(chars)
                    self._maybe_select()
                if chars is not None and not self._ifo_sent \
                        and not self._direct_load_sent \
                        and self._want_character:
                    # The DM list is empty by construction on
                    # this build (INWORLD.md), so a configured
                    # DM character is never listed - load it
                    # directly from the server vault instead.
                    self._send_direct_load(self._want_character)
        # Roster/chat recording and any entry request above
        # may have completed the evidence picture (e.g. a
        # (31, 03) in this same bundle, latched before the
        # select was sent): re-evaluate before returning.
        self._maybe_mark_in_world()

    def _maybe_select(self):
        """Select a listed vault character and send the
        entry request. Mirrors the player session's step
        (PLAYER.md): (11, 03) select with flag 0, then the
        empty-body (02, 0f) Login_LoginIFOCharacter
        (DM_LOGIN_IFO, the bare wire form - see its note).
        With no configured preference the first listed
        character is used - a DM vault normally holds the
        DM's own character. Does nothing while the list is
        empty."""
        if self._select_sent or not self.characters:
            return
        want = self._want_character
        pick = None
        for name, resref in self.characters:
            if want and resref.lower() == want.lower():
                pick = (name, resref)
                break
        if pick is None and want is None:
            pick = self.characters[0]
        if pick is None:
            return
        self.selected_character = pick[1]
        self._selected_name = pick[0]
        self._send_data(0x4A, build_character_select(0, pick[1]))
        self._select_sent = True
        self._send_data(0x4A, DM_LOGIN_IFO)
        self._ifo_sent = True
        self._mark_entry_requested()

    def _send_direct_load(self, resref):
        """Load a server-vault character directly with
        (02, 11) (build_login_load_character): the server
        registers the connection's vault directory itself
        and loads the named .bic - no list entry and no
        staged character required (INWORLD.md). This is
        the only DM entry path that works on this build,
        whose DM character list is empty by construction."""
        self.selected_character = resref
        for name, listed in self.characters:
            if listed.lower() == resref.lower():
                self._selected_name = name
                break
        self._send_data(0x4A, build_login_load_character(resref))
        self._direct_load_sent = True
        self._mark_entry_requested()
        self._module_loaded_due_at = (time.time()
                                      + self.MODULE_LOADED_DELAY_S)

    # ------------------------------------------------------------ actions

    def say(self, text: str):
        # A lone surrogate (JSON escape with no
        # partner) queued here detonated in the
        # hold loop encode and disconnected the
        # seat. Refuse before queueing, while the
        # caller can still be told.
        _check_encodable_text(text, "chat text")
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot send chat while session is "
                    f"{self.state}")
        self._chat_queue.put(text)

    def run_script(self, script: str, target_object_id: int = 0):
        """Run a module script from the DM seat (wire (15, 0x08)
        Cheat_RunScript — the dm_runscript console path,
        COMMANDS.md §4). The message rides the raw queue like
        every other outbound wire message, so frame-id
        sequencing stays single-threaded in the hold loop.
        There is no reply frame: verify by the script's effect
        (its own DMVOICE line, a DB row, a journal stage)."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot run a script while session is "
                    f"{self.state}")
        self._raw_queue.put(
            build_cheat_runscript(script, target_object_id))

    def set_var_int(self, target_object_id: int, name: str,
                    value: int):
        """Set a local int on an object from the DM seat (wire
        (31, 0x86) SetVar, INT form — COMMANDS.md §2). Same
        raw-queue send path as run_script; no reply frame."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot set a variable while session is "
                    f"{self.state}")
        self._raw_queue.put(
            build_dm_setvar_int(target_object_id, name, value))

    def heal(self, target_object_id: int):
        """DM Heal (31, 0x20) on one object — COMMANDS.md
        §2a targeted verbs, OBJECTID-only payload. Same
        raw-queue send path as set_var_int; no reply frame,
        verify by the target's HP report."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot heal while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_heal(target_object_id))

    def kill(self, target_object_id: int):
        """DM Kill (31, 0x21) on one object — COMMANDS.md
        §2a targeted verbs, OBJECTID-only payload. Same
        raw-queue send path as set_var_int; no reply frame,
        verify by the death line / journal stage."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot kill while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_kill(target_object_id))

    def goto(self, target_object_id: int):
        """DM Goto (31, 0x22) — DM avatar jumps to the object
        (COMMANDS.md §2a targeted verbs, OBJECTID-only
        payload). Same raw-queue send path as kill; no reply
        frame, verify by dm_perception filling with the
        target area."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot goto while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_goto(target_object_id))

    def select(self, target_object_id: int):
        """DM Select object (31, 0x28) — chooser selection
        before a targeted verb (COMMANDS.md §2a). Same
        raw-queue send path as goto; no reply frame."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot select while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_select(target_object_id))

    def disconnect(self):
        with self._state_lock:
            if self.state == "disconnected":
                return False
            self.state = "disconnecting"
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._sess is not None:
            self._sess.close()
            self._sess = None
        with self._state_lock:
            self.state = "disconnected"
        return True

    def status(self) -> dict:
        now = time.time()
        with self._state_lock:
            st = {
                "state": self.state,
                "host": self.host,
                "port": self.port,
                "account": self.account,
                "server_name": self.server_name,
                "module": self.module,
                "frames_in": self.frames_in,
                "raw_echo_signatures":
                    self.raw_echo_signatures,
                "frame_type_census":
                    dict(self.frame_type_census),
                # Dispatch surprises (#343) + outbound
                # queue depth: the hold loop drains one
                # queued message per iteration, so a
                # growing backlog must be visible here
                # instead of silent.
                "dispatch_census": {
                    k: (dict(v) if isinstance(v, dict)
                        else v)
                    for k, v in
                    self.dispatch_census.items()},
                "chat_queue_depth":
                    self._chat_queue.qsize(),
                "raw_queue_depth":
                    self._raw_queue.qsize(),
                "out_frame_type_census":
                    dict(self.out_frame_type_census),
                "out_message_census":
                    dict(self.out_message_census),
                "area_loaded_send_headers":
                    list(self.area_loaded_send_headers),
                # last_ack / ack_frames_sent refreshed
                # live: the snapshot only moves on a
                # dispatched buffer, and a limbo witness
                # read after the entry must show the ack
                # state as of the read, not the last buffer.
                # rx_* refreshed live for the same
                # reason, sharper: a dropped datagram
                # never dispatches, so a snapshot-only
                # rx census would hide exactly the
                # drops it exists to count.
                "z_census": dict(
                    self.z_census,
                    last_ack=self._last_ack,
                    ack_frames_sent=self.ack_frames_sent,
                    **({"rx_datagrams":
                        self._sess.z_rx_datagrams,
                        "rx_bytes":
                        self._sess.z_rx_bytes,
                        "rx_sources": dict(
                            self._sess.z_rx_sources),
                        "rx_bad_type":
                        self._sess.z_rx_bad_type,
                        "rx_session_mismatch":
                        self._sess.z_rx_session_mismatch,
                        "rx_decrypt_failures":
                        self._sess.z_rx_decrypt_failures,
                        "rx_pre_expansion_echo_"
                        "signatures": self._sess
                        .z_rx_pre_expansion_echo_signatures,
                        "rx_examples": list(
                            self._sess.z_rx_examples),
                        "rx_foreign_source": getattr(
                            self._sess,
                            "z_rx_foreign_source", 0),
                        "rx_source_overflow": getattr(
                            self._sess,
                            "z_rx_source_overflow", 0),
                        "stream_desynced": getattr(
                            self._sess,
                            "z_stream_desynced", False)}
                       if self._sess is not None
                       and hasattr(self._sess,
                                   "z_rx_datagrams")
                       else {})),
                "frames_out": self.frames_out,
                "chats_sent": self.chats_sent,
                "chats_heard": len(self.chat_log)
                + len(self.bark_log),
                "last_error": self.last_error,
            }
        st["connected_for_s"] = (
            round(now - self.connected_at, 1)
            if self.connected_at and self.state != "disconnected"
            else None)
        st["in_world_for_s"] = (
            round(now - self.in_world_at, 1)
            if self.in_world_at and self.state == "in-world"
            else None)
        st["characters"] = [
            {"name": n, "resref": r} for n, r in self.characters]
        st["selected_character"] = self.selected_character
        st["ifo_confirmed"] = self._ifo_confirmed
        # Entry diagnosability (Dec 3, 2026): a lobby stall is
        # diagnosable from dm_status alone - was the list
        # received, was a direct load sent, and was a
        # character even configured?
        st["want_character"] = self._want_character
        st["character_list_received"] = self._list_received
        st["direct_load_sent"] = self._direct_load_sent
        st["module_loaded_sent"] = self._module_loaded_sent
        with self._state_lock:
            area = self.current_area
        st["area"] = (
            {"resref": area["resref"], "name": area["name"]}
            if area else None)
        st["client_area_messages"] = self.client_area_messages
        st["seat_events"] = (self.event_sink.stats()
                             if self.event_sink is not None
                             else None)
        if self.state == "in-world":
            st["phase"] = "in-world"
        elif self._ifo_sent or self._direct_load_sent:
            st["phase"] = "entry-requested"
        elif self.characters:
            st["phase"] = "character-list"
        elif self.state in ("connected", "connecting"):
            st["phase"] = "lobby"
        else:
            st["phase"] = self.state
        return st


def _movement_number(name, value, positive=False,
                     nonnegative=False):
    """Finite movement numeric input (#353): bool, str,
    NaN, inf, and out-of-range values are refused by
    name before any send or thread start, instead of
    firing a verb or mislabelling the outcome stuck."""
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not math.isfinite(value) \
            or (positive and value <= 0) \
            or (nonnegative and value < 0):
        bound = "positive " if positive else \
            "non-negative " if nonnegative else ""
        raise SessionError(
            f"movement {name} must be a finite {bound}"
            f"number, got {value!r}")
    return float(value)


def _witness_timeout(timeout, cap=60.0):
    """Finite witness timeout, validated BEFORE any send
    (#357): NaN parked the barter/loot poll loops forever
    with the verb already queued, inf never expired, and a
    string raised TypeError after the frame was sent.
    Same shape as the dialog/movement validators."""
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) \
            or timeout < 0 or timeout > cap:
        raise SessionError(
            "timeout must be a finite number of seconds "
            f">= 0 and <= {cap:g} (0 checks once without "
            f"waiting), got {timeout!r}")
    return float(timeout)


def _session_target_oid(name, value):
    """Validated targeted-verb oid (#361): bool/float/str,
    the module object (0 and its 0x80000000 alias) and
    OBJECT_INVALID are refused before any send, instead of
    queueing a silent no-op frame or aliasing through mask
    arithmetic (bool -> oid 1, -1 -> 0x7FFFFFFF). Returns
    the packed u32; the roster-form target is packed &
    0x7FFFFFFF."""
    if isinstance(value, bool) \
            or not isinstance(value, int) \
            or not -1 <= value <= 0xFFFFFFFF:
        raise SessionError(
            f"{name} must be a target object id, "
            f"got {value!r}")
    packed = value & 0xFFFFFFFF
    if packed == 0xFFFFFFFF or packed & 0x7FFFFFFF == 0:
        raise SessionError(
            f"{name} must name a target object, not the "
            f"module object or OBJECT_INVALID, got {value!r}")
    return packed


#: Sentinel for examine_witnessed(previous_reply=...):
#: not supplied (use latest same-target history) vs an
#: explicit None (no baseline) vs a caller-bound dict.
_BASELINE_UNSET = object()


def _examine_record_payload(rec):
    """Wire payload for one recorded examine reply, or
    None when the record is malformed (#688): a minor
    outside byte range or a non-bytes body used to crash
    examine_witnessed (before the send from history,
    after it from a fresh arrival) instead of reading
    as a non-matching record."""
    if not isinstance(rec, dict):
        return None
    minor = rec.get("minor")
    body = rec.get("body")
    if isinstance(minor, bool) \
            or not isinstance(minor, int) \
            or not 0 <= minor <= 0xFF \
            or not isinstance(body, (bytes, bytearray,
                                     memoryview)):
        return None
    body = bytes(body)
    return (b"P\x1b" + bytes([minor])
            + struct.pack("<I", 6 + len(body)) + body)


def _strict_bool(name, value):
    """Strict session bool (#357): truthiness let the
    string "false" lock/accept a trade and open windows."""
    if not isinstance(value, bool):
        raise SessionError(
            f"{name} must be a bool, got {value!r}")
    return value


def _movement_position(value):
    """(x, y, z) from a position sample, or None when
    malformed (#353): strings/dicts are never iterated
    into coordinates, 1-tuples and NaN/inf/bool members
    are refused, a 2-sequence reads as z=0."""
    if value is None or isinstance(
            value, (str, bytes, bytearray, dict)):
        return None
    try:
        items = list(value)
    except TypeError:
        return None
    if len(items) not in (2, 3):
        return None
    out = []
    for v in items:
        if isinstance(v, bool) \
                or not isinstance(v, (int, float)) \
                or not math.isfinite(v):
            return None
        out.append(float(v))
    if len(out) == 2:
        out.append(0.0)
    return tuple(out)


def _movement_area_oid(value, allow_invalid=False):
    """Explicit movement area oid (#353): the small
    server oid only. The raw (4,1) 0x8000xxxx form is
    masked; a perception area_object record
    (0x1a560941-style, above the small-oid range) is
    refused by name instead of queueing nothing
    silently at the DriveControl gate."""
    if allow_invalid and value == OBJECT_INVALID:
        return value
    if isinstance(value, bool) \
            or not isinstance(value, int):
        raise SessionError(
            f"movement area_oid must be an int oid, "
            f"got {value!r}")
    oid = value & 0x7FFFFFFF if value >= 0x80000000 \
        else value
    if not 0 < oid <= 0x00FFFFFF:
        raise SessionError(
            f"movement area_oid 0x{value:08x} is outside "
            "the small server area-oid range - perception "
            "area_object records are not wire oids and a "
            "wrong oid queues nothing, silently")
    return oid


def _dist2d(a, b) -> float:
    """Planar distance between two (x, y, ...) points."""
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _printable_text_info(body: bytes):
    """(text, truncated): longest printable-ASCII run, and
    whether other substantial printable runs were dropped
    (#347 - a newline / non-ASCII / colour break used to
    reduce the recorded text to its longest fragment with
    no marker, so feedback judged on it could miss the
    operative half). Runs of 1-2 chars are header/trailing
    bit-region noise, not dropped text."""
    runs = []
    run = []
    for b in body:
        if 0x20 <= b < 0x7F:
            run.append(chr(b))
        else:
            if run:
                runs.append("".join(run))
            run = []
    if run:
        runs.append("".join(run))
    if not runs:
        return "", False
    best = max(runs, key=len)
    truncated = any(r is not best and len(r.strip()) >= 3
                    for r in runs)
    return best.strip(), truncated


def _printable_text(body: bytes) -> str:
    """Best-effort text of a server text message body: the
    longest run of printable ASCII (the wire form carries a
    small binary header - strref and friends - ahead of the
    text, which may itself carry <c...> colour tags)."""
    return _printable_text_info(body)[0]


def _walk_messages(payload: bytes):
    """Yield (offset, dir, major, minor, total_len) per message
    in a frame payload (same framing rule as
    iter_message_kinds, with offsets)."""
    entries, _end = _message_walk(payload)
    yield from entries


# Message kinds a player session can see before entering the
# world: server status, the character list, the small status
# ticks (3, 3) and (10, 3), and the module heartbeat ticks
# (44, 2) an active module broadcasts to connected sessions.
_PRE_WORLD_KINDS = {(0x01, 0x03), (0x11, 0x02), (0x03, 0x03),
                    (0x0A, 0x03), (0x2C, 0x02)}

# Majors whose traffic only flows once a character is in
# the world: area (4), object stream (5), store (7), chat
# (9), inventory/script (12), party (14), server text
# (18), dialog (20), quickchat (22), container (25),
# examine (27), levelup (29), barter (35). The
# world-traffic evidence leg accepts ONLY these (#343):
# the old any-unknown-kind rule let one garbage-but-framed
# header flip a seat in-world, and the echo housekeeping
# major (54) flows in entry limbo, so it is not world
# proof either. Unknown kinds are census-only.
_WORLD_TRAFFIC_MAJORS = frozenset(
    (0x04, 0x05, 0x07, 0x09, 0x0C, 0x0E, 0x12, 0x14, 0x16,
     0x19, 0x1B, 0x1D, 0x23))


def _is_world_traffic(kind) -> bool:
    """Does this walked (major, minor) kind prove world
    traffic? (31, 03) is judged by its own rules and a
    bare server tell (9, 5) can reach a lobby session, so
    neither counts here."""
    return kind[0] in _WORLD_TRAFFIC_MAJORS \
        and kind not in ((0x31, 0x03), (0x09, 0x05))


class PlayerSession(DMSession):
    """One managed player session (PLAYER.md).

    Login differs from the DM's: BNCS connection-record byte
    0x10, a two-challenge BNCR answered by the two-string
    player BNVS, and an empty password is legitimate (a server
    with no player password). After the settings flood the
    server sends the vault character list (P 11 02); the
    session selects a character (p 11 03) and loads it
    directly from the server vault (p 02 11), then sends the
    entry request (p 02 0f, Login_LoginIFOCharacter) AFTER
    the load, on a delay (IFO_DELAY_S).

    The order is load-bearing (live probes, 2026-12-03,
    PLAYER.md "Placement"): with the IFO sent before or
    back-to-back with the load, the creature loads un-placed
    (no area; the module's location-restore jump lands
    nowhere and its saves no-op). With the IFO following the
    load, the module entry chain runs against the loaded
    creature: a saved location is restored by script jump,
    the creature takes its area, and the module's heartbeat
    and exit saves record it. The IFO's own answer on this
    build is NeedCharacter (P 02 10) - nothing is ever
    staged, and the answer never reaches the player client -
    but the request's arrival after the load is what the
    entry chain keys on (INWORLD.md). The (4, 3) AreaLoaded
    answer is likewise scheduled, for after the module's
    entry-restore jump (~8 s post-load): it is the answer
    that commits the jump's area transition, and a session
    that answers early or never stays un-placed even though
    the restore fired. The same commit rule applies to
    every later area transition: a cross-area jump (bridge
    move, script jump, post-restore) leaves the creature
    area-less - saves skip, the location row does not
    follow - until the client re-answers (4, 3). The
    server announces each transition with a (4, 1)
    ClientArea, so once the entry answer has gone out,
    every subsequent (4, 1) gets a fresh (4, 3) re-answer
    (proven live 2026-12-08, run #94 T3 probe: row and
    saves followed each jump only after the re-answer).
    A (4, 1) arriving before the entry answer does not
    trigger an early answer; the scheduled +14 s answer
    covers it - usually. That answer is a single fixed-
    delay shot, and the restore jump can land after it
    (proven live 2026-12-09: a fresh feed-driven seat's
    entry never committed, saves skipping "no area"
    through +95 s, while a probe-driven seat on the same
    boot committed; the pre-answer restore (4, 1) had
    been ignored and no further (4, 1) followed the
    landing). So the entry answer is retried on an
    interval until the (54, 2) housekeeping stream
    starts - the stream only starts once an answer has
    committed the transition - bounded by
    AREA_LOADED_RETRY_MAX so a seat that never commits
    does not answer forever.

    A player session may legitimately remain in the
    character-list lobby (no character in the vault, or the
    entry step not answered), so connect() does not tear the
    session down when in-world is not reached; status()
    reports the phase honestly.
    """

    _require_in_world = False
    _character_required = False

    # Seconds between the direct vault load (02, 11) and the
    # entry request (02, 0f). The probes that pinned the
    # placement behaviour used 8 s (the module's entry chain
    # has its own delays of the same order); the exact value
    # is not critical, the order is.
    IFO_DELAY_S = 8.0

    # Seconds between the direct load and the (4, 3)
    # AreaLoaded answer. The module's entry restore jump
    # fires ~8 s after the load; the answer must land AFTER
    # it to commit the area transition (see the note in
    # _handle_data_payload). 14 s leaves margin on both
    # sides.
    AREA_LOADED_DELAY_S = 14.0

    # Entry-answer retry (2026-12-09): if the restore jump
    # lands after the single +14 s answer, no further
    # (4, 1) announces the landing and the transition
    # never commits. Re-answer every interval until the
    # (54, 2) stream starts (stream_ticks > 0 - it starts
    # only after a committing answer), at most this many
    # retries (~90 s past the entry answer).
    AREA_LOADED_RETRY_INTERVAL_S = 5.0
    AREA_LOADED_RETRY_MAX = 18

    def __init__(self):
        super().__init__()
        self.characters = []
        self.selected_character = None
        self._selected_name = None
        self._pinned_own_oid = None
        self._want_character = None
        self._select_sent = False
        self._ifo_sent = False
        self._load_sent_at = None
        self._area_loaded_due_at = None
        self._area_loaded_retry_due_at = None
        self.area_loaded_retries = 0
        # Character creation (PLAYER.md, Creation): when an
        # upload is configured, the vault-list message triggers
        # a (02, 0x13) .bic upload instead of a select/load,
        # and the entry timers key off the upload the way they
        # key off the direct load on the normal path.
        self._want_upload = None
        self._upload_sent = False
        # Server login-family replies seen this connection:
        # (minor, body, time) for (02, 05) Confirm, (02, 06)
        # Deny and (02, 12) CharacterFail.
        self.login_replies = []
        # Server level-up family messages (major 0x1D) seen
        # this connection: dicts {minor, body, at}. (1D, 04)
        # is the Begin reply, (1D, 01) Confirmation,
        # (1D, 02) Deny, (1D, 03) LevelUpButtonOn.
        self.levelup_events = []
        # Server ExamineGui replies (major 0x1B) seen this
        # connection: dicts {minor, body, at}. The minor is
        # the per-type sender constant (protocol.py,
        # EXAMINE_REPLY_KINDS); the body is the fixture
        # source for the reply layouts (INTERACT.md).
        self.examine_replies = []
        # Loot-family replies (census #41): (25, 1)
        # container status + (12, 5) pickup, dicts
        # {major, minor, parsed, body, at}.
        self.loot_events = []
        self.barter_events = []
        # Census of server->client messages this connection:
        # dicts {major, minor, body, at}, capped. The dialog
        # family's wire form was never recorded (INTERACT.md
        # pass 15), so dialog_witnessed judges by new
        # non-baseline kinds in this census rather than a
        # pinned reply major.
        self.message_events = deque(maxlen=1000)
        # Witness event rings (#357): monotonic seq per
        # ring + a generation bumped on reconnect, so
        # witness marks are seq values, never list lengths
        # (length marks slice a fresh list at a stale
        # offset after reconnect / ring eviction).
        self._loot_seq = 0
        self._barter_seq = 0
        self._examine_seq = 0
        self._census_seq = 0
        self._witness_generation = 0
        # Witnessed attack/examine calls serialize (#361):
        # the wire reply carries no per-call correlation
        # beyond the target oid, so two concurrent calls
        # for one target would both claim the same reply.
        # Serializing makes each call send after the prior
        # watch closes, so its seq baseline is its own.
        self._attack_witness_lock = threading.Lock()
        self._examine_witness_lock = threading.Lock()

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0,
                character: str = None, upload_bic: bytes = None):
        self._want_character = character
        self._want_upload = upload_bic
        self.characters = []
        self.selected_character = None
        self._selected_name = None
        self._pinned_own_oid = None
        self._select_sent = False
        self._ifo_sent = False
        self._load_sent_at = None
        self._area_loaded_due_at = None
        self._area_loaded_retry_due_at = None
        self.area_loaded_retries = 0
        self._upload_sent = False
        self.login_replies = []
        self.levelup_events = []
        self.examine_replies = []
        self.loot_events = []
        self.barter_events = []
        # Census of server->client messages this connection:
        # dicts {major, minor, body, at}, capped. The dialog
        # family's wire form was never recorded (INTERACT.md
        # pass 15), so dialog_witnessed judges by new
        # non-baseline kinds in this census rather than a
        # pinned reply major.
        self.message_events = deque(maxlen=1000)
        # New witness generation (#357): a witness spanning
        # this reset reports reset, never unwitnessed. Seq
        # counters stay monotonic across reconnects.
        self._witness_generation = getattr(
            self, "_witness_generation", 0) + 1
        for _attr in ("_loot_seq", "_barter_seq",
                      "_examine_seq", "_census_seq"):
            if not hasattr(self, _attr):
                setattr(self, _attr, 0)
        return super().connect(host, port, account, public_id,
                               password, cdkey, flood_frames,
                               in_world_timeout, character=character)

    def _login(self, sess, account, public_id, cdkey, password):
        client_random = int.from_bytes(os.urandom(4), "little")
        sess.send_plaintext(build_bncs(
            account, public_id, sess.local_port, client_random,
            conn_byte=BNCS_CONN_BYTE_PLAYER))
        reply = sess.recv_plaintext()
        if len(reply) == 8:
            raise SessionError(
                "server refused the login at the BNCS stage "
                f"(reply {reply.hex()}): a previous session for "
                "this CD key may still be reaped, or the login "
                "class was rejected")
        if reply[:4] != b"BNCR":
            raise SessionError(
                f"unexpected login reply ({len(reply)} B)")
        challenges = parse_bncr(reply)
        if len(challenges) != 2:
            raise SessionError(
                f"expected 2 player BNCR challenges, got "
                f"{len(challenges)}")
        s1, s3 = bnvs_strings_player(cdkey, public_id, password,
                                     challenges)
        sess.send_plaintext(build_player_bnvs(s1, s3))
        bnvr = sess.recv_plaintext()
        if bnvr[:4] != b"BNVR":
            raise SessionError("no BNVR verdict from server (a "
                               "missing password is dropped "
                               "silently this way)")
        verdict, code = parse_bnvr(bnvr)
        if verdict != "success":
            meaning = BNVR_CODES.get(code, "unknown reason")
            raise SessionError(
                f"login rejected by server (BNVR code {code}: "
                f"{meaning})")

    def _build_chat(self, text: str) -> bytes:
        return build_player_chat(text)

    # ------------------------------------------------------------ party

    def _check_in_world(self, what: str):
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot {what} while session is {self.state}")

    def _queue_in_world(self, what: str, frame: bytes):
        """Queue `frame` iff still in-world, atomically
        (#361): the old check-then-queue released the state
        lock before the put, so a disconnect/reconnect
        between the two queued the verb onto the next
        connection. Returns the queued receipt - queued is
        not sent (the hold loop sends on its next tick)
        and not witnessed."""
        lock = getattr(self, "_state_lock", None)
        if lock is None:
            # Bare test session (no __init__): no lock to
            # be atomic under; queue with a receipt.
            self._raw_queue.put(frame)
            return {"queued": True,
                    "state": getattr(self, "state", None),
                    "generation": getattr(
                        self, "_witness_generation", 0),
                    "queued_at": time.time(),
                    "server_text_seq": getattr(
                        self, "server_messages_total", 0)}
        with lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot {what} while session is "
                    f"{self.state}")
            self._raw_queue.put(frame)
            # Queue-time witness mark (#360): server-text
            # seq at the put, under the same lock the
            # recorder bumps it with, so a text arriving
            # before the queue (e.g. during a cast settle)
            # can never witness this verb and an identical
            # repeat after it still can.
            return {"queued": True, "state": self.state,
                    "generation": getattr(
                        self, "_witness_generation", 0),
                    "queued_at": time.time(),
                    "server_text_seq": getattr(
                        self, "server_messages_total", 0)}

    def party_invite(self, object_id: int):
        """Invite the in-world character with this game object
        id to your party (wire (14, 9); protocol.py). The
        server records the invitation; the character joins
        when it accepts. Object ids come from the roster
        (roster_snapshot)."""
        self._check_in_world("invite to a party")
        return self._queue_in_world(
            "invite to a party", build_party_invite(object_id))

    def party_accept(self, object_id: int):
        """Accept a party invitation from the character with
        this game object id (wire (14, 11) - the accept minor
        is 11, not 12; 12 is decline. Live-pinned 2026-12-02,
        see protocol.py's party notes)."""
        self._check_in_world("accept a party invitation")
        return self._queue_in_world(
            "accept a party invitation",
            build_party_accept(object_id))

    def party_list(self):
        """Request the party list (wire (14, 2)). The answer
        (SendServerToPlayerParty_List) lands in the incoming
        party recorder; read it via party_snapshot."""
        self._check_in_world("request the party list")
        return self._queue_in_world(
            "request the party list", build_party_list())

    def party_remove(self, object_id: int):
        """Remove attempt (wire (14, 7), AttemptRemove) on
        the named character: own oid leaves, another
        member's oid is a kick attempt. Desk-pinned, not
        yet live-fired; witness via party list / chat."""
        self._check_in_world("remove a party member")
        return self._queue_in_world(
            "remove a party member",
            build_party_remove(object_id))

    def party_transfer(self, object_id: int):
        self._check_in_world("transfer party leadership")
        return self._queue_in_world(
            "transfer party leadership",
            build_party_transfer(object_id))

    def follow(self, object_id: int):
        """FollowMe (wire (6, 27)) on the named character.
        Builder desk-pinned (protocol.py); not yet
        live-verified - witness is own position closing on
        the target, not a reply frame."""
        _session_target_oid("object_id", object_id)
        self._check_in_world("follow a character")
        return self._queue_in_world(
            "follow a character", build_input_follow(object_id))

    def respawn(self):
        """DeathRespawn (wire (0x25, 0x01)) from a dead seat.
        Live-proven 2026-12-10; witness is server-side
        (location row / reconnect alive), the seat streams
        no confirmation. In-world only (#361): the dead
        seat is still an in-world session, while connecting
        / login / character-select states queued a respawn
        the server could only drop or misapply."""
        self._check_in_world("respawn")
        return self._queue_in_world(
            "respawn", build_death_respawn())

    def party_say(self, text: str):
        """Send party chat (wire (9, 6)). Only party members
        receive it - a member's session recording the message
        (party_snapshot) witnesses the formed party."""
        _check_encodable_text(text, "party chat text")
        self._check_in_world("send party chat")
        return self._queue_in_world(
            "send party chat", build_party_chat(text))

    def quickchat(self, voice_id: int):
        """Send a QuickChat voice line (wire (22, 0)).
        Live-verified 2026-12-16 for voice_id 34 and 7
        (#129 Leg B observer bark); other ids stay
        table candidates. Id range is enforced at the
        tool layer; the builder guards the WORD."""
        self._check_in_world("send quickchat")
        return self._queue_in_world(
            "send quickchat", build_player_quickchat(voice_id))

    def shout(self, text: str):
        """Send a shout (wire (9, 2)). The server delivers
        it to the area's seats (on this module, evidently
        further) AND echoes it back to the sender with the
        full-form tail - the echo is the seat's only wire
        source of its own position (perception_snapshot)."""
        _check_encodable_text(text, "shout text")
        self._check_in_world("shout")
        return self._queue_in_world(
            "shout", build_chat_shout(text))

    def tell(self, player_id: int, text: str):
        """Send a tell (wire (9, 4)) to the connection
        holding server player id `player_id` - the 0-based
        slot the engine log prints one higher ("Joined as
        Player N" is wire id N-1; protocol.build_chat_tell
        has the full wire story). Live-verified 2026-12-03
        on the spike: the target seat's census records the
        tell and the server logs CHAT [ch 4]."""
        _check_encodable_text(text, "tell text")
        self._check_in_world("send a tell")
        return self._queue_in_world(
            "send a tell", build_chat_tell(player_id, text))

    # ------------------------------------------------------------ interaction

    def attack(self, object_id: int):
        """Attack a world object (wire (6, 2); INTERACT.md
        pass 28). OBJECTID only, the same family shape as
        examine/dialog. Desk-pinned from the dispatcher
        decode + registry; NOT live-proven yet - the first
        live send rides a free seat with a witness watching
        (attack_witnessed). Object ids come from the
        (5, 1) stream (object_stream_snapshot); a target
        the seat never streamed (the R6 oak gibberlings)
        needs its oid from a DM-side inspect first."""
        _session_target_oid("object_id", object_id)
        self._check_in_world("attack an object")
        return self._queue_in_world(
            "attack an object", build_input_attack(object_id))

    def attack_witnessed(self, object_id: int,
                         timeout: float = 6.0) -> dict:
        """Attack and watch for the queue witness (#361).

        Validation (finite timeout, target oid) runs BEFORE
        any send. The baseline is the object-update seq at
        queue time, not wall clock: pre-queue traffic naming
        the target never witnesses, and elapsed/deadline run
        on the monotonic clock.

        Evidence strength is named, because the attack
        action shape is still undecoded: witnessed=True
        only for a mask-0x40 record whose DECODED action
        target names the target and whose actor is the
        known own oid. A census-fallback match (any aligned
        dword masking to the target), an unknown-mask-bit
        record, or a decoded match while the own oid is
        unknown is weak evidence - reported in
        weak_witnesses, never witnessed=True. A record by a
        different known actor is not evidence at all.

        No witness is NOT proof of failure: acceptance is
        server-side, the record is only broadcast for
        actions the stream carries, and a target outside
        the seat's stream may queue silently. The combat
        witness proper is (18, x) combat-chat traffic +
        the target's HP in the stream / server log."""
        timeout = _witness_timeout(timeout)
        packed = _session_target_oid("object_id", object_id)
        target = packed & 0x7FFFFFFF
        lock = getattr(self, "_attack_witness_lock", None)
        if lock is None:
            lock = self._attack_witness_lock = threading.Lock()
        with lock:
            return self._attack_witnessed_locked(
                object_id, target, timeout)

    def _attack_witnessed_locked(self, object_id, target,
                                 timeout):
        self._check_in_world("attack an object")
        own = self._own_object_id()
        with self._state_lock:
            # Stamp direct-appended events so only arrivals
            # after this baseline read as fresh.
            for e in list(self.object_update_events):
                if isinstance(e, dict) and "seq" not in e:
                    self._object_update_seq = getattr(
                        self, "_object_update_seq", 0) + 1
                    e["seq"] = self._object_update_seq
            baseline = getattr(self, "_object_update_seq", 0)
            generation = getattr(
                self, "_witness_generation", 0)
            events_id = id(self.object_update_events)
        receipt = self.attack(object_id)
        t0 = time.monotonic()
        deadline = t0 + timeout
        weak = []
        weak_seqs = set()
        while True:
            with self._state_lock:
                reset = generation != getattr(
                    self, "_witness_generation", 0) \
                    or id(self.object_update_events) \
                    != events_id
                events = [e for e in
                          list(self.object_update_events)
                          if isinstance(e, dict)
                          and e.get("seq", baseline + 1)
                          > baseline]
            if reset:
                return {"witnessed": False, "witness": None,
                        "evidence_strength": "none",
                        "weak_witnesses": weak,
                        "reset": True, "receipt": receipt,
                        "elapsed_s": round(
                            time.monotonic() - t0, 3)}
            for e in events:
                # Malformed event fields never crash the
                # witness after the verb queued (#688): a
                # non-int mask reads as no action group, a
                # non-int decoded target is not a decoded
                # match, and a non-sequence census is empty.
                mask = e.get("mask")
                if isinstance(mask, bool) \
                        or not isinstance(mask, int):
                    mask = 0
                decoded = e.get("action_target_id")
                if isinstance(decoded, bool) \
                        or not isinstance(decoded, int):
                    decoded = None
                actor = e.get("object_id")
                if own is not None and actor != own:
                    continue
                if decoded is not None:
                    if decoded != target:
                        continue
                    if mask & 0x40 and own is not None:
                        return {
                            "witnessed": True,
                            "evidence_strength": "decoded",
                            "witness": {
                                "actor_oid": actor,
                                "mask": mask,
                                "evidence":
                                    "decoded_action_target",
                                "age_s": (
                                    round(time.time()
                                          - e["received_at"], 1)
                                    if isinstance(
                                        e.get("received_at"),
                                        (int, float))
                                    and not isinstance(
                                        e.get("received_at"),
                                        bool)
                                    else None),
                                "header_hex":
                                    e.get("header_hex"),
                                "raw_hex": e.get("raw_hex")},
                            "weak_witnesses": weak,
                            "receipt": receipt,
                            "elapsed_s": round(
                                time.monotonic() - t0, 3)}
                    evidence = (
                        "decoded target but own oid unknown, "
                        "actor unbound" if own is None else
                        "decoded target without mask 0x40 "
                        "action group")
                elif isinstance(e.get("oids"),
                                (list, tuple, set, frozenset)) \
                        and target in e["oids"]:
                    evidence = (
                        "census fallback under mask 0x40, "
                        "action group undecoded"
                        if mask & 0x40 else
                        "unknown mask bit, census only, "
                        "no 0x40 action group")
                    if own is None:
                        evidence += "; own oid unknown"
                else:
                    continue
                seq = e.get("seq")
                if seq not in weak_seqs:
                    weak_seqs.add(seq)
                    weak.append({
                        "actor_oid": actor, "mask": mask,
                        "evidence": evidence,
                        "header_hex": e.get("header_hex"),
                        "raw_hex": e.get("raw_hex")})
            if time.monotonic() >= deadline:
                return {
                    "witnessed": False, "witness": None,
                    "evidence_strength":
                        "weak" if weak else "none",
                    "weak_witnesses": weak,
                    "receipt": receipt,
                    "elapsed_s": round(
                        time.monotonic() - t0, 3)}
            time.sleep(0.05)

    #: Witness rings are bounded (#357); seq marks make
    #: eviction safe for in-flight witnesses.
    WITNESS_RING_CAP = 1000

    def _next_seq(self, attr):
        value = getattr(self, attr, 0) + 1
        setattr(self, attr, value)
        return value

    def _stamp_pending(self, events, attr):
        # Direct-appended events (rigs/tests) carry no seq;
        # stamp everything present at mark time so only
        # arrivals after the mark read as fresh.
        for e in list(events):
            if isinstance(e, dict) and "seq" not in e:
                e["seq"] = self._next_seq(attr)

    def _event_mark(self, events, attr):
        self._stamp_pending(events, attr)
        return (getattr(self, attr, 0),
                getattr(self, "_witness_generation", 0),
                id(events))

    def _fresh_events(self, events, mark):
        """(post-mark events, reset?) - reset when the ring
        was replaced or the generation bumped mid-witness."""
        seq, generation, events_id = mark
        if generation != getattr(
                self, "_witness_generation", 0) \
                or id(events) != events_id:
            return [], True
        return [e for e in list(events)
                if isinstance(e, dict)
                and e.get("seq", seq + 1) > seq], False

    def _trim_ring(self, events):
        excess = len(events) - self.WITNESS_RING_CAP
        if excess > 0:
            del events[:excess]

    def examine(self, object_id: int):
        """Examine a world object (wire (6, 5); INTERACT.md).
        The reply is immediate: an ExamineGui frame on major
        0x1B with a per-type minor, recorded in
        self.examine_replies (parse with
        protocol.parse_examine_reply). No action is queued
        and the creature does not walk. Object ids come
        from the (5, 1) stream (object_stream_snapshot)."""
        _session_target_oid("object_id", object_id)
        self._check_in_world("examine an object")
        return self._queue_in_world(
            "examine an object", build_input_examine(object_id))

    def examine_witnessed(self, object_id: int,
                          timeout: float = 4.0,
                          previous_reply=_BASELINE_UNSET) -> dict:
        """Examine an object and wait for its ExamineGui
        reply (major 0x1B) (#361).

        Timeout and target oid validate BEFORE any send.
        Calls serialize: the reply carries no per-call
        correlation beyond the target oid, so concurrent
        calls would both claim one reply. The baseline is
        a seq mark plus generation taken under the state
        lock (bounded ring, #357); a reconnect mid-wait
        reads reset=True, never a silent replied=False.

        previous_reply binds the identify baseline: omit
        it for the latest earlier same-target reply (its
        age/seq/generation ride the result, so a stale or
        prior-incarnation baseline is visible), pass a
        parsed reply dict to bind that exact baseline, or
        None for no baseline. The strings diff is a
        multiset diff plus a reorder flag: a duplicated,
        dropped-duplicate, or reordered panel string flips
        strings_changed (the #105 lore witness).

        A reply matches when its target oid equals the
        requested id modulo the wire high bit. No reply in
        the window is replied=False - not proof the send
        failed (the frame queues on the hold loop), but
        examine replies are immediate when they come."""
        timeout = _witness_timeout(timeout)
        packed = _session_target_oid("object_id", object_id)
        if previous_reply is not _BASELINE_UNSET \
                and previous_reply is not None:
            # A parsed reply always carries strings as
            # (offset, text) pairs; a malformed baseline
            # refuses BEFORE any send instead of crashing
            # the diff after the frame queued (#688).
            strings = previous_reply.get("strings") \
                if isinstance(previous_reply, dict) else None
            if not isinstance(strings, (list, tuple)) \
                    or any(
                        not isinstance(pair, (list, tuple))
                        or len(pair) != 2
                        or isinstance(pair[0], bool)
                        or not isinstance(pair[0], int)
                        or pair[0] < 0
                        or not isinstance(pair[1], str)
                        for pair in strings):
                raise SessionError(
                    "previous_reply must be a parsed reply "
                    "dict or None, got "
                    f"{previous_reply!r}")
        lock = getattr(self, "_examine_witness_lock", None)
        if lock is None:
            lock = self._examine_witness_lock = threading.Lock()
        with lock:
            return self._examine_witnessed_locked(
                object_id, packed & 0x7FFFFFFF, timeout,
                previous_reply)

    def _examine_witnessed_locked(self, object_id, want,
                                  timeout, previous_reply):
        self._check_in_world("examine an object")
        now = time.time()
        with self._state_lock:
            mark = self._event_mark(
                self.examine_replies, "_examine_seq")
            history = list(self.examine_replies)
            generation = getattr(
                self, "_witness_generation", 0)
        previous = None
        previous_age_s = None
        previous_seq = None
        previous_generation = None
        if previous_reply is _BASELINE_UNSET:
            for rec in reversed(history):
                payload = _examine_record_payload(rec)
                if payload is None:
                    continue
                parsed = parse_examine_reply(payload)
                if parsed is not None and parsed.get(
                        "target_oid", 0) & 0x7FFFFFFF == want:
                    previous = parsed
                    at = rec.get("at")
                    if isinstance(at, (int, float)) \
                            and not isinstance(at, bool):
                        previous_age_s = round(now - at, 1)
                    previous_seq = rec.get("seq")
                    previous_generation = rec.get(
                        "generation", generation)
                    break
        elif previous_reply is not None:
            previous = previous_reply
        receipt = self.examine(object_id)
        t0 = time.monotonic()
        deadline = t0 + timeout

        def result(replied, reply, seen, changed, added,
                   removed, reordered=False, reset=False):
            return {
                "replied": replied, "reply": reply,
                "elapsed_s": round(
                    time.monotonic() - t0, 3),
                "seen": seen, "reset": reset,
                "receipt": receipt,
                "previous_reply": previous,
                "previous_age_s": previous_age_s,
                "previous_seq": previous_seq,
                "previous_generation": previous_generation,
                "generation": generation,
                "strings_changed": changed,
                "strings_reordered": reordered,
                "strings_added": added,
                "strings_removed": removed}

        while True:
            with self._state_lock:
                fresh, reset = self._fresh_events(
                    self.examine_replies, mark)
            if reset:
                return result(False, None, 0, None, [], [],
                              reset=True)
            for index, rec in enumerate(fresh):
                payload = _examine_record_payload(rec)
                if payload is None:
                    continue
                parsed = parse_examine_reply(payload)
                if parsed is None:
                    continue
                if parsed.get("target_oid", 0) \
                        & 0x7FFFFFFF == want:
                    new_strings = [t for _o, t in
                                   parsed.get("strings", [])]
                    if previous is None:
                        return result(
                            True, parsed, index + 1, None,
                            [], [])
                    old_strings = [
                        t for _o, t in
                        previous.get("strings", [])]
                    added = list(
                        (Counter(new_strings)
                         - Counter(old_strings)).elements())
                    removed = list(
                        (Counter(old_strings)
                         - Counter(new_strings)).elements())
                    reordered = not added and not removed \
                        and new_strings != old_strings
                    return result(
                        True, parsed, index + 1,
                        bool(added or removed or reordered),
                        added, removed, reordered)
            if time.monotonic() >= deadline:
                return result(False, None, len(fresh), None,
                              [], [])
            time.sleep(0.05)

    #: Kinds that arrive on their own cadence in-world and
    #: never mean a conversation opened: the object stream,
    #: the periodic (54, 2) tick, and the ambient (22, 0)
    #: creature traffic the Celie probe recorded (07da12c).
    DIALOG_BASELINE_KINDS = frozenset({(5, 1), (54, 2), (22, 0)})

    @staticmethod
    def _validate_dialog_timeout(timeout) -> float:
        """Finite, non-negative, capped dialog-watch
        timeout (#349): NaN/inf parked the watch
        forever, a string raised after the verb had
        already queued, and a negative timeout still
        fired the verb. Validated before any send."""
        if isinstance(timeout, bool) \
                or not isinstance(timeout, (int, float)):
            raise ValueError(
                "timeout must be a finite number of "
                "seconds >= 0 and <= 60")
        timeout = float(timeout)
        if timeout < 0 or timeout > 60 \
                or timeout != timeout \
                or timeout == float("inf"):
            raise ValueError(
                "timeout must be a finite number of "
                "seconds >= 0 and <= 60")
        return timeout

    @staticmethod
    def _dialog_oid_mask(oid):
        """Canonical oid for dialog identity binding:
        the wire forms carry the high bit (target
        0x80004dd3, player 0xfffffff5) while callers
        and the roster carry the masked form."""
        if isinstance(oid, bool) \
                or not isinstance(oid, int):
            return None
        return oid & 0x7FFFFFFF

    @staticmethod
    def _parse_dialog_frame(major: int, minor: int,
                            body: bytes):
        """Parsed view of a dialog-family frame body via
        Saskia's canonical parsers (passes 19-23, pulled
        2026-12-08): (20,1) entry text plus its header
        target/player oids, (20,2) reply list with
        full-RepliesList slot indices plus the header
        player oid, (9,12) reply-accepted echo. None
        for other kinds; malformed bodies raise, and
        the watch records them as parse_error (#349)."""
        if (major, minor) not in ((20, 1), (20, 2),
                                  (9, 12)):
            return None
        if not isinstance(body, (bytes, bytearray,
                                 memoryview)):
            raise TypeError(
                "dialog frame body is not bytes: "
                f"{type(body).__name__}")
        body = bytes(body)
        if (major, minor) == (20, 1):
            if len(body) < 17:
                raise ValueError(
                    "dialog entry frame too short: "
                    f"{len(body)} bytes")
            target, target2, player = \
                struct.unpack_from("<III", body, 0)
            if target != target2:
                raise ValueError(
                    "dialog entry header target oids "
                    "differ")
            (ln,) = struct.unpack_from("<I", body, 12)
            if 16 + ln + 1 > len(body):
                raise ValueError(
                    "dialog entry text truncated: len "
                    f"field {ln}, body {len(body)}")
            return {"entry_text":
                    parse_dialog_entry_frame(body),
                    "target_oid": target,
                    "player_oid": player}
        if (major, minor) == (20, 2):
            entry_index, replies, gated, tail = \
                parse_dialog_replies_frame(body)
            (player,) = struct.unpack_from(
                "<I", body, 4)
            return {"entry_index": entry_index,
                    "player_oid": player,
                    "replies": [
                        {"slot_index": idx, "text": txt}
                        for idx, txt in replies],
                    "gated": len(gated),
                    "gated_replies": [
                        {"slot_index": idx, "text": txt}
                        for idx, txt in gated],
                    "tail_byte": tail}
        speaker, text, resref, target, tail = \
            parse_dialog_reply_echo_frame(body)
        return {"speaker_oid": speaker, "text": text,
                "resref_hex": resref.hex(),
                "target_oid": target,
                "tail_byte": tail}

    def _dialog_watch(self, t0: float, timeout: float,
                      accept_reply_echo: bool = False,
                      baseline_events=(),
                      target_oid=None,
                      own_oid=None) -> dict:
        """Watch the census from the send mark for a
        bound, parsed dialog witness (#349).

        Only a successfully parsed (20,1)+(20,2) pair
        counts as opened/advanced: unknown minors and
        parse_error frames are reported, never counted,
        and a lone entry or replies frame is partial,
        not complete. Identity is bound where the wire
        carries it: the entry header target must match
        target_oid, the replies header player must
        match the entry player, and the (9,12) echo
        target must match target_oid with its speaker
        matching own_oid when that is known; unbound
        frames are named (bound=False) and never count.
        Events already in the census at the send mark
        (baseline_events) or stamped before t0 never
        count. With accept_reply_echo, a bound parsed
        (9,12) echo alone also counts (an exit reply
        can close the conversation with no pair after
        it). The scan is incremental: each event is
        processed once, stored frames are capped with
        an explicit truncated count, and kinds /
        frame_kinds / baseline_kinds describe the same
        window at three labelled scopes. After the
        completing witness frame, a short grace window
        from that frame timestamp collects paired
        traffic before returning; a partial witness
        waits the full timeout for its pair. Summary
        entry_text/replies come from one matched pair,
        never independent last-wins scans."""
        timeout = self._validate_dialog_timeout(timeout)
        deadline = t0 + timeout
        want_target = self._dialog_oid_mask(target_oid)
        want_own = self._dialog_oid_mask(own_oid)
        # Hold references so a recycled id() from an
        # evicted census event cannot alias a fresh one.
        processed = {id(e): e for e in baseline_events}
        frames = []
        kinds = {}
        frame_kinds = {}
        baseline_kinds = {}
        truncated_frames = 0
        unbound_count = 0
        pending_entry = None
        pending_replies = None
        complete_pair = None
        bound_echo = None
        witness_at = None
        max_frames = 128
        max_body = 4096
        while True:
            for e in list(self.message_events):
                if id(e) in processed:
                    continue
                processed[id(e)] = e
                if not isinstance(e, dict):
                    continue
                major = e.get("major")
                minor = e.get("minor")
                at = e.get("at")
                if isinstance(at, bool) \
                        or not isinstance(at, (int, float)) \
                        or at != at:
                    at = time.time()
                if at < t0:
                    continue
                key = f"{major},{minor}"
                kinds[key] = kinds.get(key, 0) + 1
                if (major, minor) \
                        in self.DIALOG_BASELINE_KINDS:
                    baseline_kinds[key] = \
                        baseline_kinds.get(key, 0) + 1
                    continue
                frame_kinds[key] = \
                    frame_kinds.get(key, 0) + 1
                body = e.get("body")
                frame = {"major": major, "minor": minor,
                         "at_s": round(at - t0, 2)}
                if isinstance(body, (bytes, bytearray,
                                     memoryview)):
                    raw = bytes(body)
                    frame["body_hex"] = \
                        raw[:max_body].hex()
                    frame["body_bytes"] = len(raw)
                    if len(raw) > max_body:
                        frame["body_truncated"] = True
                else:
                    frame["body_hex"] = ""
                    frame["body_bytes"] = None
                parsed = None
                try:
                    parsed = self._parse_dialog_frame(
                        major, minor, body)
                except (ValueError, struct.error,
                        TypeError, AttributeError,
                        IndexError, OverflowError) as exc:
                    frame["parse_error"] = (
                        f"{type(exc).__name__}: {exc}")
                if parsed is not None:
                    frame["parsed"] = parsed
                # Identity binding (#349).
                if parsed is not None \
                        and (major, minor) == (20, 1):
                    bound = (
                        want_target is not None
                        and self._dialog_oid_mask(
                            parsed.get("target_oid"))
                        == want_target
                        and (want_own is None
                             or self._dialog_oid_mask(
                                 parsed.get("player_oid"))
                             == want_own))
                    frame["bound"] = bound
                    if bound:
                        if pending_replies is not None \
                                and self._dialog_oid_mask(
                                    pending_replies[1].get(
                                        "player_oid")) \
                                == self._dialog_oid_mask(
                                    parsed.get("player_oid")):
                            complete_pair = (
                                parsed, pending_replies[1])
                            pending_replies = None
                            if witness_at is None:
                                witness_at = at
                        else:
                            pending_entry = (at, parsed)
                    else:
                        unbound_count += 1
                elif parsed is not None \
                        and (major, minor) == (20, 2):
                    player = self._dialog_oid_mask(
                        parsed.get("player_oid"))
                    bound = (
                        pending_entry is not None
                        and player == self._dialog_oid_mask(
                            pending_entry[1].get(
                                "player_oid"))) or (
                        pending_entry is None
                        and want_own is not None
                        and player == want_own)
                    frame["bound"] = bound
                    if bound and pending_entry is not None:
                        complete_pair = (
                            pending_entry[1], parsed)
                        pending_entry = None
                        if witness_at is None:
                            witness_at = at
                    elif bound:
                        pending_replies = (at, parsed)
                    else:
                        # A replies frame carries no target
                        # oid; without a bound entry (or a
                        # known own oid) it cannot bind
                        # yet, but it may pair with a
                        # bound entry arriving next.
                        if want_own is None \
                                and pending_entry is None:
                            pending_replies = (at, parsed)
                            frame["bound"] = None
                        else:
                            unbound_count += 1
                elif parsed is not None \
                        and (major, minor) == (9, 12):
                    bound = (
                        want_target is not None
                        and self._dialog_oid_mask(
                            parsed.get("target_oid"))
                        == want_target
                        and (want_own is None
                             or self._dialog_oid_mask(
                                 parsed.get("speaker_oid"))
                             == want_own))
                    frame["bound"] = bound
                    if bound:
                        if bound_echo is None:
                            bound_echo = parsed
                        if accept_reply_echo \
                                and witness_at is None:
                            witness_at = at
                    else:
                        unbound_count += 1
                if len(frames) < max_frames:
                    frames.append(frame)
                else:
                    truncated_frames += 1
            dialog_seen = complete_pair is not None
            echo_seen = bound_echo is not None
            seen = dialog_seen or (
                accept_reply_echo and echo_seen)
            partial = pending_entry is not None \
                or pending_replies is not None
            now = time.time()
            grace_until = None
            if seen and witness_at is not None:
                grace_until = min(
                    deadline, witness_at + 0.75)
            if (grace_until is not None
                    and now >= grace_until) \
                    or now >= deadline:
                if complete_pair is not None:
                    entry_text = \
                        complete_pair[0].get("entry_text")
                    replies = \
                        complete_pair[1].get("replies")
                elif pending_entry is not None:
                    entry_text = \
                        pending_entry[1].get("entry_text")
                    replies = None
                elif pending_replies is not None:
                    entry_text = None
                    replies = \
                        pending_replies[1].get("replies")
                else:
                    entry_text = None
                    replies = None
                return {"seen": seen,
                        "dialog_seen": dialog_seen,
                        "echo_seen": echo_seen,
                        "partial": partial,
                        "entry_text": entry_text,
                        "replies": replies,
                        "echo": bound_echo,
                        "unbound_count": unbound_count,
                        "frames": frames,
                        "truncated_frames":
                            truncated_frames,
                        "kinds": kinds,
                        "frame_kinds": frame_kinds,
                        "baseline_kinds": baseline_kinds,
                        "elapsed_s": round(now - t0, 2)}
            time.sleep(0.05)

    def dialog(self, object_id: int):
        """Start a conversation (wire (6, 0x08); INTERACT.md
        pass 15). Dialog is the creature-talk verb: Use on
        a creature completes silently server-side (the
        AIActionUseObject DELAYSET branch) and never opens
        its conversation - proven live on Celie 2026-12-08
        (opened 0.06 s after the send). Object ids come
        from the (5, 1) stream or a bridge inspect."""
        self._check_in_world("start a dialog")
        self._raw_queue.put(build_input_dialog(object_id))

    def dialog_witnessed(self, object_id: int,
                         timeout: float = 6.0) -> dict:
        """Send Dialog and watch for the conversation to
        open: a bound, parsed (20,1) entry + (20,2)
        replies pair (pinned live 2026-12-08; witness
        hardening #349). Returns {"opened", "partial",
        "entry_text", "replies", "frames", "kinds",
        "frame_kinds", "baseline_kinds",
        "unbound_count", "truncated_frames",
        "elapsed_s"}. opened=False is an honest
        no-open in the window, not proof the send
        failed; partial=True names a lone bound entry
        or replies frame that never paired."""
        timeout = self._validate_dialog_timeout(timeout)
        baseline_events = tuple(self.message_events)
        own_oid = self._own_object_id()
        t0 = time.time()
        self.dialog(object_id)
        res = self._dialog_watch(
            t0, timeout, baseline_events=baseline_events,
            target_oid=object_id, own_oid=own_oid)
        return {"opened": res["seen"],
                "partial": res["partial"],
                "entry_text": res["entry_text"],
                "replies": res["replies"],
                "frames": res["frames"],
                "kinds": res["kinds"],
                "frame_kinds": res["frame_kinds"],
                "baseline_kinds": res["baseline_kinds"],
                "unbound_count": res["unbound_count"],
                "truncated_frames":
                    res["truncated_frames"],
                "elapsed_s": res["elapsed_s"]}

    def dialog_reply(self, object_id: int,
                     reply_index: int, entry_index: int):
        """Select a dialog reply (wire (20, 3); passes
        17-18). reply_index is the reply's index in the
        entry's FULL RepliesList, not its visible
        position - visible positions land one slot early
        wherever a gated reply precedes. The (20,2)
        frame carries the full index itself: its
        per-reply x IS the reply's own slot index
        (pinned 2026-12-08), so read it straight from
        the frame; the .dlg is only a cross-check.
        entry_index is the
        entry the reply belongs to."""
        self._check_in_world("select a dialog reply")
        self._raw_queue.put(build_dialog_reply(
            object_id, reply_index, entry_index))

    def dialog_reply_witnessed(self, object_id: int,
                               reply_index: int,
                               entry_index: int,
                               timeout: float = 6.0) -> dict:
        """Send a reply selection and watch for the
        conversation to advance: a bound, parsed
        (20,1) + (20,2) pair, or a bound parsed (9,12)
        reply-accepted echo alone (an exit reply can
        close the conversation with no pair after it;
        witness hardening #349). Returns {"advanced",
        "echo_witnessed", "partial", "echo",
        "entry_text", "replies", "frames", "kinds",
        "frame_kinds", "baseline_kinds",
        "unbound_count", "truncated_frames",
        "elapsed_s"}. advanced=False is an honest
        no-advance in the window - check the
        full-RepliesList index and entry first; a wrong
        visible-position index advances to the WRONG
        entry rather than failing, so read the frames."""
        timeout = self._validate_dialog_timeout(timeout)
        baseline_events = tuple(self.message_events)
        own_oid = self._own_object_id()
        t0 = time.time()
        self.dialog_reply(object_id, reply_index,
                          entry_index)
        res = self._dialog_watch(
            t0, timeout, accept_reply_echo=True,
            baseline_events=baseline_events,
            target_oid=object_id, own_oid=own_oid)
        return {"advanced": res["seen"],
                "echo_witnessed": res["echo_seen"],
                "partial": res["partial"],
                "echo": res["echo"],
                "entry_text": res["entry_text"],
                "replies": res["replies"],
                "frames": res["frames"],
                "kinds": res["kinds"],
                "frame_kinds": res["frame_kinds"],
                "baseline_kinds": res["baseline_kinds"],
                "unbound_count": res["unbound_count"],
                "truncated_frames":
                    res["truncated_frames"],
                "elapsed_s": res["elapsed_s"]}

    def use_object(self, object_id: int,
                   bit_byte: int = USE_FORM_LEFT_CLICK):
        """Use a world object (wire (6, 0x0B); INTERACT.md).
        The server queues AddUseObjectAction: the creature
        walks to the object and fires its used/open
        behaviour (placeable OnUsed, door open - NOT
        creature conversations; that is dialog(),
        pass 15). bit_byte is the fragment byte carrying
        the two ReadBOOLs (close_inventory, then
        left_click); the default USE_FORM_LEFT_CLICK
        (0xA8) is the plain GUI left-click. There is no
        direct reply frame; witness the effect (dialog
        frames, the object stream, the location record)."""
        self._check_in_world("use an object")
        self._raw_queue.put(
            build_input_use_object(object_id, bit_byte))

    def use_object_witnessed(self, object_id: int,
                             bit_byte: int = USE_FORM_LEFT_CLICK,
                             timeout: float = 4.0) -> dict:
        """Use a world object and watch for the queue
        witness (INTERACT.md pass 3): an accepted
        (6, 0x0B) draws a (5, 1) UpdateObject for the
        acting creature, mask 0x42, whose 0x40 group
        embeds the target's oid. Returns {"witnessed":
        bool, "witness": {"actor_oid", "mask", "age_s"}
        or None, "elapsed_s", "bit_byte"}.

        bit_byte is restricted to the three named forms
        - USE_FORM_LEFT_CLICK 0xA8 (the default),
        USE_FORM_RADIAL 0xA0, USE_FORM_CLOSE_INVENTORY
        0xB0. The both-BOOLs form 0xB8 is well-formed
        under the fragment model but unprobed, and the
        pre-fragment bytes (0x00 / 0x40 / 0x80 / 0xC0)
        are refused outright: they read both-BOOLs-false
        or bail on underflow (#11), so no caller of this
        method can produce them.

        No witness is NOT proof of failure: queue
        acceptance is server-side, and the action-state
        record is only broadcast for actions the stream
        carries - a use that queues against an object
        the stream does not track may land silently.
        Witness the effect instead (the object's
        behaviour, dialog frames, the location record)."""
        if bit_byte not in (USE_FORM_RADIAL,
                            USE_FORM_LEFT_CLICK,
                            USE_FORM_CLOSE_INVENTORY):
            raise ValueError(
                f"bit_byte 0x{bit_byte & 0xFF:02x} is not a "
                "named use form (0xa0 radial / 0xa8 "
                "left_click / 0xb0 close_inventory); the "
                "pre-fragment bytes read both-BOOLs-false "
                "or bail on underflow - see #11")
        self._check_in_world("use an object")
        own = self._own_object_id()
        target = object_id & 0x7FFFFFFF
        t0 = time.time()
        self.use_object(object_id, bit_byte)
        deadline = t0 + max(0.0, timeout)
        while True:
            with self._state_lock:
                events = [e for e in self.object_update_events
                          if e["received_at"] >= t0]
            for e in events:
                if _event_names_target(e, target) \
                        and (own is None
                             or e["object_id"] == own):
                    return {
                        "witnessed": True,
                        "witness": {
                            "actor_oid": e["object_id"],
                            "mask": e["mask"],
                            "age_s": round(
                                time.time()
                                - e["received_at"], 1),
                            "header_hex":
                                e.get("header_hex"),
                            "raw_hex":
                                e.get("raw_hex")},
                        "elapsed_s": round(
                            time.time() - t0, 1),
                        "bit_byte": bit_byte}
            if time.time() >= deadline:
                return {"witnessed": False, "witness": None,
                        "elapsed_s": round(
                            time.time() - t0, 1),
                        "bit_byte": bit_byte}
            time.sleep(0.1)

    def change_door_state(self, object_id: int, animation: int):
        """Drive a door's state directly (wire (6, 3);
        INTERACT.md): OBJECTID + WORD animation selector.
        WORD 21 queues AddOpenDoorAction, any other value
        queues AddCloseDoorAction (live-proven 2026-12-11).
        Use neither opens nor closes a door, so this verb
        is the door path."""
        self._check_in_world("change a door state")
        self._raw_queue.put(
            build_input_change_door_state(object_id, animation))

    # ------------------------------------------ missing-verbs tail
    # Lane 4 (2026-12-15): lock/unlock, toggle mode
    # (stealth/detect/combat modes/counterspell), use
    # skill (search/taunt/pickpocket/traps/open lock),
    # use feat (knockdown/disarm). Wire forms pinned from
    # the spike binary dispatcher (protocol.py note);
    # live witness per verb is recorded in INTERACT.md.

    def _queue_witnessed(self, send, object_id,
                         timeout=6.0) -> dict:
        """Send via `send()` and watch for the queue
        witness attack_witnessed reads: a (5, 1)
        UpdateObject for the acting creature naming the
        target. Shared by the tail verbs; no witness is
        not proof of failure (server-side acceptance,
        stream blind spots, instant modes that queue no
        action at all)."""
        own = self._own_object_id()
        target = object_id & 0x7FFFFFFF
        t0 = time.time()
        send()
        deadline = t0 + max(0.0, timeout)
        while True:
            with self._state_lock:
                events = [e for e in self.object_update_events
                          if e["received_at"] >= t0]
            for e in events:
                if _event_names_target(e, target) \
                        and (own is None
                             or e["object_id"] == own):
                    return {
                        "witnessed": True,
                        "witness": {
                            "actor_oid": e["object_id"],
                            "mask": e["mask"],
                            "age_s": round(
                                time.time()
                                - e["received_at"], 1),
                            "header_hex":
                                e.get("header_hex"),
                            "raw_hex":
                                e.get("raw_hex")},
                        "elapsed_s": round(
                            time.time() - t0, 1)}
            if time.time() >= deadline:
                return {"witnessed": False, "witness": None,
                        "elapsed_s": round(
                            time.time() - t0, 1)}
            time.sleep(0.1)

    def _effect_witnessed(self, send, object_id,
                          timeout=6.0) -> dict:
        """Send via `send()` and bracket the FULL effect
        window (#282 knockdown/disarm + taunt desk pin).

        _queue_witnessed returns on the first (5, 1)
        action record naming the target -- queueing,
        before the combat round resolves -- so the
        effect traffic the census flip needs (feedback,
        (18, x) combat minors, target prone/weapon-drop
        entry change, a disarmed weapon appearing in
        the stream) landed after the result and was
        unattributable, and a refusal feedback (taunt
        id 0 live, INTERACT.md lane-4) read the same as
        silence. This waits the whole timeout (the
        effect window; default 6 s is one combat round)
        and returns the queue witness plus the bracket:
        target entry before/records/after, appeared/
        disappeared oids, new server texts with parsed
        feedback ids, new chat, the major-18 census
        delta, and Delete totals. Effect fields are
        evidence to read, not a verdict: a target-entry
        change alone does not prove prone, and feedback
        id 0 alone does not prove taunt success -- the
        flip bars are in
        docs/hostile-feat-skill-witness.md. A target
        absent from the stream at baseline carries an
        explicit witness_limit."""
        own = self._own_object_id()
        target = object_id & 0x7FFFFFFF

        def snapshot():
            with self._state_lock:
                entry = None
                for cand in (object_id, target,
                             target | 0x80000000):
                    entry = self.object_stream.get(cand)
                    if entry is not None:
                        break
                return {
                    "entry": self._entry_witness_summary(
                        entry),
                    "updates": (entry.get("updates")
                                if entry else None),
                    "oids": set(self.object_stream),
                    "texts_total":
                        self.server_messages_total,
                    "chat_seq": self._chat_seq,
                    "major18_total": self.major18_total,
                    "major18_by_minor":
                        dict(self.major18_by_minor),
                    "deletes_total":
                        self.object_stream_deletes_total}

        base = snapshot()
        target_known = base["entry"] is not None
        witness_limit = None
        if not target_known:
            witness_limit = (
                "target entry absent from the (5, 1) "
                "stream at baseline; only its appearance "
                "in the window can witness a target-state "
                "change, so a flat entry read does not "
                "distinguish refusal from an unwatched "
                "target")
        t0 = time.time()
        send()
        deadline = t0 + max(0.0, timeout)
        witness = None
        records = []
        last_updates = base["updates"]
        while True:
            snap = snapshot()
            if snap["entry"] is not None \
                    and snap["updates"] != last_updates:
                records.append(snap["entry"])
                last_updates = snap["updates"]
            if witness is None:
                with self._state_lock:
                    events = [
                        e for e in self.object_update_events
                        if e["received_at"] >= t0]
                for e in events:
                    if _event_names_target(e, target) \
                            and (own is None
                                 or e["object_id"] == own):
                        witness = {
                            "actor_oid": e["object_id"],
                            "mask": e["mask"],
                            "age_s": round(
                                time.time()
                                - e["received_at"], 1),
                            "header_hex":
                                e.get("header_hex"),
                            "raw_hex": e.get("raw_hex")}
                        break
            if time.time() >= deadline:
                break
            time.sleep(0.05)
        end = snapshot()
        with self._state_lock:
            texts = [dict(e) for e in self.server_messages
                     if e.get("seq", 0)
                     > base["texts_total"]]
            chats = [dict(e) for e in self.chat_log
                     if e.get("seq", 0) > base["chat_seq"]]
            chats += [dict(e) for e in self.bark_log
                      if e.get("seq", 0)
                      > base["chat_seq"]]
        texts_new = []
        for e in texts:
            item = {"seq": e.get("seq"),
                    "text": e.get("text"),
                    "feedback_id": None,
                    "feedback_name": None}
            raw = e.get("raw")
            if raw:
                try:
                    fb = parse_feedback_message(
                        bytes.fromhex(raw)[7:])
                except Exception:
                    fb = None
                if fb is not None:
                    item["feedback_id"] = fb["id"]
                    item["feedback_name"] = fb.get("name")
                    if fb.get("text"):
                        item["text"] = fb["text"]
            texts_new.append(item)
        chats.sort(key=lambda e: e.get("seq", 0))
        chat_new = [{
            "seq": e.get("seq"),
            "channel": e.get("channel"),
            "speaker_id": e.get("speaker_id"),
            "speaker_name": e.get("speaker_name"),
            "text": e.get("text")} for e in chats]
        major18_new = {}
        for minor, n in sorted(
                end["major18_by_minor"].items()):
            delta = n - base["major18_by_minor"].get(
                minor, 0)
            if delta:
                major18_new[f"0x{minor:02x}"] = delta
        target_delta = None
        if base["updates"] is not None \
                and end["updates"] is not None:
            target_delta = end["updates"] - base["updates"]
        return {
            "witnessed": witness is not None,
            "witness": witness,
            "elapsed_s": round(time.time() - t0, 1),
            "effect_window_s": timeout,
            "target_entry_known": target_known,
            "witness_limit": witness_limit,
            "target_entry_before": base["entry"],
            "target_entry_after": end["entry"],
            "target_entry_records": records,
            "target_entry_records_truncated": bool(
                target_delta is not None
                and target_delta > len(records)),
            "appeared_object_ids": sorted(
                end["oids"] - base["oids"]),
            "disappeared_object_ids": sorted(
                base["oids"] - end["oids"]),
            "server_texts_before": base["texts_total"],
            "server_texts_after": end["texts_total"],
            "server_texts_new": texts_new,
            "chat_new": chat_new,
            "major18_before": base["major18_total"],
            "major18_after": end["major18_total"],
            "major18_by_minor_new": major18_new,
            "deletes_before": base["deletes_total"],
            "deletes_after": end["deletes_total"]}

    def unlock_object(self, object_id: int):
        """Unlock a door/placeable (wire (6, 0x0C)). The
        server queues AddUnlockObjectAction: walk to the
        object, key/Open-Lock per its lock settings. An
        already-unlocked or non-lockable target queues
        nothing, silently."""
        self._check_in_world("unlock an object")
        self._raw_queue.put(
            build_input_unlock_object(object_id))

    def unlock_object_witnessed(self, object_id: int,
                                timeout: float = 6.0) -> dict:
        self._check_in_world("unlock an object")
        return self._queue_witnessed(
            lambda: self.unlock_object(object_id),
            object_id, timeout)

    def lock_object(self, object_id: int):
        """Lock a door/placeable (wire (6, 0x0E)), the
        unlock twin: AddLockObjectAction, gated on the
        target being lockable and unlocked."""
        self._check_in_world("lock an object")
        self._raw_queue.put(
            build_input_lock_object(object_id))

    def lock_object_witnessed(self, object_id: int,
                              timeout: float = 6.0) -> dict:
        self._check_in_world("lock an object")
        return self._queue_witnessed(
            lambda: self.lock_object(object_id),
            object_id, timeout)

    def toggle_mode(self, mode: int, object_id: int = None):
        """Toggle an action mode (wire (6, 0x0A)): 0
        detect, 1 stealth, 2 parry, 3/4 power attack,
        5 counterspell (object_id = the caster to
        counter, required), 6 flurry, 7 rapid shot,
        8/9 expertise, 10 defensive cast, 11 dirty
        fighting. Instant server-side state flip, no
        queued action; witness is the mode effect (the
        stream/feedback), not a queue record."""
        self._check_in_world("toggle a mode")
        self._raw_queue.put(
            build_input_toggle_mode(mode, object_id))

    def toggle_mode_witnessed(self, mode: int,
                              object_id: int = None,
                              timeout: float = 6.0) -> dict:
        """Toggle a mode and watch for the acceptance
        witness the live legs actually showed (#129
        comment 7760225980, INTERACT.md lane-4 pass): an
        accepted toggle (detect/stealth/parry on+off)
        drew a (5, 1) object-stream update refreshing
        the toggling creature entry within ~1.5 s,
        while a feat-gated refusal (power_attack /
        expertise on a character without the feats)
        left the stream flat. There is no queue record
        and mode state itself is still unparsed, so
        this witness is acceptance-consistent, never
        mode-state or effect proof; the census flip
        still needs the mode effect (combat delta,
        perception change, detection) per
        docs/mode-toggle-witness.md.

        The watched entry is the toggle target: the
        own entry for a self toggle, the object_id
        entry for a targeted toggle (counterspell on
        another caster). Watching the own entry for a
        targeted toggle would misread both ways - own
        movement as acceptance, target acceptance as
        flat - so basis names which entry refreshed
        (own_entry / target_entry). When the target
        entry is absent from the stream at baseline,
        witness_limit says so explicitly: only its
        appearance/refresh in the window can witness,
        and a flat read then does not distinguish a
        refusal from an unwatched target. When no
        target oid is known at all (self toggle, own
        oid unknown), a stream delta is the weaker
        fallback and basis says stream_only. A bare
        stream delta with no watched-entry refresh is
        contamination, reported separately, never
        witnessed. A flat result is consistent with
        the silent feat/skill-gate refusal; it is not
        proof the send was dropped.

        timeout is seconds to watch; 0 checks once
        without waiting, capped at 60 (acceptance
        showed within ~1.5 s live; a finite-but-huge
        timeout would otherwise park this loop and
        the calling tool for its full span).
        Non-numeric, negative, bool, non-finite, or
        over-cap timeouts raise ValueError before
        anything is sent.

        The result also carries the mode-state diff
        surface (#281): entry_before / entry_after /
        entry_records (mask, candidate bytes, exact
        record per watched-entry state observed in the
        window), appeared/disappeared oids, and Delete
        / PlayerUpdate totals bracketing the send.
        Acceptance still is not mode-state proof; these
        fields are what a live on/off diff pins it from.

        target_updates_delta is a true window delta:
        against the baseline count when the entry was
        known at baseline, and appearance-anchored
        when it was not - 1 for the appearance itself
        plus refreshes after first sight, never the
        entry lifetime update total."""
        if isinstance(timeout, bool):
            raise ValueError(
                "timeout must be a number of seconds "
                ">= 0 and <= 60 (0 checks once without "
                "waiting)")
        try:
            timeout = float(timeout)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(
                "timeout must be a number of seconds "
                ">= 0 and <= 60 (0 checks once without "
                "waiting)")
        if timeout < 0 or timeout > 60 \
                or timeout != timeout \
                or timeout == float("inf"):
            raise ValueError(
                "timeout must be a finite number of "
                "seconds >= 0 and <= 60 (0 checks once "
                "without waiting)")
        self._check_in_world("toggle a mode")
        own = self._own_object_id()
        targeted = (object_id is not None
                    and object_id != own)
        target = (object_id if object_id is not None
                  else own)

        def snapshot():
            with self._state_lock:
                entry = None
                if target is not None:
                    # Stream keys are the parsed oid;
                    # accept the high-bit variant too so
                    # a caller-passed masked oid still
                    # finds its entry.
                    cands = (target,)
                    if isinstance(target, int):
                        cands = (target,
                                 target & 0x7FFFFFFF,
                                 target | 0x80000000)
                    for cand in cands:
                        entry = self.object_stream.get(
                            cand)
                        if entry is not None:
                            break
                return (self.object_stream_messages,
                        entry.get("updates")
                        if entry else None,
                        self._entry_witness_summary(entry),
                        set(self.object_stream),
                        self.object_stream_deletes_total,
                        self.object_stream_player_update_samples_total)

        (base_stream, base_target, entry_before,
         base_oids, deletes_before,
         player_updates_before) = snapshot()
        target_known = base_target is not None
        witness_limit = None
        if targeted and not target_known:
            witness_limit = (
                "target entry absent from the (5, 1) "
                "stream at baseline; only its "
                "appearance/refresh in the window can "
                "witness, so a flat read does not "
                "distinguish refusal from an unwatched "
                "target")
        t0 = time.time()
        self.toggle_mode(mode, object_id)
        deadline = t0 + timeout
        appearance_base = None
        entry_records = []
        last_recorded_updates = base_target
        while True:
            (stream_now, target_now, entry_now,
             oids_now, deletes_now,
             player_updates_now) = snapshot()
            # Capture each watched-entry state observed in
            # the window (#281): the accepted refresh is
            # a position-only record the witness deque
            # excludes, and the entry is overwritten by
            # the next movement update, so the on/off
            # mode-state diff exists only if captured
            # here. Poll-cadence capture can miss records
            # landing inside one 0.1 s poll; that loss is
            # named by entry_records_truncated, not hidden.
            if entry_now is not None \
                    and target_now != last_recorded_updates:
                entry_records.append(entry_now)
                last_recorded_updates = target_now
            stream_delta = stream_now - base_stream
            if base_target is not None \
                    and target_now is not None:
                target_delta = target_now - base_target
            elif base_target is None \
                    and target_now is not None \
                    and target is not None:
                # Entry appeared mid-window: anchor on
                # first sight so the delta is 1 for the
                # appearance plus later refreshes, not
                # the entry lifetime update total.
                if appearance_base is None:
                    appearance_base = target_now
                target_delta = 1 + max(
                    0, target_now - appearance_base)
            else:
                target_delta = None
            basis = None
            if target is not None:
                if target_delta:
                    basis = ("target_entry" if targeted
                             else "own_entry")
            elif stream_delta > 0:
                basis = "stream_only"
            if basis is not None \
                    or time.time() >= deadline:
                return {
                    "witnessed": basis is not None,
                    "basis": basis,
                    "stream_delta": stream_delta,
                    "target_object_id": target,
                    "target_updates_delta": target_delta,
                    "target_entry_known": target_known,
                    "witness_limit": witness_limit,
                    # Legacy field: only meaningful for
                    # a self toggle; None when targeted
                    # so it cannot be misread as the
                    # watched entry.
                    "own_updates_delta": (
                        None if targeted
                        else target_delta),
                    "own_object_id": own,
                    # Mode-state diff surface (#281):
                    # baseline vs after vs each record
                    # observed in the window, oids that
                    # appeared/disappeared (search
                    # detectable, stealth lose), and
                    # Delete / PlayerUpdate totals
                    # bracketing the send so a record
                    # riding the toggle is attributable.
                    "entry_before": entry_before,
                    "entry_after": entry_now,
                    "entry_records": entry_records,
                    "entry_records_truncated": bool(
                        base_target is not None
                        and target_delta is not None
                        and target_delta
                        > len(entry_records)),
                    "appeared_object_ids": sorted(
                        oids_now - base_oids),
                    "disappeared_object_ids": sorted(
                        base_oids - oids_now),
                    "deletes_before": deletes_before,
                    "deletes_after": deletes_now,
                    "player_update_samples_before":
                        player_updates_before,
                    "player_update_samples_after":
                        player_updates_now,
                    "elapsed_s": round(
                        time.time() - t0, 1)}
            time.sleep(0.1)

    def use_skill(self, skill_id: int, object_id: int,
                  subskill: int = 0,
                  position=(0.0, 0.0, 0.0)):
        """Use a skill (wire (6, 0x07)): search 14,
        taunt 18, pickpocket 13, open lock 9, disable
        trap 2, set trap 15 (protocol.SKILL_*). Target
        oid + ground position (always on the wire)."""
        self._check_in_world("use a skill")
        self._raw_queue.put(build_input_use_skill(
            skill_id, object_id, subskill, position))

    def use_skill_witnessed(self, skill_id: int,
                            object_id: int,
                            subskill: int = 0,
                            position=(0.0, 0.0, 0.0),
                            timeout: float = 6.0) -> dict:
        self._check_in_world("use a skill")
        if skill_id == SKILL_PICKPOCKET:
            return self.pickpocket_witnessed(
                object_id, subskill, position, timeout)
        return self._effect_witnessed(
            lambda: self.use_skill(skill_id, object_id,
                                   subskill, position),
            object_id, timeout)

    def pickpocket_witnessed(self, object_id: int,
                             subskill: int = 0,
                             position=(0.0, 0.0, 0.0),
                             timeout: float = 6.0) -> dict:
        """Pick pocket (skill 13) with the transfer
        bracket (#105). The generic _effect_witnessed
        bracket carries queue/feedback/traffic but not
        the one thing pick pocket flips on -- an item
        (or gold) changing hands -- so this wraps it:
        snapshot the R/I repository union by oid before
        the send, diff after the window, and classify
        each new feedback id observed (57/150, pinned
        in FEEDBACK_NAMES) / predicted (4/5/46/47/48,
        PICKPOCKET_PREDICTED_FEEDBACK, named as a
        prediction and never promoted) / other.

        Honesty bars: success is always None -- a
        repository gain inside the window is the
        in-session hint, the saved .bic after logout
        (item + gold; no surface reads own gold) stays
        the hard witness, and queue/feedback traffic
        proves send/attempt only. An unseen baseline
        (R/I never streamed) yields gained/lost None
        plus a witness_limit, never every post item as
        gained. Diff is by oid across the R+I union,
        so an R->I equip move is neither gain nor
        loss. Age is last-touch, not full-refresh age:
        refresh before firing (player_inventory
        refresh) and again after, as separate caller
        steps -- never gui-refresh inside the window."""
        before = self.inventory_snapshot()
        res = self._effect_witnessed(
            lambda: self.use_skill(
                SKILL_PICKPOCKET, object_id, subskill,
                position),
            object_id, timeout)
        after = self.inventory_snapshot()

        def by_oid(snap):
            out = {}
            for tag, slot in snap["tags"].items():
                for it in slot["items"]:
                    oid = it.get("object_id")
                    if oid is not None:
                        out[oid] = (tag, it)
            return out

        res["inventory_before"] = before
        res["inventory_after"] = after
        res["success"] = None
        if not before["seen"] or not after["seen"]:
            res["inventory_gained"] = None
            res["inventory_lost"] = None
            limit = (
                "own-inventory repository unseen at "
                + ("baseline" if not before["seen"]
                   else "window end")
                + " (R/I tags never streamed); transfer "
                "delta is unknown, not empty -- refresh "
                "with player_inventory {action: read, "
                "refresh: true} before firing")
            res["witness_limit"] = (
                res["witness_limit"] + "; " + limit
                if res.get("witness_limit") else limit)
        else:
            bmap, amap = by_oid(before), by_oid(after)
            res["inventory_gained"] = [{
                "object_id": oid,
                "name": amap[oid][1].get("name"),
                "tag_before": None,
                "tag_after": amap[oid][0]}
                for oid in sorted(amap.keys() - bmap.keys())]
            res["inventory_lost"] = [{
                "object_id": oid,
                "name": bmap[oid][1].get("name"),
                "tag_before": bmap[oid][0],
                "tag_after": None}
                for oid in sorted(bmap.keys() - amap.keys())]
        for t in res.get("server_texts_new") or []:
            fid = t.get("feedback_id")
            if fid is None:
                t["feedback_class"] = None
                t["predicted_name"] = None
            elif t.get("feedback_name") is not None:
                t["feedback_class"] = "observed"
                t["predicted_name"] = None
            elif fid in PICKPOCKET_PREDICTED_FEEDBACK:
                t["feedback_class"] = "predicted"
                t["predicted_name"] = \
                    PICKPOCKET_PREDICTED_FEEDBACK[fid]
            else:
                t["feedback_class"] = "other"
                t["predicted_name"] = None
        return res

    def use_feat(self, feat_id: int, object_id: int,
                 subfeat: int = 0, position=None):
        """Use a feat (wire (6, 0x06)): knockdown 23,
        improved knockdown 17, disarm 9, improved
        disarm 16 (protocol.FEAT_*) on a creature
        target. Position only for OBJECT_INVALID
        ground-targeted feats."""
        self._check_in_world("use a feat")
        self._raw_queue.put(build_input_use_feat(
            feat_id, object_id, subfeat, position))

    def use_feat_witnessed(self, feat_id: int,
                           object_id: int,
                           subfeat: int = 0,
                           position=None,
                           timeout: float = 6.0) -> dict:
        self._check_in_world("use a feat")
        return self._effect_witnessed(
            lambda: self.use_feat(feat_id, object_id,
                                  subfeat, position),
            object_id, timeout)

    # ------------------------------------------------------------ barter

    def barter_start(self, recipient_id: int,
                     initiator_id: int = OBJECT_INVALID):
        """Start a trade (wire (35, 1)): recipient is the
        trade partner creature oid (in barter range);
        initiator is own oid in the GUI client and unread
        server-side. The partner seat must answer with
        its own start/accept flow; a refusal draws a
        (35, 11) reject naming the reason."""
        self._check_in_world("start a trade")
        self._raw_queue.put(build_barter_start(
            recipient_id, initiator_id))

    def barter_add_item(self, item_id: int, x: int = 0,
                        y: int = 0):
        """Offer an inventory item (wire (35, 5)) at
        barter-grid (x, y); grid is 3 wide, 10 tall."""
        self._check_in_world("offer a trade item")
        self._raw_queue.put(
            build_barter_add_item(item_id, x, y))

    def barter_remove_item(self, item_id: int, x: int = 0,
                           y: int = 0):
        """Withdraw an offered item (wire (35, 6))."""
        self._check_in_world("withdraw a trade item")
        self._raw_queue.put(
            build_barter_remove_item(item_id, x, y))

    def barter_move_item(self, item_id: int, x: int = 0,
                         y: int = 0):
        """Move an offered item in the grid (35, 13)."""
        self._check_in_world("move a trade item")
        self._raw_queue.put(
            build_barter_move_item(item_id, x, y))

    def barter_lock_list(self, locked: bool = True):
        """Lock/unlock own offer list (wire (35, 7)).
        Both sides lock before either can accept."""
        locked = _strict_bool("locked", locked)
        self._check_in_world("lock a trade list")
        self._raw_queue.put(build_barter_lock_list(locked))

    def barter_accept(self, accepted: bool = True):
        """Accept the trade (wire (35, 9)). The item
        transfer fires when both sides locked+accepted."""
        accepted = _strict_bool("accepted", accepted)
        self._check_in_world("accept a trade")
        self._raw_queue.put(build_barter_accept(accepted))

    def barter_close(self):
        """Close/cancel the trade (wire (35, 3))."""
        self._check_in_world("close a trade")
        self._raw_queue.put(build_barter_close())

    def barter_window(self, open_: bool = True):
        """Barter window notice (wire (35, 12))."""
        open_ = _strict_bool("open", open_)
        self._check_in_world("signal the trade window")
        self._raw_queue.put(build_barter_window(open_))

    def _barter_witnessed(self, minors, send, timeout,
                          judge):
        """Send, then watch barter_events for a fresh reply
        in minors that judge(event) binds to this verb
        (#357). judge returns (verdict, witnessed) or None
        for foreign/unbound traffic, which never witnesses
        and is reported in other_replies. A named negative
        verdict (refused is witnessed=True - it is the
        server verdict on our start; closed/lock_mismatch
        are witnessed=False) returns promptly instead of
        posing as the verb it is not. Timeout is validated
        before send; the mark is a seq taken at send."""
        timeout = _witness_timeout(timeout)
        self._check_in_world("trade")
        mark = self._event_mark(
            self.barter_events, "_barter_seq")
        t0 = time.time()
        send()
        deadline = t0 + timeout
        other = []
        while True:
            fresh, reset = self._fresh_events(
                self.barter_events, mark)
            if reset:
                return {"witnessed": False, "witness": None,
                        "verdict": "reset", "reset": True,
                        "other_replies": other,
                        "elapsed_s": round(
                            time.time() - t0, 3)}
            other = []
            for e in fresh:
                if e.get("minor") not in minors:
                    continue
                judged = judge(e)
                if judged is None:
                    other.append({
                        "major": e.get("major"),
                        "minor": e.get("minor"),
                        "parsed": e.get("parsed")})
                    continue
                verdict, witnessed = judged
                return {"witnessed": witnessed,
                        "witness": e, "verdict": verdict,
                        "reset": False,
                        "other_replies": other,
                        "elapsed_s": round(
                            time.time() - t0, 3)}
            if time.time() >= deadline:
                return {"witnessed": False, "witness": None,
                        "verdict": None, "reset": False,
                        "other_replies": other,
                        "elapsed_s": round(
                            time.time() - t0, 3)}
            time.sleep(0.05)

    def barter_start_witnessed(
            self, recipient_id: int,
            initiator_id: int = OBJECT_INVALID,
            timeout: float = 6.0) -> dict:
        """Start + watch for (35, 2) start or (35, 11)
        reject bound to recipient_id (#357): a partner-
        initiated or foreign start, and a reject naming a
        different recipient, never witness our start.
        verdict is "started" or "refused"."""
        recipient = recipient_id & 0xFFFFFFFF

        def judge(e):
            parsed = e.get("parsed") or {}
            if e["minor"] == 2:
                if recipient in (parsed.get("object_id"),
                                 parsed.get("other_id")):
                    return ("started", True)
                return None
            if parsed.get("object_id") == recipient:
                return ("refused", True)
            return None
        return self._barter_witnessed(
            (2, 11),
            lambda: self.barter_start(recipient_id,
                                      initiator_id),
            timeout, judge)

    def barter_lock_witnessed(self, locked: bool = True,
                              timeout: float = 6.0) -> dict:
        """Lock/unlock + watch (35, 8); the reply BOOL is
        checked against the requested state (#357) - a
        mismatch verdicts "lock_mismatch", unwitnessed."""
        locked = _strict_bool("locked", locked)

        def judge(e):
            parsed = e.get("parsed") or {}
            flags = parsed.get("flags") or []
            if not flags:
                return None
            if flags[0] is locked:
                return ("locked" if locked else "unlocked",
                        True)
            return ("lock_mismatch", False)
        return self._barter_witnessed(
            (8,), lambda: self.barter_lock_list(locked),
            timeout, judge)

    def barter_accept_witnessed(
            self, accepted: bool = True,
            timeout: float = 6.0) -> dict:
        """Accept + watch (35, 10). A (35, 4) close in the
        window verdicts "closed", witnessed=False (#357):
        a cancel never witnesses an accept. The reply must
        parse as its named kind (#638 residual (e)): an
        empty, truncated, trailing-garbage or bad-fragment
        (35, 10)/(35, 4) body parses to None and is foreign
        traffic, never a witness -- before this, any frame
        with the right minor witnessed an accept/close."""
        accepted = _strict_bool("accepted", accepted)

        def judge(e):
            parsed = e.get("parsed") or {}
            if e["minor"] == 4:
                if parsed.get("kind") != "close":
                    return None
                return ("closed", False)
            if parsed.get("kind") != "accept":
                return None
            return ("accepted" if accepted
                    else "accept_withdrawn", True)
        return self._barter_witnessed(
            (10, 4), lambda: self.barter_accept(accepted),
            timeout, judge)

    def barter_close_witnessed(
            self, timeout: float = 6.0) -> dict:
        def judge(e):
            # Malformed (35, 4) bodies parse to None and
            # never witness a close (#638 residual (e)).
            if (e.get("parsed") or {}).get(
                    "kind") != "close":
                return None
            return ("closed", True)
        return self._barter_witnessed(
            (4,), self.barter_close, timeout, judge)

    # ------------------------------------------------------------ loot

    def _store_gold_baseline(self):
        """Latest store gold named by a (7, 3) confirm or
        (7, 4) panel this connection, or None (#357)."""
        gold = None
        for e in list(self.loot_events):
            if e.get("major") == 0x07 and e.get(
                    "minor") in (0x03, 0x04):
                parsed = e.get("parsed") or {}
                if isinstance(parsed.get("store_gold"), int):
                    gold = parsed["store_gold"]
        return gold

    def _loot_witnessed(self, major, minor, object_id,
                        send, timeout, direction=None):
        """Send, then watch loot_events for a fresh reply
        naming object_id EXACTLY (#357): the old top-bit
        masking aliased two oids differing only in bit 31.
        The mark is a seq taken at send, so pre-send
        traffic never witnesses and reconnect/eviction
        cannot shift the window. direction="buy"/"sell"
        (store confirms) is judged against the pre-send
        store-gold baseline where readable: gold up is a
        sell, gold down is a buy, and the wrong direction
        never witnesses; no baseline (or unlimited gold)
        witnesses with direction "unknown", named. The
        fragment flag and verdict kind (confirmed /
        cancelled for the even inventory minors) are named
        in the result. Timeout validated before send."""
        timeout = _witness_timeout(timeout)
        self._check_in_world("loot")
        minors = (minor if isinstance(minor, tuple)
                  else (minor,))
        want = object_id & 0xFFFFFFFF
        gold_before = (self._store_gold_baseline()
                       if direction else None)
        mark = self._event_mark(self.loot_events, "_loot_seq")
        t0 = time.time()
        send()
        deadline = t0 + timeout
        while True:
            fresh, reset = self._fresh_events(
                self.loot_events, mark)
            if reset:
                return {"witnessed": False, "reply": None,
                        "verdict": "reset", "reset": True,
                        "direction": direction,
                        "flag": None, "other_replies": [],
                        "elapsed_s": round(
                            time.time() - t0, 3)}
            events = [e for e in fresh
                      if e.get("major") == major
                      and e.get("minor") in minors]
            other = []
            for e in events:
                parsed = e.get("parsed") or {}
                if parsed.get("object_id") != want:
                    other.append({
                        "major": e.get("major"),
                        "minor": e.get("minor"),
                        "parsed": e.get("parsed")})
                    continue
                seen_direction = None
                if direction:
                    gold = parsed.get("store_gold")
                    if gold_before is None or gold is None \
                            or gold < 0 or gold_before < 0 \
                            or gold == gold_before:
                        seen_direction = "unknown"
                    elif gold > gold_before:
                        seen_direction = "sell"
                    else:
                        seen_direction = "buy"
                    if seen_direction not in (
                            direction, "unknown"):
                        other.append({
                            "major": e.get("major"),
                            "minor": e.get("minor"),
                            "parsed": e.get("parsed"),
                            "direction": seen_direction})
                        continue
                verdict = ("cancelled"
                           if major == 0x0C
                           and e["minor"] in (0x02, 0x04,
                                              0x08, 0x0A)
                           else "confirmed")
                return {"witnessed": True,
                        "minor": e["minor"],
                        "reply": parsed,
                        "verdict": verdict,
                        "reset": False,
                        "direction": seen_direction,
                        "flag": parsed.get("flag"),
                        "other_replies": other,
                        "elapsed_s": round(
                            time.time() - t0, 3)}
            if time.time() >= deadline:
                return {"witnessed": False, "reply": None,
                        "verdict": None, "reset": False,
                        "direction": direction,
                        "flag": None,
                        "other_replies": other,
                        "elapsed_s": round(
                            time.time() - t0, 3)}
            time.sleep(0.05)

    def container_open_witnessed(self, object_id: int,
                                 timeout: float = 4.0) -> dict:
        """Open (or, with OBJECT_INVALID, close) a
        container GUI (wire (25, 1); census #41) and
        watch for the (25, 1) status reply naming it.
        The reply carries no contents - those ride the
        undecoded repository update in the (5, 1)
        stream. No reply is not proof of failure."""
        return self._loot_witnessed(
            0x19, 0x01, object_id,
            lambda: self._raw_queue.put(
                build_gui_container_open(object_id)),
            timeout)

    def container_page(self, next_page: bool = True):
        """Turn the open container's page (wire
        (25, 2)/(25, 3)). No direct reply pinned."""
        next_page = _strict_bool("next_page", next_page)
        self._check_in_world("turn a container page")
        self._raw_queue.put(
            build_gui_container_page(next_page))

    def pickup_witnessed(self, item_id: int,
                         container_id: int = OBJECT_INVALID,
                         x: int = 0, y: int = 0,
                         timeout: float = 8.0) -> dict:
        """Take an item (wire (12, 5); census #41):
        queues AddPickUpItemActions - the creature
        walks to the item and loots it into grid
        (x, y). GROUND items only (possessor must be
        OBJECT_INVALID); container take is
        inventory_witnessed('repository_move', item,
        repository_id=OBJECT_INVALID, x=, y=). Watches for the (12, 5) reply naming
        the item; the walk makes this slower than a
        queue witness, hence the longer default. No
        reply is not proof of failure - witness the
        inventory/.bic."""
        return self._loot_witnessed(
            0x0C, 0x05, item_id,
            lambda: self._raw_queue.put(
                build_inventory_pickup(
                    item_id, container_id, x, y)),
            timeout)

    # ------------------------------------------------------------ store

    def store_buy_witnessed(self, item_id: int, x: int = 0,
                            y: int = 0,
                            target_id: int = OBJECT_INVALID,
                            timeout: float = 4.0) -> dict:
        """Buy from the open store (wire (7, 1); census
        #40). The store is implicit - it must already
        be open server-side (script/dialog); there is
        no client open verb. Watches for the (7, 3)
        confirm naming the item; it carries the store
        gold but no success flag, so witness gold/
        inventory too. No reply is not proof of
        failure."""
        return self._loot_witnessed(
            0x07, 0x03, item_id,
            lambda: self._raw_queue.put(
                build_store_buy(item_id, x, y, target_id)),
            timeout, direction="buy")

    def store_sell_witnessed(self, item_id: int,
                             timeout: float = 4.0) -> dict:
        """Sell to the open store (wire (7, 2); census
        #40), watching for the (7, 3) confirm. Same
        implicit-store and no-success-flag caveats as
        store_buy_witnessed."""
        return self._loot_witnessed(
            0x07, 0x03, item_id,
            lambda: self._raw_queue.put(
                build_store_sell(item_id)),
            timeout, direction="sell")

    def store_close(self):
        """Close the open store (wire (7, 6))."""
        self._check_in_world("close a store")
        self._raw_queue.put(build_store_close())

    def store_identify(self, item_id: int):
        """Pay the open store to identify an item
        (wire (7, 7)). No direct reply pinned."""
        self._check_in_world("identify at a store")
        self._raw_queue.put(build_store_identify(item_id))

    def _repository_item_bracket(self, item_id: int):
        """{tag: item dict or None} for item_id across
        the streamed repository tags, plus presence.
        Item dicts are the parse_repository_items rows
        (name/grid/base_item where decoded); identified
        state is not in the repository stream, so this
        brackets presence/name, never the flag."""
        want = item_id & 0x7FFFFFFF
        bracket = {}
        with self._state_lock:
            for tag, slot in \
                    self.repository_items_by_tag.items():
                item = slot["items"].get(want)
                bracket[tag] = dict(item) if item else None
        return bracket

    def store_identify_witnessed(self, item_id: int,
                                 timeout: float = 4.0) -> dict:
        """Pay the open store to identify an item
        (wire (7, 7) PayToIdentifyItem; #105) and
        bracket the full window instead of returning
        fire-and-forget: whatever the first live fire
        generates -- feedback/server text, a (7, 3)/
        (7, 4) store reply, an ItemData panel, a
        repository delta -- lands inside the result
        and is attributable to this send.

        Waits the FULL timeout (effect traffic can land
        after a first reply; an early return is how
        the old surface lost it). Returns
        {"traffic_seen": any new text/reply/panel in
        the window, "success": always None -- traffic
        is not an identified-state witness and own
        gold is not readable on any surface, so success
        stays the logout .bic Identified=1 + gold-fee
        diff (docs/identify-witness.md),
        "new_server_texts": [{text, seq, feedback_id,
        feedback_name}], "new_store_replies": loot
        events in window, "new_examine_replies": parsed
        panels in window, "message_kinds": {(major,
        minor): count} delta excluding the ambient
        (5, 1)/(54, 2)/(22, 0) kinds,
        "repository_before"/"repository_after": per-tag
        item bracket, "item_present_before"/"_after",
        "elapsed_s"}. Silence (traffic_seen False) is
        not proof of failure: no store open,
        insufficient gold, already identified and a
        wrong oid are all silent candidates."""
        timeout = _witness_timeout(timeout)
        self._check_in_world("identify at a store")
        # Marks are seq values taken immediately before the
        # queue (#357): length marks broke across reconnect
        # and census eviction, and unlocked gaps let
        # pre-send traffic count as identify traffic.
        with self._state_lock:
            text_mark = self.server_messages_total
        loot_mark = self._event_mark(
            self.loot_events, "_loot_seq")
        examine_mark = self._event_mark(
            self.examine_replies, "_examine_seq")
        census_mark = self._event_mark(
            self.message_events, "_census_seq")
        repo_before = self._repository_item_bracket(item_id)
        t0 = time.time()
        self._raw_queue.put(build_store_identify(item_id))
        deadline = t0 + timeout
        while time.time() < deadline:
            time.sleep(0.05)
        with self._state_lock:
            fresh_texts = [dict(e) for e in
                           self.server_messages
                           if e.get("seq", 0) > text_mark]
        texts = []
        for e in fresh_texts:
            entry = {"text": e["text"], "seq": e.get("seq")}
            raw = e.get("raw")
            if raw:
                try:
                    fb = parse_feedback_message(
                        bytes.fromhex(raw)[7:])
                except Exception:
                    fb = None
                if fb is not None:
                    entry["feedback_id"] = fb["id"]
                    entry["feedback_name"] = fb.get("name")
                    if fb.get("text"):
                        entry["feedback_text"] = fb["text"]
            texts.append(entry)
        # Loot replies labelled by major (#357): only
        # major-7 replies are store replies; container /
        # inventory traffic is reported separately and
        # never sets traffic_seen.
        fresh_loot, loot_reset = self._fresh_events(
            self.loot_events, loot_mark)
        store_replies = [{
            "major": e["major"], "minor": e["minor"],
            "parsed": e["parsed"]}
            for e in fresh_loot if e.get("major") == 0x07]
        other_loot = [{
            "major": e["major"], "minor": e["minor"],
            "parsed": e["parsed"]}
            for e in fresh_loot if e.get("major") != 0x07]
        # Examine panels bound to the item (#357): a panel
        # for another target is ambient, reported apart.
        want = item_id & 0x7FFFFFFF
        fresh_examine, examine_reset = self._fresh_events(
            self.examine_replies, examine_mark)
        examine_replies = []
        unbound_panels = []
        for rec in fresh_examine:
            payload = (b"P\x1b" + bytes([rec["minor"]])
                       + struct.pack(
                           "<I", 6 + len(rec["body"]))
                       + rec["body"])
            parsed = parse_examine_reply(payload)
            if parsed is None:
                continue
            if parsed.get("target_oid", 0) \
                    & 0x7FFFFFFF == want:
                examine_replies.append(parsed)
            else:
                unbound_panels.append(parsed)
        fresh_census, census_reset = self._fresh_events(
            self.message_events, census_mark)
        kinds = {}
        for e in fresh_census:
            kind = (e["major"], e["minor"])
            if kind in self.DIALOG_BASELINE_KINDS:
                continue
            key = f"{kind[0]},{kind[1]}"
            kinds[key] = kinds.get(key, 0) + 1
        repo_after = self._repository_item_bracket(item_id)
        repo_delta = repo_before != repo_after
        # traffic_seen counts only evidence bound to this
        # send (#357): store-major replies, item-bound
        # panels, new message kinds, repository delta.
        # Ambient server text / unbound panels / other-major
        # loot are named in ambient_traffic_seen instead of
        # posing as attributable traffic; a kinds-only or
        # repository-only window is not silence.
        return {
            "traffic_seen": bool(
                store_replies or examine_replies
                or kinds or repo_delta),
            "ambient_traffic_seen": bool(
                texts or other_loot or unbound_panels),
            "reset": bool(loot_reset or examine_reset
                          or census_reset),
            "success": None,
            "elapsed_s": round(time.time() - t0, 3),
            "new_server_texts": texts,
            "new_store_replies": store_replies,
            "new_other_loot_replies": other_loot,
            "new_examine_replies": examine_replies,
            "new_unbound_examine_replies": unbound_panels,
            "message_kinds": kinds,
            "repository_before": repo_before,
            "repository_after": repo_after,
            "repository_delta": repo_delta,
            "item_present_before": any(
                v for v in repo_before.values()),
            "item_present_after": any(
                v for v in repo_after.values()),
        }

    def store_panel(self, minor: int, value: int):
        """Store panel selector byte (wire (7, 4)/(7, 5);
        semantics unpinned)."""
        self._check_in_world("set a store panel")
        self._raw_queue.put(build_store_panel(minor, value))

    # ------------------------------------------------------------ inventory

    def inventory_witnessed(self, action: str, item_id: int,
                            timeout: float = 4.0, **kw) -> dict:
        """Inventory verb (census #42) watching for its
        mirrored reply or cancel naming the item:
        equip (12, 1)/(12, 2) slot=, drop (12, 3)/(12, 4)
        x=/y=/z=, unequip (12, 7)/(12, 8) x=/y=,
        repository_move (12, 9)/(12, 10) x=/y= (item_id
        is the moved object, repository_id= required),
        learn_scroll (12, 14). creature_id= defaults to
        OBJECT_INVALID (self). A cancel reply is a
        witnessed refusal, not a success - check minor.
        No reply is not proof of failure. drop x/y
        default to the seat's own perceived position
        (never the origin - see build_inventory_drop);
        with neither given nor perceived it raises
        SessionError instead of sending."""
        # Strict argument handling (#357): unknown kwargs
        # used to vanish into defaults, an unhashable
        # action raised a bare TypeError, and
        # repository_move without repository_id a bare
        # KeyError. All named before anything queues.
        _witness_timeout(timeout)
        allowed = {
            "equip": {"slot", "creature_id"},
            "drop": {"x", "y", "z"},
            "unequip": {"x", "y", "creature_id"},
            "repository_move": {"repository_id", "x", "y"},
            "learn_scroll": set(),
        }
        if not isinstance(action, str) \
                or action not in allowed:
            raise ValueError(
                f"unknown inventory action {action!r}")
        unknown = sorted(set(kw) - allowed[action])
        if unknown:
            raise SessionError(
                f"inventory {action} got unknown "
                f"argument(s) {unknown}; allowed: "
                f"{sorted(allowed[action]) or 'none'}")
        if action == "repository_move" \
                and "repository_id" not in kw:
            raise SessionError(
                "repository_move needs repository_id= "
                "(the destination repository oid, "
                "OBJECT_INVALID for own inventory)")
        if action == "drop" and ("x" in kw) != ("y" in kw):
            raise SessionError(
                "drop position must be all-explicit (x and "
                "y) or all-perceived (neither); one explicit "
                "coordinate mixed with perceived is a "
                "position nobody chose")
        if action == "drop" and ("x" not in kw
                                  or "y" not in kw
                                  or "z" not in kw):
            # Any omitted coordinate fills from perceived
            # (#365): explicit x/y with z omitted used to
            # send z=0.0, a hybrid position nobody chose
            # and not the promised perceived default.
            perceived = self._own_perceived_position()
            if perceived is None:
                raise SessionError(
                    "drop needs x/y/z (drop position): no "
                    "own perceived position to fill the "
                    "omitted coordinate(s) from, and the "
                    "origin/z=0 default is banned")
            (px, py, pz), _src = perceived
            kw.setdefault("x", px)
            kw.setdefault("y", py)
            kw.setdefault("z", pz)
        forms = {
            "equip": ((0x01, 0x02), lambda: build_inventory_equip(
                item_id, kw.get("slot", 0),
                kw.get("creature_id", OBJECT_INVALID))),
            "drop": ((0x03, 0x04), lambda: build_inventory_drop(
                item_id, kw.get("x", 0.0), kw.get("y", 0.0),
                kw.get("z", 0.0))),
            "unequip": ((0x07, 0x08),
                        lambda: build_inventory_unequip(
                            item_id, kw.get("x", 0),
                            kw.get("y", 0),
                            kw.get("creature_id",
                                   OBJECT_INVALID))),
            "repository_move": (
                (0x09, 0x0A),
                lambda: build_inventory_repository_move(
                    item_id, kw["repository_id"],
                    kw.get("x", 0), kw.get("y", 0))),
            "learn_scroll": ((0x0E,),
                             lambda: build_inventory_learn_scroll(
                                 item_id)),
        }
        minors, build = forms[action]
        return self._loot_witnessed(
            0x0C, minors, item_id,
            lambda: self._raw_queue.put(build()), timeout)

    def inventory_toggle(self, item_id: int,
                         swap_id: int = None):
        """Equip/unequip toggle (wire (12, 11); census
        #42). No direct reply pinned - witness via the
        equip/unequip replies or the .bic."""
        self._check_in_world("toggle equip")
        self._raw_queue.put(
            build_inventory_toggle(item_id, swap_id))

    def inventory_itemuse(self, item_id: int):
        """Use-item script (wire (12, 12): RunScript
        "itemuse" on the item; census #42)."""
        self._check_in_world("use an item script")
        self._raw_queue.put(build_inventory_itemuse(item_id))

    def use_item(self, item_id: int, property_index: int = 0,
                 subproperty: int = None,
                 target_id: int = None,
                 position: tuple = None) -> dict:
        """UseItem (wire (6, 9); census #42): potion /
        scroll / wand property use. position defaults to
        the seat's own perceived position (own feet);
        with neither given nor perceived it raises
        SessionError instead of sending the origin-
        Vector shape that queues the cast behind a walk
        (root cause 2026-12-11, build_input_use_item).
        target_id IS preserved by the handler
        (correction 2026-12-15, #42 - the old discard
        claim misread the @0x6675c5 -> @0x667013
        convergence): a healer kit heals the named
        target. With a target and no perceived position
        the target-only form goes out (has-position
        BOOL 0); targetless use still refuses rather
        than queue behind a walk to the origin.
        Returns {position, position_source, target_id,
        target_discarded} - target_discarded is kept
        for shape compatibility and is always False."""
        self._check_in_world("use an item")
        source = "explicit"
        if position is None:
            perceived = self._own_perceived_position()
            if perceived is None:
                if target_id is None:
                    raise SessionError(
                        "use_item needs position=[x, y, z] "
                        "(own feet): no own perceived "
                        "position to default to, and "
                        "omitting it queues the item cast "
                        "behind a walk to the origin "
                        "(0, 0, 0)")
                source = "target_only"
            else:
                position, source = perceived
        if position is not None:
            # Strict (#357): a string iterated per character
            # ("123" -> (1, 2, 3)), dicts iterated keys, and
            # bool/NaN/inf coordinates queued unchecked.
            if isinstance(position, (str, bytes, bytearray,
                                     dict)):
                raise SessionError(
                    "use_item position must be [x, y, z] "
                    f"numbers, got {position!r}")
            try:
                items = list(position)
            except TypeError:
                raise SessionError(
                    "use_item position must be [x, y, z] "
                    f"numbers, got {position!r}")
            if len(items) != 3 or any(
                    isinstance(v, bool)
                    or not isinstance(v, (int, float))
                    or not math.isfinite(v) for v in items):
                raise SessionError(
                    "use_item position must be [x, y, z] "
                    f"finite numbers, got {position!r}")
            position = tuple(float(v) for v in items)
        self._raw_queue.put(build_input_use_item(
            item_id, property_index, subproperty,
            target_id, position))
        return {"position": (list(position)
                             if position is not None
                             else None),
                "position_source": source,
                "target_id": target_id,
                "target_discarded": False}

    def gui_inventory(self, open_: bool = True,
                      owner_id: int = OBJECT_INVALID,
                      panel: int = None, flag: bool = False):
        """GuiInventory (wire (13, 1) open/close owner,
        or (13, 2) panel when panel is given; census
        #42). Contents ride the decoded (5, 1)
        repository stream (tags R inventory / I
        equipped slots; inventory_read surfaces them)."""
        open_ = _strict_bool("open", open_)
        flag = _strict_bool("flag", flag)
        self._check_in_world("open the inventory GUI")
        if panel is None:
            self._raw_queue.put(
                build_gui_inventory_open(open_, owner_id))
        else:
            self._raw_queue.put(
                build_gui_inventory_panel(panel, flag))

    def inventory_snapshot(self) -> dict:
        """Own inventory + equipped slots as last streamed:
        the R and I repository tags (A/D/M ops applied),
        each with age_s. seen=False when neither tag has
        streamed yet this session - an empty items list
        with seen=True means the tag streamed and holds
        nothing, which is a different fact."""
        now = time.time()
        tags = {}
        with self._state_lock:
            for tag in ("R", "I"):
                slot = self.repository_items_by_tag.get(tag)
                if slot is None:
                    continue
                tags[tag] = {
                    "age_s": round(
                        now - slot["received_at"], 1),
                    "items": [dict(it) for it in
                              slot["items"].values()],
                }
        return {"seen": bool(tags), "tags": tags}

    def inventory_read(self, refresh: bool = False,
                       timeout: float = 4.0) -> dict:
        """Read own inventory (census inventory-read
        partial: repository stream proven, this is the
        general surface). Cached by default. With
        refresh=True, gui_close -> gui_open first: close
        clears the server's last-update snapshot, so the
        reopen forces a full R/I re-send (INTERACT.md
        repository tag-scan pass) instead of a diff;
        waits up to timeout for a tag newer than the
        pre-refresh baseline. refreshed=False on timeout
        means the snapshot returned is the cached one -
        say so, never present it as fresh."""
        timeout = _witness_timeout(timeout)
        refresh = _strict_bool("refresh", refresh)
        self._check_in_world("read the inventory")
        if not refresh:
            return {**self.inventory_snapshot(),
                    "refreshed": False,
                    "refreshed_tags": {"R": False,
                                       "I": False},
                    "waited_s": 0.0}
        # Per-tag baselines (#357): either-tag-newer used
        # to pose as a full refresh with the other tag
        # stale or absent. refreshed means every tag that
        # had streamed at baseline re-streamed (both, when
        # neither had); refreshed_tags names each tag.
        with self._state_lock:
            baseline = {
                tag: self.repository_items_by_tag[tag][
                    "received_at"]
                for tag in ("R", "I")
                if tag in self.repository_items_by_tag}
        targets = set(baseline) or {"R", "I"}
        self.gui_inventory(open_=False)
        self.gui_inventory(open_=True)
        t0 = time.time()
        refreshed_tags = {"R": False, "I": False}
        while True:
            with self._state_lock:
                for tag in ("R", "I"):
                    slot = self.repository_items_by_tag.get(
                        tag)
                    if slot is not None and slot[
                            "received_at"] > baseline.get(
                                tag, 0.0):
                        refreshed_tags[tag] = True
            if all(refreshed_tags[tag] for tag in targets):
                break
            if time.time() - t0 >= timeout:
                break
            time.sleep(0.05)
        return {**self.inventory_snapshot(),
                "refreshed": all(
                    refreshed_tags[tag] for tag in targets),
                "refreshed_tags": refreshed_tags,
                "waited_s": round(time.time() - t0, 3)}

    # ------------------------------------------------------------ cast + rest

    def rest(self):
        """Rest (wire (6, 0x0D); CAST_REST_RESEARCH.md).
        Empty body. Live-proven 2026-12-06: the spike
        answered "You have begun to rest". Completion
        lands seconds later - witness HP / spell uses
        restored in the .bic after logout, not here."""
        frame = build_input_rest()
        return self._queue_in_world("rest", frame)

    def area_loaded_reanswer(self):
        """Send one manual (4, 3) AreaLoaded answer.

        Entry-limbo discriminator / recovery (2026-12-12):
        the automatic entry answer fires at load+14 s and,
        on the deployed tree, retries 18 times every 5 s;
        after that cap a seat whose transition never
        committed (ticks_54_2 stays 0, prc_onenter repeats,
        LOCPERSIST saves skipped no-area) never answers
        again on its own. One manual answer minutes into
        limbo separates the two remaining reads: ticks
        start = the server was still waiting for a (4, 3)
        it would accept; nothing changes = the server
        ignores (4, 3) without a fresh (4, 1) ClientArea,
        or the repeat onenter resets the transition.
        Harmless on a placed seat: it is the same bare
        frame the entry path and every post-entry (4, 1)
        re-answer already send."""
        self._check_in_world("re-answer AreaLoaded")
        # Route through the attributed sender (#360) but
        # do NOT satisfy the scheduled-entry gate: a
        # manual probe inside the entry window must not
        # cancel the scheduled answer/retry or arm the
        # early post-entry (4, 1) answer.
        self._answer_area_loaded(
            source="manual", satisfies_entry=False)

    def cast_spell(self, spell_id: int, multi_class: int,
                   domain_level: int = 0, meta_type: int = 0,
                   flags: int = 0, target: int = None,
                   position: tuple = None,
                   spell_target_type: int = 0) -> dict:
        """Cast a memorized spell (wire (6, 0x12);
        CAST_REST_RESEARCH.md). Start with a flags=0
        self-cast on a placed spellcasting seat; witness
        the engine log plus the .bic uses-left delta
        after logout. Refusals are silent or feedback
        messages - there is no deny frame.

        Post-login settle (CAST_SETTLE_SECONDS): the
        cast is held until the seat has been in-world
        that long, anchored on in_world_at (the bisect
        measured its delays from in-world entry) and
        falling back to connected_at when the entry
        stamp is missing. A session with neither stamp
        (bare test sessions) sends immediately. Returns
        {"waited_s": seconds held, "age_s": seconds
        since the settle anchor when the frame went
        out (None with no anchor)} - the tool reports
        both, so an operator can see the fix working.
        Cast-only: rest / use / memorize do not wait."""
        # Build/validate before the settle (#360): an
        # invalid combination refuses at once instead of
        # sleeping the full hold first.
        frame = build_input_cast_spell(
            spell_id, multi_class, domain_level, meta_type,
            flags, target, position, spell_target_type)
        return self._settled_queue("cast a spell", frame)

    def _settled_queue(self, what, frame):
        """Settle, then queue iff the same entry is still
        live (#360). Captures generation + anchors before
        the hold; a disconnect or reconnect during it
        refuses by name with nothing queued, instead of
        firing on the next connection or the new seat
        with no settle of its own."""
        self._check_in_world(what)
        generation = getattr(self, "_witness_generation", 0)
        anchors = (self.in_world_at, self.connected_at)
        waited, age = self._cast_settle(generation)
        state = getattr(self, "state", "in-world")
        if state != "in-world" \
                or getattr(self, "_witness_generation", 0) \
                != generation \
                or (self.in_world_at, self.connected_at) \
                != anchors:
            raise SessionError(
                f"cannot {what}: session changed during "
                f"the post-login settle (state "
                f"{state}); nothing queued")
        receipt = self._queue_in_world(what, frame)
        receipt["waited_s"] = round(waited, 1)
        receipt["age_s"] = (round(age, 1)
                            if age is not None else None)
        return receipt

    def _cast_settle(self, generation=None):
        """Hold a cast-family send until CAST_SETTLE_SECONDS
        after in-world entry (see cast_spell). Returns
        (waited_s measured, age_s or None). Remaining is
        clamped to [0, CAST_SETTLE_SECONDS] (#360): a
        future anchor (clock step, restored stamp) waits
        at most the cap, never the whole skew. The loop
        exits early if the session leaves in-world or the
        generation moves; the caller then refuses."""
        anchor = (self.in_world_at
                  if self.in_world_at is not None
                  else self.connected_at)
        if anchor is None:
            return 0.0, None
        start = time.time()
        remaining = CAST_SETTLE_SECONDS - (start - anchor)
        remaining = max(0.0, min(CAST_SETTLE_SECONDS,
                                 remaining))
        deadline = start + remaining
        while time.time() < deadline:
            if getattr(self, "state", "in-world") \
                    != "in-world":
                break
            if generation is not None and getattr(
                    self, "_witness_generation", 0) \
                    != generation:
                break
            time.sleep(min(0.25,
                           max(0.0, deadline - time.time())))
        return time.time() - start, time.time() - anchor

    def cast_spell_like_ability(self, spell_id: int,
                                caster_level: int = 1,
                                flags: int = 0,
                                target: int = None,
                                position: tuple = None) -> dict:
        """Cast a true spell-like ability (wire (6, 0x23);
        CAST_REST_RESEARCH.md). DWORD spell_id, BYTE
        caster_level, BYTE flags (0x1 HAS_TARGET +
        OBJECTID, 0x2 HAS_POSITION + Vector; neither =
        at-location form with position (0, 0, 0), so a
        self-cast SLA needs flags=0x1 and the seat's own
        object id, or flags=0x2 at its own feet).

        The spell MUST be in the creature's
        SpecAbilityList: the server handler queues via
        AddUseTalentOnObjectActions category 0xfe, and
        AddCastSpellActions refuses pre-queue, silently,
        when GetIsInSpellLikeAbilityList(spell_id) fails.
        Item "Cast Spell" properties are not spell-like
        abilities and die at that gate - item casts and
        potions ride use_item (6, 0x09); memorized spells
        ride cast_spell (6, 0x12).

        Same post-login settle as cast_spell. Returns
        {"waited_s", "age_s"}. Refusals are silent or
        feedback messages - no deny frame; witness the
        effect server-side and the SpecAbilityList
        ready flag in the saved .bic after logout."""
        frame = build_input_cast_spell_like_ability(
            spell_id, caster_level, flags, target, position)
        return self._settled_queue(
            "cast a spell-like ability", frame)

    def memorize_spell(self, spell_id: int, spell_slot: int,
                       multi_class: int = 0,
                       domain_level: int = 0,
                       meta_type: int = 0):
        """Memorize a spell into a spellbook slot (wire
        (6, 0x10); CAST_REST_RESEARCH.md). A GUI wizard
        edits the spellbook over the wire, so post-rest
        re-memorization rides this verb. Lands in
        CNWSCreatureStats::SetMemorizedSpellSlot. Witness
        the saved .bic after logout (the memorized entry
        appearing in the list), not on the wire. Refusals
        are silent or feedback messages - there is no
        deny frame."""
        frame = build_input_memorize_spell(
            multi_class, spell_id, spell_slot, domain_level,
            meta_type)
        return self._queue_in_world("memorize a spell", frame)

    def unmemorize_spell(self, spell_level: int,
                         spell_slot: int,
                         multi_class: int = 0):
        """Unmemorize a spellbook slot (wire (6, 0x11);
        CAST_REST_RESEARCH.md). Lands in
        CNWSCreatureStats::ClearMemorizedSpellSlot. Witness
        the saved .bic after logout (the entry leaving the
        list), not on the wire."""
        frame = build_input_unmemorize_spell(
            multi_class, spell_level, spell_slot)
        return self._queue_in_world(
            "unmemorize a spell", frame)

    # ------------------------------------------------------------ movement

    def _echo_position(self, marker: str, wait_s: float = 8.0):
        """Own position from a shout echo (see shout()):
        send the marker, wait for the server echo of it
        in the heard-chat ring, return its (x, y, z) or
        None. The echo is bound (#353): only entries
        heard after the pre-shout seq baseline, on the
        shout channel, from this seat when its name is
        known, newest match wins - a prior probe echo or
        a foreign seat shouting the same marker cannot
        witness this probe. wait_s is validated finite
        and positive before anything is shouted."""
        wait_s = _movement_number("wait_s", wait_s,
                                  positive=True)
        if not isinstance(marker, str) or not marker:
            raise SessionError(
                f"echo marker must be a non-empty string, "
                f"got {marker!r}")
        baseline = 0
        for e in self.chat_snapshot(400):
            seq = e.get("seq")
            if isinstance(seq, int) and seq > baseline:
                baseline = seq
        own_name = self._own_name()
        self.shout(marker)
        deadline = time.time() + wait_s
        while True:
            for e in reversed(self.chat_snapshot(
                    400, since_seq=baseline)):
                if e.get("text") != marker:
                    continue
                if e.get("channel") != "shout":
                    continue
                speaker = e.get("speaker_name")
                if own_name and speaker \
                        and speaker != own_name:
                    continue
                pos = _movement_position(e.get("position"))
                if pos is not None:
                    return pos
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            time.sleep(min(0.5, remaining))

    def move_to(self, x, y, z=0.0, timeout=30.0,
                arrive_radius=1.0, area_oid=OBJECT_INVALID,
                position_provider=None, poll_s=2.0,
                stuck_after=6.0):
        """pc_move_to (docs/movement-design.md SS5): send
        WalkToWayPoint (6, 1) for a destination, then watch
        own position until arrival, stuck, or timeout -
        blocking-with-timeout, the approved v1 shape (walk
        only: the run option lives in the body unpinned
        flag group).

        Position comes from `position_provider` (a callable
        returning (x, y, z) or None) when given - tests and
        rigs with a ground-truth feed inject one - and
        otherwise from shout echoes, one short probe shout
        per sample (visible in other clients chat logs on
        a populated server; prefer a provider there).

        All numeric inputs are validated finite/in-range
        before any send (#353): a NaN destination, inf
        timeout, or non-positive poll is refused by name,
        never misread as stuck. Samples are shape-checked
        in the watch; malformed samples count as
        invalid_samples, never raise and never pose as a
        position. Arrival is planar, plus a z check when
        the destination z is non-zero (a different floor
        is not arrived); destination z=0 means ground
        level, z ignored. Returns {outcome, from,
        destination, end, end_source, elapsed_s, samples,
        invalid_samples}; outcome is arrived / stuck /
        timeout / unverifiable (no valid position sample
        could be read at all). end_source names whether
        end is a post-send sample, the pre-send start, or
        None - a timeout with no post-send sample does not
        pose the start as a measured end.

        LIVE STATUS (spike, 2026-12-03): the send is
        accepted silently and the creature does not move -
        even once the creature is verifiably placed (the
        placement fix in the class docstring), WalkTo and
        FollowMe draw no movement, while TurnOnSpot does
        rotate the creature, so the Input family is
        dispatched but the walk verbs specifically go
        unanswered (PLAYER.md, Movement). The MCP layer
        player_move therefore drives movement through the
        module bridge when one is configured, and this wire
        verb remains for the day the walk answers."""
        dest = (_movement_number("x", x),
                _movement_number("y", y),
                _movement_number("z", z))
        timeout = _movement_number("timeout", timeout,
                                   positive=True)
        arrive_radius = _movement_number(
            "arrive_radius", arrive_radius,
            nonnegative=True)
        poll_s = _movement_number("poll_s", poll_s,
                                  positive=True)
        stuck_after = _movement_number(
            "stuck_after", stuck_after, positive=True)
        area_oid = _movement_area_oid(
            area_oid, allow_invalid=True)
        self._check_in_world("move")

        def sample(budget=None):
            if position_provider is not None:
                return position_provider()
            wait = 8.0 if budget is None \
                else max(0.01, min(8.0, budget))
            return self._echo_position(
                f"pcpos-{uuid.uuid4().hex[:16]}",
                wait_s=wait)

        start = sample()
        self._raw_queue.put(build_input_walk_to(
            area_oid, dest[0], dest[1], dest[2]))
        return self._watch_movement(
            dest, start, sample, timeout, arrive_radius,
            poll_s, stuck_after)

    def _watch_movement(self, dest, start, sample, timeout,
                        arrive_radius, poll_s, stuck_after):
        """Shared arrival watch for move_to / drive_to:
        sample own position until arrived, stuck (no net
        displacement over 0.25 for stuck_after while
        outside the radius - jitter around a point does
        not reset the clock, #353), timeout, or
        unverifiable (no valid sample ever read). The
        watch is deadline-bounded: sleeps are capped at
        the remaining budget and the sample callable is
        handed that budget so a blocking echo probe
        cannot overshoot by its full wait. Malformed
        samples are counted, never raised on."""
        t0 = time.time()
        deadline = t0 + timeout
        invalid_samples = 0
        start_pos = _movement_position(start)
        if start is not None and start_pos is None:
            invalid_samples += 1
        last_pos = start_pos
        end_source = "start" if start_pos is not None \
            else None
        anchor = start_pos
        last_move_at = t0
        samples = 0
        got_any = start_pos is not None
        outcome = None
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            time.sleep(min(poll_s, remaining))
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            try:
                raw = sample(remaining)
            except TypeError:
                raw = sample()
            if raw is None:
                continue
            pos = _movement_position(raw)
            if pos is None:
                invalid_samples += 1
                continue
            got_any = True
            samples += 1
            last_pos = pos
            end_source = "sample"
            if anchor is None \
                    or _dist2d(pos, anchor) > 0.25:
                anchor = pos
                last_move_at = time.time()
            if _dist2d(pos, dest) <= arrive_radius and (
                    dest[2] == 0.0
                    or abs(pos[2] - dest[2])
                    <= arrive_radius):
                outcome = "arrived"
                break
            if time.time() - last_move_at >= stuck_after:
                outcome = "stuck"
                break
        if outcome is None:
            outcome = "timeout" if got_any else "unverifiable"
        return {"outcome": outcome, "from": start_pos,
                "destination": dest, "end": last_pos,
                "end_source": end_source,
                "elapsed_s": round(time.time() - t0, 1),
                "samples": samples,
                "invalid_samples": invalid_samples}

    def _drive_area_oid(self):
        """Current area wire oid from the latest (4, 1)
        ClientArea, masked to the small server oid, or
        None. Perception area_object stream records are
        NOT wire oids (0x1a560941-style) and must never be
        used here: the DriveControl gate wants area+0x140
        (Hall 0x1987 = (4,1) body+20 0x80001987 masked).
        A masked value outside the small-oid range is
        refused as unknown, not passed through (#353)."""
        area = getattr(self, "current_area", None)
        if area and area.get("area_oid") is not None:
            try:
                return _movement_area_oid(area["area_oid"])
            except SessionError:
                return None
        return None

    def _drive_position_sample_info(
            self, position_provider=None, budget=None):
        """(position, source, age_s) for drive direction/
        watch, or (None, None, None). Order: injected
        provider; object-stream own entry; shout echo
        only when non-(0,0,0) (the echo tail is a
        known-invalid witness at origin, #107); (4,1)
        landing last. Exact (0,0,0) is unknown. Every
        source is shape/finiteness-validated (#353: a
        provider string or NaN tuple is refused, never
        iterated into a blind direction) and the
        perceived sources carry an age bound - an entry
        or landing older than 600 s is stale, not a
        start position - with source and age reported
        so a verdict from an old landing reads as one."""
        if position_provider is not None:
            pos = _movement_position(position_provider())
            if pos is None or pos == (0.0, 0.0, 0.0):
                return None, None, None
            return pos, "provider", 0.0
        perceived = self._own_perceived_position_info()
        if perceived and perceived[1] == "object_stream" \
                and perceived[2] is not None \
                and perceived[2] <= 600.0:
            return perceived
        wait = 8.0 if budget is None \
            else max(0.01, min(8.0, budget))
        echo = self._echo_position(
            f"pcpos-{uuid.uuid4().hex[:16]}", wait_s=wait)
        if echo is not None and echo != (0.0, 0.0, 0.0):
            return echo, "shout_echo", 0.0
        if perceived and perceived[2] is not None \
                and perceived[2] <= 600.0:
            return perceived
        return None, None, None

    def _drive_position_sample(self, position_provider=None):
        """Own position for drive direction/watch, or None
        (see _drive_position_sample_info for source/age)."""
        return self._drive_position_sample_info(
            position_provider)[0]

    def drive_to(self, x, y, area_oid=None, word=None,
                 byte1=0, byte2=1, timeout=30.0,
                 arrive_radius=1.0, position_provider=None,
                 poll_s=2.0, stuck_after=6.0, resend_s=0.25):
        """DriveControl (6, 0x1D) locomotion to (x, y) -
        LIVE-PROVEN form (2026-12-12, c47c3fa; ported to
        main #107 after the pre-live discriminator form
        shipped here and could not locomote): FLOATs are a
        unit DIRECTION vector, WORD(12) is heading degrees
        x10, byte1=0 / byte2=1 engages locomotion (byte2=0
        queues+executes action 51 with NO locomotion),
        sends stream ~4 Hz with direction/heading
        recomputed from the latest sample, AbortDriveControl
        always at the end. Handler gates: creature+0x8a4
        == 0, OBJECTID == current area oid exactly,
        creature+0xec == 1; a wrong oid queues NOTHING
        silently. Area oid: explicit arg (validated to
        the small server-oid range, #353 - a perception
        area_object record is refused by name, the raw
        (4,1) 0x8000xxxx form is masked), else the latest
        (4,1) ClientArea oid masked, else refuse. word/
        byte1/byte2 are discriminator overrides only
        (defaults: computed heading, 0, 1); bool and
        out-of-range raise. All numeric inputs validated
        finite/in-range before any send or thread start.
        No start position raises before firing: no blind
        direction, no stuck-at-origin verdict. Result is
        the move_to shape plus area_oid / area_source /
        position_source / position_age_s / word (initial
        heading) / word_last / byte1 / byte2 / sends /
        sender_error / witness. Sender-thread failures
        are captured into sender_error, never silent; the
        abort frame is queued only after the sender
        thread has exited, so no DriveControl frame can
        land after AbortDriveControl (#353). The witness
        markers (#279 flee) bracket the drive with
        action-event and server-text totals and list
        action events that arrived during it, so
        break-combat (arrived away, no during-drive
        actor event naming the attacker) vs re-engage
        (one appears) reads from this one result. The
        handler ClearAllActions on pass is what breaks
        the queued attack; AbortDriveControl alone is
        not a combat break."""
        dest = (_movement_number("x", x),
                _movement_number("y", y), 0.0)
        timeout = _movement_number("timeout", timeout,
                                   positive=True)
        arrive_radius = _movement_number(
            "arrive_radius", arrive_radius,
            nonnegative=True)
        poll_s = _movement_number("poll_s", poll_s,
                                  positive=True)
        stuck_after = _movement_number(
            "stuck_after", stuck_after, positive=True)
        resend_s = _movement_number("resend_s", resend_s,
                                    positive=True)
        for name, val, hi in (("word", word, 0xFFF),
                              ("byte1", byte1, 0xFF),
                              ("byte2", byte2, 0xFF)):
            if val is None and name == "word":
                continue
            if isinstance(val, bool) \
                    or not isinstance(val, int) \
                    or not 0 <= val <= hi:
                raise SessionError(
                    f"drive {name} must be an int in "
                    f"0..{hi} (got {val!r}); refusing to "
                    "truncate into the wire field")
        if area_oid is None:
            area_oid = self._drive_area_oid()
            if area_oid is None:
                raise SessionError(
                    "drive: current area oid unknown - no "
                    "(4,1) ClientArea seen and no explicit "
                    "area_oid. The DriveControl gate needs "
                    "the exact small server area oid; "
                    "perception area_object records are not "
                    "wire oids and a wrong oid queues "
                    "nothing, silently.")
            area_source = "(4,1) ClientArea area_oid masked"
        else:
            area_oid = _movement_area_oid(area_oid)
            area_source = "explicit"
        self._check_in_world("drive")
        start, position_source, position_age_s = \
            self._drive_position_sample_info(
                position_provider)
        if start is None:
            raise SessionError(
                "drive: own position unknown (no object-"
                "stream own entry, shout echo absent or "
                "(0,0,0), no fresh (4,1) landing) - "
                "refusing to fire a blind direction or "
                "report a stuck-at-origin verdict")

        def heading_of(pos):
            return int(round(math.degrees(math.atan2(
                dest[1] - pos[1], dest[0] - pos[0])) * 10)) % 3600

        lock = threading.Lock()
        stop = threading.Event()
        state = {"pos": start, "sends": 0, "error": None,
                 "word_last": None}

        def sender():
            try:
                while not stop.is_set():
                    with lock:
                        pos = state["pos"] or start
                    dx, dy = dest[0] - pos[0], \
                        dest[1] - pos[1]
                    norm = math.hypot(dx, dy)
                    if norm > 1e-6:
                        send_word = word if word is not None \
                            else heading_of(pos)
                        self._raw_queue.put(
                            build_input_drive_control(
                                dx / norm, dy / norm,
                                area_oid, word=send_word,
                                byte1=byte1, byte2=byte2))
                        with lock:
                            state["sends"] += 1
                            state["word_last"] = send_word
                    stop.wait(resend_s)
            except Exception as e:  # captured, never silent
                with lock:
                    state["error"] = \
                        f"{type(e).__name__}: {e}"

        def sample(budget=None):
            pos = self._drive_position_sample_info(
                position_provider, budget=budget)[0]
            if pos is not None:
                with lock:
                    state["pos"] = pos
            return pos

        with self._state_lock:
            witness_before = {
                "action_events_before":
                    self.object_update_events_total,
                "server_texts_before":
                    self.server_messages_total}
        thread = threading.Thread(target=sender, daemon=True)
        thread.start()
        witness = None
        try:
            res = self._watch_movement(
                dest, start, sample, timeout, arrive_radius,
                poll_s, stuck_after)
            # Witness snapshot at watch end, before the
            # abort/join tail can add events (#353).
            with self._state_lock:
                action_after = self.object_update_events_total
                delta = action_after - witness_before[
                    "action_events_before"]
                during = [self._action_event_summary(e)
                          for e in list(
                              self.object_update_events)[
                                  -delta:] if delta > 0]
                witness = {
                    **witness_before,
                    "action_events_after": action_after,
                    "server_texts_after":
                        self.server_messages_total,
                    "action_events_during": during,
                    # Eviction can only shrink the during
                    # list below delta; name it, never pose
                    # a truncated list as complete.
                    "action_events_during_truncated":
                        len(during) < delta}
        finally:
            stop.set()
            thread.join()
            self._raw_queue.put(
                build_input_abort_drive_control())
        with lock:
            sends = state["sends"]
            sender_error = state["error"]
            word_last = state["word_last"]
        res.update({"area_oid": area_oid,
                    "area_source": area_source,
                    "position_source": position_source,
                    "position_age_s": position_age_s,
                    "word": (word if word is not None
                             else heading_of(start)),
                    "word_last": word_last,
                    "byte1": byte1, "byte2": byte2,
                    "sends": sends,
                    "sender_error": sender_error,
                    "witness": witness})
        return res

    def drive_abort(self):
        """AbortDriveControl (6, 0x21): remove the queued
        action-51 (Drive) node. Empty body; no reply
        frame, so the witness is position stopping. The
        result names the frame queued, not flushed - no
        flush witness exists on this path (#353)."""
        self._check_in_world("abort drive")
        self._raw_queue.put(
            build_input_abort_drive_control())
        return {"sent": True, "queued": True,
                "flush_witness": None}

    def follow_drive(self, object_id, area_oid=None,
               timeout=120.0, stop_radius=2.0,
               slice_s=10.0, max_target_age_s=30.0):
        """Follow a perceived creature by driving at its
        latest perceived position in slices.

        There is no server follow-a-party-member verb
        (desk pin 2026-12-11: the (6, 0x1B) associate
        command gate refuses non-associates, so the
        queued-action stall reading was wrong - nothing
        ever queued). Follow therefore rides DriveControl:
        read the target position from the (5, 1) object
        stream, drive_to it, re-read, repeat until within
        stop_radius of the freshest perceived position,
        the target goes stale/lost, a drive slice gets
        stuck, or timeout. The stream is event-driven, so
        a stationary target position can be old yet true;
        max_target_age_s bounds how old a position may be
        before follow reports target-lost instead of
        driving at a ghost. A missing age is unknown, not
        fresh, and a target that vanishes or goes stale
        at the arrival re-read is target-lost, never
        arrived (#353). A drive refusal inside a slice
        returns outcome refused with the error named.
        Returns outcome one of arrived / stuck /
        target-lost / timeout / unverifiable / refused,
        plus slices and last positions."""
        if isinstance(object_id, bool) \
                or not isinstance(object_id, int) \
                or not 0 < object_id <= 0xFFFFFFFF:
            raise SessionError(
                f"follow object_id must be an int oid, "
                f"got {object_id!r}")
        timeout = _movement_number("timeout", timeout,
                                   positive=True)
        stop_radius = _movement_number(
            "stop_radius", stop_radius, nonnegative=True)
        slice_s = _movement_number("slice_s", slice_s,
                                   positive=True)
        max_target_age_s = _movement_number(
            "max_target_age_s", max_target_age_s,
            positive=True)
        if area_oid is not None:
            area_oid = _movement_area_oid(area_oid)
        self._check_in_world("follow")
        t0 = time.time()
        slices = 0
        last_target = None
        last_end = None

        def fresh_entry():
            for e in self.object_stream_snapshot():
                if e.get("object_id") != object_id:
                    continue
                pos = _movement_position(e.get("position"))
                age = e.get("age_s")
                if pos is None or e.get("stale_area") \
                        or isinstance(age, bool) \
                        or not isinstance(age, (int, float)) \
                        or not math.isfinite(age) \
                        or age > max_target_age_s:
                    return None
                return pos
            return None

        def result(outcome, **extra):
            return {"outcome": outcome,
                    "object_id": object_id,
                    "target": last_target,
                    "end": last_end, "slices": slices,
                    "elapsed_s": round(time.time() - t0, 1),
                    **extra}

        while time.time() - t0 < timeout:
            target = fresh_entry()
            if target is None:
                return result("target-lost")
            tx, ty = target[0], target[1]
            last_target = (tx, ty)
            remaining = timeout - (time.time() - t0)
            if remaining <= 0:
                break
            try:
                res = self.drive_to(
                    tx, ty, area_oid=area_oid,
                    timeout=min(slice_s, remaining),
                    arrive_radius=stop_radius)
            except SessionError as e:
                return result("refused", error=str(e))
            slices += 1
            last_end = res.get("end")
            if res["outcome"] == "arrived":
                # Arrived at the perceived spot; one fresh
                # read decides whether the target is still
                # there (arrived), moved on (keep going),
                # or vanished/stale (target-lost, #353).
                fresh = fresh_entry()
                if fresh is None:
                    return result("target-lost")
                own = self._drive_position_sample()
                end = own if own is not None else last_end
                if end is None:
                    return result("unverifiable")
                last_end = end
                if _dist2d(end, fresh) <= stop_radius:
                    return result("arrived")
                continue
            if res["outcome"] in ("stuck",
                                  "unverifiable"):
                return result(res["outcome"])
            # slice timeout: target may have moved; loop
            # re-reads its position and drives again.
        return result("timeout")

    def _record_levelup(self, payload: bytes):
        """Record the server's level-up family messages
        (major 0x1D): the Begin reply (04), Confirmation
        (01), Deny (02) and LevelUpButtonOn (03), with their
        raw bodies, for level_up() to judge the outcome."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x1D:
                continue
            self.levelup_events.append({
                "minor": mino,
                "body": payload[off + 7:off + total],
                "at": time.time()})

    def _record_examine_replies(self, payload: bytes):
        """Record the server's ExamineGui replies (major
        0x1B, minors 0x02-0x06) with their raw bodies, for
        examine() callers to judge and for the reply
        fixtures to be built from (INTERACT.md)."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x1B:
                continue
            if mino in (0x02, 0x03, 0x04, 0x05, 0x06):
                with self._state_lock:
                    self.examine_replies.append({
                        "minor": mino,
                        "body": payload[off + 7:off + total],
                        "seq": self._next_seq("_examine_seq"),
                        "generation": getattr(
                            self, "_witness_generation", 0),
                        "at": time.time()})
                    self._trim_ring(self.examine_replies)

    def _record_loot(self, payload: bytes):
        """Record the loot/store-family replies: (25, 1)
        container status, (12, 5) pickup (OBJECTID +
        fragment BOOL), (7, 3) store confirm and
        (7, 4) store panel, for the witnessed
        container/pickup/store methods to judge."""
        parsers = {(0x19, 0x01): parse_oid_flag_reply,
                   (0x0C, 0x01): parse_inventory_equip_reply,
                   (0x0C, 0x02): parse_inventory_equip_reply,
                   (0x0C, 0x03): parse_oid_flag_reply,
                   (0x0C, 0x04): parse_oid_flag_reply,
                   (0x0C, 0x05): parse_oid_flag_reply,
                   (0x0C, 0x07): parse_oid_flag_reply,
                   (0x0C, 0x08): parse_oid_flag_reply,
                   (0x0C, 0x09): parse_oid_flag_reply,
                   (0x0C, 0x0A): parse_oid_flag_reply,
                   (0x0C, 0x0E): parse_oid_flag_reply,
                   (0x0C, 0x0F): parse_oid_flag_reply,
                   (0x07, 0x03): parse_store_confirm,
                   (0x07, 0x04): parse_store_open}
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) not in parsers:
                continue
            body = payload[off + 7:off + total]
            self.loot_events.append({
                "major": maj, "minor": mino,
                "parsed": parsers[(maj, mino)](body),
                "body": body,
                "seq": self._next_seq("_loot_seq"),
                "at": time.time()})
            self._trim_ring(self.loot_events)

    def _record_barter(self, payload: bytes):
        """Record server barter replies (major 35):
        (35, 2) start, (35, 4) close, (35, 8) lock list,
        (35, 10) accept, (35, 11) reject, parsed by
        parse_barter_reply for the witnessed trade
        methods. Unpinned minors are kept raw."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != BARTER_MAJOR:
                continue
            body = payload[off + 7:off + total]
            self.barter_events.append({
                "major": maj, "minor": mino,
                "parsed": parse_barter_reply(mino, body),
                "body": body,
                "seq": self._next_seq("_barter_seq"),
                "at": time.time()})
            self._trim_ring(self.barter_events)

    def _record_message_census(self, payload: bytes):
        """Census every server->client message (major, minor,
        body capped at 8 KiB) for dialog_witnessed; the
        dialog reply family is unrecorded, so the census is
        how its first live open gets captured."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            self.message_events.append({
                "major": maj, "minor": mino,
                "body": payload[off + 7:off + total][:8192],
                "seq": self._next_seq("_census_seq"),
                "at": time.time()})

    def _record_login_replies(self, payload: bytes):
        """Record the login family's verdict messages:
        (02, 05) Confirm, (02, 06) Deny, (02, 12)
        CharacterFail (body carries a DWORD reason). These
        are the creation upload's verdicts (PLAYER.md,
        Creation)."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x02:
                continue
            if mino in (0x05, 0x06, 0x12):
                self.login_replies.append(
                    (mino, payload[off + 7:off + total],
                     time.time()))

    def _handle_data_payload(self, payload: bytes):
        self._run_recorders(
            ("roster", "party", "chat", "server_messages",
             "client_area", "object_stream", "levelup",
             "examine_replies", "loot", "barter",
             "message_census", "login_replies"), payload)
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x04, 0x01) \
                    and self._area_loaded_sent:
                # Post-entry area transition (cross-area jump
                # or post-restore): the transition commits
                # only when the client re-answers (4, 3)
                # AreaLoaded, exactly as the entry restore
                # jump commits on the scheduled answer. Answer
                # EVERY post-entry (4, 1), not just post-jump
                # ones. Before the entry answer this is the
                # entry (4, 1) itself - answering it early
                # leaves the creature un-placed, so the
                # scheduled +14 s answer covers it instead.
                self._answer_area_loaded(
                    source="post_entry_4_1")
            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:
                chars = parse_character_list(
                    payload[off:off + total])
                if chars:
                    self._merge_characters(chars)
                if chars is not None \
                        and self._want_upload is not None \
                        and not self._upload_sent:
                    # Creation: a well-formed list message
                    # (empty or not) is the cue to upload the
                    # new character's .bic instead of
                    # selecting; a malformed list (None,
                    # #319) is not a cue.
                    self._send_upload()
                elif chars:
                    self._maybe_select()
            elif self._ifo_sent \
                    and _is_world_traffic((maj, mino)) \
                    and not self._in_world_evt.is_set():
                # World data the pre-world phase never produces:
                # the area/object stream after entering.
                # Allowlisted majors only (#343): an unknown
                # framed kind, or echo housekeeping, is not
                # proof the character entered.
                self.in_world_at = time.time()
                with self._state_lock:
                    self.state = "in-world"
                self._in_world_evt.set()
                # The (4, 3) AreaLoaded answer is NOT sent
                # here: it is scheduled from _tick, after the
                # module's entry-restore jump has fired. An
                # answer that arrives before the jump (or
                # never) leaves the creature un-placed - the
                # server treats the area transition as
                # uncommitted and the jump's effect evaporates
                # (live probes, 2026-12-03: PLACE1 vs PLACE6;
                # PLAYER.md, Placement).
        # Same-bundle race guard as the DM session: evidence
        # recorded above (roster, latched (31, 03)) is
        # re-evaluated now that any entry request is sent.
        self._maybe_mark_in_world()

    def _maybe_select(self):
        if self._want_upload is not None:
            # Creation session: never select an existing
            # character; the upload is the entry path.
            return
        if self._select_sent or not self.characters:
            return
        want = self._want_character
        pick = None
        for name, resref in self.characters:
            if want and resref.lower() == want.lower():
                pick = (name, resref)
                break
        if pick is None and want is None:
            pick = self.characters[0]
        if pick is None:
            return
        self.selected_character = pick[1]
        self._selected_name = pick[0]
        self._send_data(0x4A, build_character_select(0, pick[1]))
        self._select_sent = True
        # The direct server-vault load (02, 11) is the door
        # that enters (the IFO request alone cannot: nothing
        # stages a character for it on this build). Send the
        # load now and the IFO request after it, from _tick -
        # the order is what places the creature (see the
        # class docstring).
        self._send_data(0x4A, build_login_load_character(pick[1]))
        self._direct_load_sent = True
        self._mark_entry_requested()
        self._load_sent_at = time.time()
        self._area_loaded_due_at = (self._load_sent_at
                                    + self.AREA_LOADED_DELAY_S)
        self._module_loaded_due_at = (self._load_sent_at
                                      + self.MODULE_LOADED_DELAY_S)

    def _send_upload(self):
        """Upload a new character's .bic with (02, 0x13)
        (build_login_new_character). The server's
        LoadCharacterStart loads the uploaded character the
        way the direct load loads a vault one, so the entry
        timers key off the upload exactly as off the load:
        _tick sends the entry request at +IFO_DELAY_S and
        the AreaLoaded answer at +AREA_LOADED_DELAY_S, and
        the hold loop's in-world flip accepts the upload as
        an entry request (_direct_load_sent). The server's
        verdict lands in login_replies ((02, 05) Confirm /
        (02, 06) Deny / (02, 12) CharacterFail)."""
        self._send_data(0x4A, build_login_new_character(
            self._want_upload))
        self._upload_sent = True
        self._direct_load_sent = True
        self._mark_entry_requested()
        self._load_sent_at = time.time()
        self._area_loaded_due_at = (self._load_sent_at
                                    + self.AREA_LOADED_DELAY_S)

    # ------------------------------------------------------------ level-up

    def level_up(self, class_id, hit_die, skill_changes=None,
                 skill_points_remaining=0, feats=None,
                 spells_added=None, spells_removed=None,
                 ability_gain=None, familiar_type=0,
                 familiar_name="", companion_type=0,
                 companion_name="", domains=None, school=None,
                 timeout=20.0):
        """Level the in-world character up (wire major
        0x1D; PLAYER.md, Level-up). Sends the Begin request
        (1D, 04) in its bare form, waits for the server's
        Begin reply (the valid-class list), and - ONLY if
        that reply arrived - sends the submission (1D, 00)
        built by protocol.build_levelup_submission, then
        waits for the verdict. The verdict IS the
        Confirmation: SendServerToPlayerLevelUp_
        Confirmation(player, flag) sends minor 0x01 for
        success and minor 0x02 for failure, both with an
        EMPTY body (disasm @0x5bdb50) - the minor is the
        flag, there is no body byte to read. Returns a
        dict: outcome ("confirmed" / "denied" /
        "no-verdict" / "no-begin-reply" /
        "class-not-offered" - the Begin bitmask covered
        class_id and its bit was clear, so no submission
        was queued), confirmation
        ("success" / "failure" / None, from the verdict
        minor), phase ("begin" / "submission" / None -
        which request the verdict answered),
        submission_sent, verdict_minor, applied (always
        None: this call never reads persisted state, so
        even a Confirmation is a wire verdict, not an
        applied-state witness - #19), the Begin reply
        body (bytes, or None), and the level-up events
        recorded during the call. A verdict minor is
        only a verdict for the phase that could have
        produced it: a failure Confirmation during the
        Begin wait is the CanLevelUp()-false denial
        (no submission is queued), and only minors
        recorded after the submission went out judge
        the submission, first one wins.

        Caveat, live-proven 2026-12-04T22:53Z: in the
        proof runs (legalplayer3, Druid 1->2 and 2->3,
        both applied - the saved .bic gained both
        LvlStatList entries) NO Confirmation arrived on
        the protocol seat's wire inside the wait, so a
        "no-verdict" outcome does NOT mean the level-up
        failed; it means the wire gave no verdict. The
        applied level in the character's persisted
        state is the ground truth.

        The Begin-reply gate is a crash guard, not a
        courtesy. The handler validates an order-correct
        submission and then dereferences the player's
        LastUpdateObject (player+0xa8), which exists
        only because this session sent (3, 2)
        ModuleLoaded at entry and the update cycle ran
        (see build_levelup_submission's docstring). A
        submission that reaches the handler from a seat
        whose state was never armed segfaults the
        server - proven twice (2026-12-04T05:57Z,
        21:52:01Z). The Begin reply is the wire witness
        that the server considers the character
        level-up-able (a CanLevelUp()-false Begin is
        answered with a failure Confirmation instead),
        so no reply means no submission, ever. The
        verdict wait is strict: no verdict inside
        `timeout` seconds is reported, never guessed."""
        self._check_in_world("level up")
        # Validate timeout and build the submission BEFORE
        # Begin goes out (#322): a builder refusal after
        # Begin leaves the seat armed mid-level-up with no
        # submission following, and a negative/NaN timeout
        # made the Begin deadline already-expired, reporting
        # no-begin-reply for a Begin still queued and sent.
        # The builder is pure, so every refusal lands here,
        # before any wire traffic.
        if isinstance(timeout, bool) \
                or not isinstance(timeout, (int, float)) \
                or not math.isfinite(timeout) \
                or timeout <= 0:
            raise ValueError(
                "level_up timeout must be a positive finite "
                f"number, got {timeout!r}")
        submission = build_levelup_submission(
            class_id, hit_die, skill_changes=skill_changes,
            skill_points_remaining=skill_points_remaining,
            feats=feats, spells_added=spells_added,
            spells_removed=spells_removed,
            ability_gain=ability_gain,
            familiar_type=familiar_type,
            familiar_name=familiar_name,
            companion_type=companion_type,
            companion_name=companion_name,
            domains=domains, school=school)
        t0 = time.time()
        mark = len(self.levelup_events)

        def result(outcome, confirmation, phase,
                   submission_sent, verdict_minor,
                   begin_body):
            # The Begin body is the offered-class bitmask
            # (bit i = class i may be taken; live sample
            # ff5f = classes 0-12 and 14, CHARGEN_RESEARCH).
            # class_offered is None when the body does not
            # cover class_id (empty body, or a prestige id
            # past the mask) - no gate is claimed then.
            offered = None
            class_offered = None
            if begin_body:
                offered = [i for i in range(
                    8 * len(begin_body))
                    if begin_body[i // 8] >> (i % 8) & 1]
                if class_id < 8 * len(begin_body):
                    class_offered = class_id in offered
            return {"outcome": outcome,
                    "confirmation": confirmation,
                    "phase": phase,
                    "submission_sent": submission_sent,
                    "verdict_minor": verdict_minor,
                    "applied": None,
                    "begin_reply": begin_body,
                    "offered_classes": offered,
                    "class_offered": class_offered,
                    "events": self.levelup_events[mark:],
                    "elapsed_s": round(time.time() - t0, 1)}

        self._raw_queue.put(build_levelup_begin())
        # Wait briefly for the Begin reply (minor 04).
        # A failure Confirmation (minor 02) in this
        # window is the CanLevelUp()-false answer to
        # the Begin itself: a denial, not a missing
        # reply, and it ends the wait at once.
        begin_body = None
        deadline = min(t0 + 6.0, t0 + timeout)
        while time.time() < deadline:
            for ev in self.levelup_events[mark:]:
                if ev["minor"] == 0x04:
                    begin_body = ev["body"]
                    break
                if ev["minor"] == 0x02:
                    return result("denied", "failure",
                                  "begin", False, 0x02,
                                  None)
            if begin_body is not None:
                break
            time.sleep(0.1)
        if begin_body is None:
            return result("no-begin-reply", None, None,
                          False, None, None)
        # Read the Begin reply, do not just wait for it
        # (#322): if the offered-class bitmask covers
        # class_id and its bit is clear, the server just
        # said this class is not takeable - submitting
        # anyway arms a denial at best. Out-of-mask ids
        # (prestige classes past a short body) are not
        # gated: the mask cannot speak for them.
        probe = result("probe", None, "begin", False, None,
                       begin_body)
        if probe["class_offered"] is False:
            return result("class-not-offered", None, "begin",
                          False, None, begin_body)
        # Only verdicts recorded after this mark can
        # answer the submission; anything earlier
        # answered the Begin (or nothing we sent).
        verdict_mark = len(self.levelup_events)
        self._raw_queue.put(submission)
        while time.time() - t0 < timeout:
            for ev in self.levelup_events[verdict_mark:]:
                if ev["minor"] == 0x01:
                    return result("confirmed", "success",
                                  "submission", True, 0x01,
                                  begin_body)
                if ev["minor"] == 0x02:
                    return result("denied", "failure",
                                  "submission", True, 0x02,
                                  begin_body)
            time.sleep(0.1)
        return result("no-verdict", None, "submission",
                      True, None, begin_body)

    def _answer_area_loaded(self, source="manual",
                            satisfies_entry=True):
        """Send one (4, 3) AreaLoaded answer on the raw
        queue and count it. The entry answer (from _tick at
        load + AREA_LOADED_DELAY_S) and every post-entry
        (4, 1) re-answer go through here. `source` names
        which leg fired (scheduled / retry / post_entry_4_1
        / manual) for the entry timeline. A manual answer
        passes satisfies_entry=False (#360): it is counted
        and attributed but does not set _area_loaded_sent,
        so the scheduled entry answer and its retry still
        fire and the early post-entry (4, 1) path stays
        unarmed until the entry machinery itself runs."""
        if satisfies_entry:
            self._area_loaded_sent = True
        self.area_loaded_answers += 1
        self.entry_timeline.append({
            "at": time.time(),
            "kind": "area_loaded_4_3",
            "source": source,
            "satisfies_entry": satisfies_entry,
            "answers": self.area_loaded_answers,
            "client_area_messages":
                self.client_area_messages,
            "ticks": self.stream_ticks})
        self._raw_queue.put(AREA_LOADED)

    def _tick(self, now):
        super()._tick(now)
        if self._load_sent_at is not None \
                and not self._ifo_sent \
                and now - self._load_sent_at >= self.IFO_DELAY_S:
            self._load_sent_at = None
            try:
                self._send_data(0x4A, build_login_ifo())
            except Exception:
                return
            self._ifo_sent = True
        if self._area_loaded_due_at is not None \
                and not self._area_loaded_sent \
                and now >= self._area_loaded_due_at:
            self._area_loaded_due_at = None
            self._answer_area_loaded(source="scheduled")
            if self.stream_ticks == 0:
                # The restore jump may still land after this
                # shot (2026-12-09); retry until the (54, 2)
                # stream proves an answer committed.
                self._area_loaded_retry_due_at = (
                    now + self.AREA_LOADED_RETRY_INTERVAL_S)
        if self._area_loaded_retry_due_at is not None \
                and now >= self._area_loaded_retry_due_at:
            if self.stream_ticks > 0 \
                    or self.area_loaded_retries \
                    >= self.AREA_LOADED_RETRY_MAX:
                self._area_loaded_retry_due_at = None
            else:
                self.area_loaded_retries += 1
                self._answer_area_loaded(source="retry")
                self._area_loaded_retry_due_at = (
                    now + self.AREA_LOADED_RETRY_INTERVAL_S)

    def status(self) -> dict:
        st = super().status()
        st["characters"] = [
            {"name": n, "resref": r} for n, r in self.characters]
        st["selected_character"] = self.selected_character
        st["upload_sent"] = self._upload_sent
        st["area_loaded_answers"] = self.area_loaded_answers
        st["area_loaded_retries"] = self.area_loaded_retries
        st["stream_ticks"] = self.stream_ticks
        _now = time.time()
        st["first_stream_tick_age_s"] = (
            round(_now - self.first_stream_tick_at, 1)
            if self.first_stream_tick_at else None)
        st["entry_timeline"] = [
            {**e, "age_s": round(_now - e["at"], 1)}
            for e in self.entry_timeline]
        st["login_replies"] = [
            {"minor": m, "body": b.hex()}
            for m, b, _t in self.login_replies]
        if self.state == "in-world":
            st["phase"] = "in-world"
        elif self._ifo_sent:
            st["phase"] = "entry-requested"
        elif self.characters:
            st["phase"] = "character-list"
        elif self.state in ("connected", "connecting"):
            st["phase"] = "lobby"
        else:
            st["phase"] = self.state
        return st


# The DM entry request on the wire. NOTE: this is the bare
# 3-byte form, not build_login_ifo()'s length-fielded form -
# traced live (INWORLD.md), the server answers the bare form
# with the P 02 10 entry confirmation and silently drops
# the length-fielded one in the (02, 0f) handler's read-
# underflow check. The player session keeps its own form
# (PLAYER.md); the two were verified separately.
DM_LOGIN_IFO = b"p\x02\x0f"

# The AreaLoaded answer (4, 3), bare form: the client sends
# it once it has the area; live census (2026-12-03) shows the
# server's (54, 2) housekeeping stream to a seat starts only
# after this answer. The length-fielded form was also sent
# in the same probe window; the bare form alone was later
# shown sufficient (the stream began the same second). It is
# also the commit for every later area transition: after the
# entry answer, each (4, 1) ClientArea gets a fresh one
# (2026-12-08; see PlayerSession).
AREA_LOADED = b"p\x04\x03"

# The ModuleLoaded message (3, 2), bare form: the client
# sends it once it has loaded the module. The flood capture
# predates module load, so the replay never contained it,
# and no seat sent it until the 2026-12-04 perception
# probes: sent after the character load it unlocks the
# server's major-5 object-update stream to the seat (the
# entry (5, 1) burst plus event-driven updates for other
# creatures); sent in the character-list lobby it changed
# nothing. (3, 1) ModuleInfo and (4, 1) ClientArea are not
# gated on it either way: both arrive on a protocol seat
# regardless (census 2026-12-08; PLAYER.md, Perception).
MODULE_LOADED = b"p\x03\x02"
