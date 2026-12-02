# NWN:EE DM Login Auth — Construction and Gate Evidence

**Date:** 2026-12-01 (follow-up session to SPIKE.md)
**Target:** same spike — the test-server container on
<test-host>, UDP 5122, module `<test-module>`. The live server (5121) was
never contacted; `dm_client.py` hard-refuses port 5121.
**Verdict: LOGIN SOLVED — gate passed.** The prototype client
logs in from scratch (fresh BNCS, locally computed BNVS),
reaches in-world state, and holds the session ≥ 60 s, repeatedly.
One link remains unverified: chat *delivery* (see §7 — the spike
server demonstrably does not log client chat, and a second-client
witness is impossible because server-side CD-key auth is real).

No secrets appear in this document. The CD key is referenced only
by its public id; the DM password never appears; no real
challenge/response values are recorded (all oracle comparisons
with real key material happened inside Frida JS memory; only
lengths, FNV fingerprints, and candidate labels ever left the
process).

---

## 1. `CExoEncrypt::EncryptString` = MD5, lowercase hex

`CExoEncrypt::EncryptString` @ 0x1140e40 formats the output of
CBWCMD5 with `%02x` (format string @ 0x13fa792). CBWCMD5
(vtable @ 0x18a5cb8) is textbook RFC 1321 MD5: `Reset` @ 0x1140370
loads the standard IV; `EncryptBlock` @ 0x11403c0 matches the
standard rounds.

*Evidence:* Frida oracle (in-process calls on the real client):
106/106 structured inputs match `hashlib.md5`, including the
RFC 1321 test suite. Rig: `prototype/frida_dump.py`,
`prototype/frida_strings.py` (early session), oracle results in
session notes.

## 2. `GenerateCommunityNameResponse` = md5hex(md5hex(in1) + in2)

`CMstNetLayer::GenerateCommunityNameResponse` @ 0x1136bc0
(304 B, ignores `this`):

    response = md5hex( md5hex(in1) + in2 )

Called from `CNetLayerInternal::HandleBNCRMessage` @ 0x5c7a10
(call @ 0x5c7c28) with in1 = the CExoString member at
CNetLayerInternal **+0x28a5770** and in2 = one parsed BNCR
challenge. In this direct-connect configuration in1 is **empty**
(the stored community string is unset), so md5hex(in1) is the
well-known MD5 of the empty string.

*Evidence:* Frida oracle rig `prototype/frida_oracle8.py` — 9/9
synthetic (in1, challenge) pairs reproduce the client's outputs
exactly; `prototype/frida_loginprobe.py` confirmed in1 length 0
during a real login (exactly one GCNR call per BNCR).

## 3. BNVS construction — fully solved

For a `P ` BNCR, `HandleBNCRMessage` parses the three challenges
in wire order (ch1, ch2, ch3) and builds (locals at
rbp-0x1c0/-0x1b0/-0x1a0):

    s1 = public_key_id + md5hex( cdkey_as_stored + ch2 )
    s2 = md5hex( md5hex("") + ch3 )          (= GCNR("", ch3))
    s3 = md5hex( password + ch1 )

Wire: `BNVS` + `50 01 28` + s1 + `" "` + s2 + `" "` + s3
(113 B for this client), assembled by `SendBNVSMessage` @
0x5c77e0.

Notes:

- The slot↔challenge mapping is **not** positional: s1↔ch2,
  s2↔ch3, s3↔ch1. (The spike-era assumption "response i answers
  challenge i" was wrong.)
- `cdkey_as_stored` is the key string exactly as stored in
  `cdkey.ini` (41 chars; the binary itself requires length 0x29
  in `GetPublicPartFromCDKey` @ 0x4db750). The public id prefix
  comes from `GetPublicPartFromCDKey`, which un-scrambles the
  stored key via `CDUtil::UnScrambleKey` @ 0x113fb30
  (de-interleave of the non-dash characters into three buffers).
  The prototype takes the public id from configuration — it is
  public information, broadcast in cleartext polls (SPIKE.md §3).
- `password` is the raw connection/DM password (CExoString member
  at CNetLayerInternal +0x28a56b0; its length gates the branch at
  0x5c80ac — empty password takes an error path instead).

*Evidence:* `prototype/frida_loginprobe3.py` hooked a real login
and matched all three strings in-process against candidate
constructions (only the winning candidate *labels* left the
process). The construction is additionally proven by repeated
live BNVR successes of the pure-Python client (§6).

## 4. BNCS — the trailing field is a Platform Specific Identifier

SPIKE.md §6 called the 73-char trailing field an "auth string".
It is not one. The field is **[length byte 0x48 = 72 = 'H'][72
lowercase hex chars]** — the 'H' is a length prefix. The 72 hex
chars are the hex of a 36-byte hydro_secretbox ciphertext:

    psi = hydro_secretbox_encrypt("", msg_id = PlatformId,
                                  ctx = "psid\0\0\0\0",
                                  key = PSI key)
    PSI field = hex(psi)          (36 B ciphertext -> 72 hex)

from `CConnectionLib::GetPlatformSpecificIdentifier` @ 0x4dbab0.
PlatformId = **11** (0x0b, the byte after the empty DM string
field). The key comes from `GetPlatformSpecificIdentifierKey` @
0x4dbaa0, a pointer to a `.bss` global at VA **0x19e5680** that
**is never written at runtime — the key is 32 zero bytes** (an
unprovisioned buffer in this build).

*Evidence:* Frida probes 5/6 read the call arguments directly
(msg_id 11, ctx `psid`, key pointer = base+0x19e5680); the key's
in-process FNV-1a fingerprint (0b2ae445) equals the locally
computed FNV-1a of 32 zero bytes, at every check including while
the process was suspended at spawn (probe 9); a
MemoryAccessMonitor on the key page recorded no writes
(probe 8). `hydro_secretbox_encrypt` is randomized (probe 7:
identical inputs → different ciphertexts, decryption
round-trips), so the PSI differs per login and the server
validates by decryption (`CConnectionLib::ValidatePlatformSpec`
@ 0x4dbcc0 is the shared validator). Rigs:
`prototype/frida_probe5.py` … `frida_probe10.py`,
`prototype/sb_det_test.py`.

### Corrected BNCS layout (replaces SPIKE.md §6's table)

From `SendBNCSMessage` @ 0x5c53b0 (pure memcpy assembly, no
crypto) plus a captured 18-byte header:

    [0:4]   "BNCS"
    [4:6]   client UDP port (from CExoNet::GetUDPPort in the
            branch taken; the server tolerated a stale replayed
            value in the spike, so it is likely unvalidated)
    [6]     0x20 (connection-record byte +0x08)
    [7:11]  build number u32 LE = 8193
    [11:13] 03 00
    [13]    0x00 (connection-record dword +0x0c, low byte)
    [14:18] 4-byte client random
    u8 len + account name
    u8 len + public CD key id
    u8 len + DM string (empty for a DM login)
    [1 B]   platform id = 0x0b
    u8 len (72) + PSI hex
    u32 LE  build revision = 37
    u8 len + git hash "26c6e573"
    u32 LE  build postfix = 17
    total: 126 B for this client

SPIKE.md §6's offset table was wrong at [6:14] (it misread
[6:8] as the build number); its claims that the trailing field
was password-dependent / EncryptString-built / replay-bound
were spike-era inferences and are all wrong.

## 5. Frame checksum — solved

`CNetLayerInternal::CRCEncodeFrame` @ 0x5bef70 /
`CRCVerifyFrame` @ 0x5befb0 / `CRCBlock` @ 0x5bef20, with
.rodata constants FRAME_CRC_INCREMENT = 3 (@ 0x12f9a58) and
FRAME_HEADER_LENGTH = 12 (@ 0x12f9a5c):

- Reflected CRC-32 table recurrence (standard 0xEDB88320 table,
  held in the object at +0x28a4e18), **init 0, no final XOR**,
  computed over **frame[3:]**.
- The stored checksum is the **low 16 bits, big-endian at
  frame[1:3]**. `CRCVerifyFrame` also requires frame[0] == 0x4D.

*Evidence:* the construction reproduces the checksum of
**108/108** frames captured from a real login
(`prototype/frida_frames.py`), and the prototype's frame builder
reproduces the real client's frames **byte-for-byte** (tiny
requests and control frames compared directly). A named-variant
catalogue sweep (~35 CRC-16 sets + sums/Fletcher/FNV/CRC-32
truncations, `prototype/checksum_sweep.py`) found nothing — the
answer came from static RE of CRCEncodeFrame/CRCBlock.

*agy corroboration:* Gemini 4 Neon XHigh (headless, per Tim's
2026-12-01 direction) was given the CRCEncodeFrame + CRCBlock
disassembly, the frame layout, and the two constants — code and
structure only, no key material or real pairs. It independently
identified the same construction (table-driven reflected CRC-32
family, init 0, no final XOR, range = bytes [3:], low 16 bits
stored big-endian), while correctly noting the polynomial itself
cannot be proven from the loop alone. The polynomial
(0xEDB88320) is proven by the 108/108 frame match and the
byte-identical frame builds. GCNR/EncryptString were solved via
the Frida oracle + static RE without agy input.

## 6. Post-BNVR flow — the settings flood is NOT optional

Gate experiments (pure-Python client, spike server):

- **Tinies only** (p 01 00 / p 11 01 / p 31 01, no flood): BNVR
  success, ServerStatus (P 01 03) received, but the character
  message (P 31 03) **never arrived in 85 s** — the session
  never reaches in-world state.
- **Full flood replay** (the 72 captured frames: 3 tinies + 69
  settings messages, `prototype/flood_frames.txt`): ServerStatus,
  P 11 02, then **P 31 03 in < 1 s** → in-world.
- Which flood element(s) are load-bearing (message volume,
  DATA-frame acks, specific settings) was not bisected — open
  question for the MCP phase.

Session hold: control-frame ping-pong (12 B frames, id 0, ack =
last contiguous server DATA frame id) plus DATA acks held the
session **68–80 s** in-world across gate runs, ending by client
exit and normal server-side reap (~75–95 s after a client
vanishes). Frame facts: client DATA is type 0x0A during login
phase, 0x4A after the character message; frame [11] = first
message's total length; ack = last contiguous peer frame id
(0xFFFF = none).

**Gate runs (all <test-client> → <test-server>:5122):** multiple full
logins with BNVR success; server log lines `<account> (<public-id>)
Joined as Game Master 2` (several runs) and the engine
log's `Accepted key auth for player '<account>' with key '<public-id>'
at window 1` + `Accepted community name …` corroborate from the
server side. (The "community name" acceptance line is the
server's name for the BNVS/GCNR factor.)

Two operational facts learned:

- A second login for the same key while a session is active (or
  not yet reaped) is refused at BNCS stage with a fixed 8-byte
  packet `BNCS` + `02 14 52 09` inside the channel.
- BNVR rejection codes: **0x03 = bad password** (SPIKE.md),
  **0x0c (12) = invalid / unregistered CD key** — a fabricated
  41-char key with a valid DM password was rejected with code
  12, proving the server validates the CD key against a
  registered store (key auth is real; no fabricated witnesses).

## 7. Chat — implemented per static RE; delivery witness negative on the spike (2026-12-02)

Construction (in `dm_client.py` as `build_dm_chat`):

- `CNWCMessage::SendPlayerToServerChat_DungeonMaster` @
  0x7fa3d0 calls `SendPlayerToServerMessage(this, 9, 14, body,
  len)` (Talk is (9, 1) @ 0x7fa2e0).
- `SendPlayerToServerMessage` @ 0x7f98d0 writes the header into
  the message buffer at 0x7f999f: [0] = 0x70 ('p'), [1] = first
  arg (9), [2] = second arg (14).
- The body is the `WriteCExoString` output (u32 LE length +
  text) in a `CreateWriteMessage(textlen + 4)` buffer — the +4
  is exactly the string's length prefix, so these messages carry
  **no total-length field** (unlike settings/server messages);
  the receiver parses by the (major, minor) schema. Final form:
  `70 09 0e` + u32len + text, in a type-0x4A DATA frame.

Attempts (all after verified in-world state, 60 s+ holds):

1. `70 09 0e` + total-length + u32len + text (DM) — no log line.
2. Four-variant sweep: (9,14)+total+inner, (14,9)+total+inner,
   (9,1) talk +total+inner, (9,14) raw text — none logged.
3. `70 09 0e` + u32len + text (no total length; the shipped
   construction) — no log line.
4. `70 09 0e` / `70 09 01` + body-length + u32len + text — none
   logged.

**Why no confirmation exists:** the spike server writes **no
client chat to any log**. nwserverLog1.txt's only CHAT lines are
server/script-generated (NPC speech, area PVP notices, DMFI
init); nwengineLog.txt records connections, auth, joins and
leaves in detail but nothing for chat in any session. NWNX_Chat
is loaded on the spike (plugin present, not skipped), which
reroutes chat through the plugin/module layer. A second-client
witness is impossible: key auth is real (§6, code 12) and only
one CD key is available. Driving the real client's chat UI as an
oracle also failed — synthetic input (XTest and cua-driver,
foreground) reached the :99 window but the client never composed
a chat frame (verified via the frame logger).

Status: chat is implemented to the statically-derived
construction (attempt 3) and sent by the gate client; whether
the server accepts and redistributes it could not be observed
with the witnesses available on the spike. This is the one
unverified link; everything else in this document is
gate-verified.

**Addendum (2026-12-02): the witness now exists - and the
answer is negative on the spike.** The CD-key generator
(CDKEY.md) plus the spike's relaxed key auth (master
hostnames mapped to localhost, mode if-reachable) retired
the "only one CD key" blocker above: generated-key bot
accounts log in freely, and a bot account can even hold a
DM-class login with the DM password. The incoming chat
parser was built (COMMANDS.md SS8 item 1) and two-seat
delivery was tested exhaustively - DM+player,
player+player, DM+DM; talk, shout, party chat, DM chat.
No client chat reached any protocol session in any
direction: receiving sessions' payload dumps contain no
major-9 (or major-14 party) frames at all, while roster,
status and module script messages arrive normally, and
the engine log's only CHAT lines remain the
server-generated channel-5 notices. So the unverified
link is now a verified non-delivery *to protocol
sessions* on this module; whether the server accepts our
sends and delivers them to a GUI client remains
unobserved (needs a driven GUI seat as the witness). The
likely mechanism is area/faction-scoped routing that a
direct-loaded character never enters, with NWNX_Chat's
module-layer rerouting on the spike as a contributing
unknown. Full detail: PLAYER.md, Chat.

## 8. What this means for the MCP wrap (unchanged plan)

The session layer is complete and pure-Python (given the
pre-overhaul libhydrogen build): poll → kx → BNCS/BNCR/BNVS →
frames → in-world presence → hold. The MCP server can be built
on `dm_client.py`'s `NWNSession` directly. Remaining unknowns
worth a spike each: flood bisection (§6), chat delivery to a
GUI-client witness (the protocol-seat witness ran 2026-12-02
and was negative - §7 addendum), DM action messages beyond
chat.

## 9. The player login (addendum)

The player path shares everything above and differs at the
login class and the BNVS; it is documented in PLAYER.md. In
one paragraph: BNCS [6] = 0x10 (player) instead of 0x20 (DM);
the BNCR carries a 'V ' marker and two challenges; the BNVS
uses the 'V' prefix and only the s1/s3 strings, with the same
constructions and challenge roles as §3. After the flood the
server sends the vault character list (P 11 02); entering the
world runs through the (11, 3) select and the (2, 15) IFO
login message, both taken from the client binary — the select
is live-acknowledged, the entry stream is not yet observed
(PLAYER.md has the details and the open questions).
