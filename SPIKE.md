# NWN:EE DM Protocol Spike — Findings

**Date:** 2026-12-01
**Target:** a disposable test server (Docker) on UDP 5122 running
a scratch module (test server only — the live server on
UDP 5121 was never contacted; the prototype code refuses port 5121).
**Client under study:** GOG NWN:EE 8193.37.17 (`.26c6e573`) Linux
build, `nwmain-linux`, driven by command-line direct connect.
**Verdict: SUPERSEDED — see AUTH.md.** The follow-up session
(2026-12-01) cracked the full login construction: EncryptString
is MD5, GenerateCommunityNameResponse is
md5hex(md5hex(in1) + in2), the BNVS slot mapping is
s1↔ch2 / s2↔ch3 / s3↔ch1, the BNCS trailing field is a
secretbox "platform specific identifier" under a never-written
(zero) key, and the frame checksum is the low 16 bits of the
raw reflected CRC-32 over frame[3:]. The prototype now logs in
from scratch and holds an in-world DM session ≥ 60 s (gate
passed repeatedly). Two §6-era claims below are wrong and are
corrected in AUTH.md: the BNCS offset table at [6:14], and the
"auth string" characterization of the trailing field. One
finding contradicts a §7-era belief: the settings-sync flood is
NOT optional — without it the server never sends the character
message. Original verdict text preserved below for the record.

**Original verdict: PARTIAL** — the session layer is fully reversed and
reproduced live by an independent Python client; the login is
blocked at exactly one step, the BNVS challenge-response
construction (plus its sibling, the BNCS auth string), both of
which are small, symbol-located client functions that remain to be
finished. Details and evidence below.

No secrets appear in this document. The CD key is referred to only
via its public key id (a non-secret value the client broadcasts in
cleartext polls; see §3). DM/player passwords are described as
present/absent and by their observable effects, never by value.
Challenge/response values and session keys from captures are
auth-hash material and are likewise omitted.

---

## 1. Method

1. **Recon.** Spike container confirmed up (2 h at recon time),
   UDP 5122 published, DM password set (value read from container
   config, never recorded). Host-side `tcpdump -i any udp port 5122`
   on the server host sees the traffic (containers are
   host-network visible via the podman bridge).
2. **Capture.** A real DM client was launched from a second
   host on the LAN (`nwmain-linux -dmc +connect <test-server>:5122
   +password <file>`), held ~3 minutes, closed cleanly.
   Server log: `<account> (<public-id>) Joined as Game Master 2`
   15:25:23 UTC, clean leave 15:28:42 UTC.
   Pcap: `captures/dm-login-spike-2026-12-01.pcap` (98,397 B,
   md5 `8beed29aef96a83b3f63d1555c336ddd`, 767 unique datagrams
   after de-duplicating `tcpdump -i any` doubles).
3. **Crypto boundary hooks (Frida).** Packet dissection alone
   stalls at the encryption layer, so the real client was run under
   Frida with hooks on `hydro_secretbox_encrypt` /
   `hydro_secretbox_decrypt` (exported symbols in the non-stripped
   binary), logging every net-layer plaintext during real DM and
   player logins — the same technique Synacktiv used. Rigs:
   `prototype/frida_dump.py`, `prototype/frida_strings.py`.
4. **Binary RE.** `nwmain-linux` is a 26 MB PIE with a full symbol
   table (~40,500 symbols). All protocol functions cited below were
   located by name (`CNetLayerInternal::*`, `NWCrypto::*`,
   `CMstNetLayer::*`, `CExoEncrypt::*`).
5. **Independent prototype.** `prototype/hydrogen.py` (ctypes over a
   locally built pre-overhaul LibHydrogen), `prototype/live_probe.py`,
   `prototype/dm_client.py`. Run from a host with direct UDP to the
   spike; a proxied-egress VM cannot do this.

---

## 2. Layer 0 — cleartext polling (unauthenticated)

Before and during a session the client polls the server in
cleartext UDP (~1 Hz, continuing while connected):

| Packet | Dir | Size | Contents |
|---|---|---|---|
| `BNES` | C→S | 18 B | probe (2 varying bytes + zero padding) |
| `BNER` | S→C | ~30 B | server name string |
| `BNXI` | C→S | 46 B | account name, public CD key id, build TLV (`8193` / `37` / `17` / `26c6e573`) |
| `BNXR` | S→C | 147 B | module name, NWSync URL, full version string `8193.37.17.26c6e573.S.11.0.RX` |
| `BNLM` | C→S | small | carries a counter byte decrementing 03→00 across polls |
| `BNLR` | S→C | small | reply |

These match the community documentation in niv's neverwinter.nim
network notes (BNES/BNER, BNXI/BNXR, BNDS/BNDR, BNLM/BNLR).

## 3. Identity facts

- **Public CD key id**: 8 characters = every second character of
  the CD key, characters 2–16 (per the NWNWiki "CD key" page). It
  is public — sent in cleartext in BNXI — and is how the server
  log names a join: `<account> (<public-id>)`.
- The **full CD key never appears on the wire** in any capture:
  not in the pcap, not in any decrypted plaintext. Only the public
  id and key-derived hash material (BNCS/BNVS, §5) cross.

## 4. Layer 1 — key exchange (BNK1..BNK4)

| Packet | Dir | Wire size | Body |
|---|---|---|---|
| `BNK1` | C→S | 36 B | sig + 32 B |
| `BNK2` | S→C | 84 B | sig + 80 B |
| `BNK3` | C→S | 52 B | sig + 48 B |
| `BNK4` | S→C | 8 B | sig + 4 B little-endian session id |

The body sizes 32/80/48 identify the algorithm exactly:
**LibHydrogen `hydro_kx_XX` in its pre-overhaul API** — the packet
sizes of libhydrogen commit `850c6bd` (2019-11-22). The next commit
(`cf8b2bc`, 2019-11-23, "Overhaul the key exchange API") changed
them to 48/96/64 and is **not** wire-compatible with the game; a
stock modern libhydrogen build cannot talk to NWN:EE.

Two non-obvious findings, both verified live:

- **The PSK must be NULL**, not 32 zero bytes. With zeros,
  `hydro_kx_xx_3` rejects the server's packet2; with NULL the
  exchange verifies. (In libhydrogen, a NULL PSK selects a distinct
  unkeyed handshake-hash mode.)
- **No static-key registration**: the spike accepted a fresh random
  client static keypair with no prior enrolment at the kx layer.

`prototype/kx_selftest.py` (in-process XX exchange) passes, and
`prototype/live_probe.py` completed the full BNK exchange against
the spike: BNK2 verified, BNK4 received, session id
assigned, rx/tx session keys derived. The server's static public
key is a fixed 32-byte value (recorded in the spike working notes,
not a secret — it is the server's kx identity).

Binary evidence: the client exports `hydro_kx_xx_1..4`;
`NWCrypto::Encrypt` wraps `hydro_secretbox_encrypt`; the four
8-byte contexts are `.bss` objects read from a live client:
**KX_CONTEXT = `master\0\0`, SIGNING_CONTEXT = `master\0\0`,
SECRETBOX_CONTEXT = `master\0\0`, PLAYER_CONTEXT = `player\0\0`**.

## 5. Layer 2 — session transport

After BNK4, every datagram is:

```
0x49 | session-id (4 B, LE, from BNK4) | hydro_secretbox ciphertext
```

- Cipher: `hydro_secretbox` (HEADERBYTES 36), **msg_id = 0**,
  key = the kx session key (tx for client→server, rx for
  server→client), **ctx = `player\0\0`** for game traffic. (The
  client's separate masterserver channel — `BMST`/`BMCI` messages
  reporting connect intent, incl. target IP/port and the public
  key id — uses ctx `master\0\0` and the masterserver's keys; it
  is not needed to join a direct-connect server.)
- The server sends **nothing** after BNK4 until the client sends
  its first encrypted frame (verified: a 15 s silent listen got 0
  packets). The real client's first application packet follows
  BNK4 by ~1 s.
- Wire size check: idle heartbeat datagrams are 53 B
  = 5 (header) + 36 (secretbox overhead) + 12 (frame plaintext).

## 6. Layer 3 — the login inside the channel (BNCS/BNCR/BNVS/BNVR)

EE does **not** use the 2004-era cleartext BNCS login (Auriemma's
writeup): the whole BN* login sequence travels **inside** the
encrypted session as raw (unframed) plaintexts, in this order:

### BNCS — client → server, 126 B

| Offset | Field |
|---|---|
| 0–3 | `BNCS` |
| 4–5 | 2 bytes, vary per run |
| 6–7 | build major, u16 LE = 8193 |
| 8–10 | constant `20 00 00` |
| 11–13 | constant `03 00 00` |
| 14–17 | 4-byte client random, per run |
| 18 | u8 length + **account name** |
| — | u8 length + **public CD key id** (8 chars) |
| — | constant `00 0b` |
| — | **auth string**: 73 chars, `H` + 72 hex (see below) |
| — | build minor, u32 LE = 37 |
| — | u8 length + git hash string `26c6e573` |
| — | build minor, u32 LE = 17 |

The **auth string** is the password-bearing field. Established
experimentally (three real-client runs: correct password / no
password / wrong password, BNCS diffed byte-by-byte):

- It is 73 chars with a constant `H` prefix in every run.
- **No 16-char segment repeats between any two runs** — it embeds
  per-run randomness, so it cannot be replayed across runs *as a
  construction* (but see the replay note in §9).
- It changes when the password changes or is omitted.
- In the binary it is the third `CExoString` parameter of
  `CNetLayerInternal::SendBNCSMessage`, and its construction path
  runs through `CExoEncrypt::EncryptString`.

### BNCR — server → client, ~73–106 B

`BNCR` + a `P ` marker + the server's challenges as **32-char hex
strings separated by spaces** (three in the DM captures; count/size
vary). Each challenge is 16 bytes hex-encoded.

### BNVS — client → server, ~80–113 B

`BNVS` + constant `50 01 28` + public CD key id + the responses —
one 32-char hex string per challenge, space-separated. The
responses are built by
**`CMstNetLayer::GenerateCommunityNameResponse`**, which uses
`CExoEncrypt::EncryptString` and string concatenation (confirmed in
disassembly). Plain constructions were tested against a captured
(challenge, response) pair and **do not match**: MD5(challenge‖key)
and MD5(key‖challenge), over raw and hex challenge forms, with the
key in six common formats (as-stored, dashes stripped, upper/lower
case). Finishing this function is the spike's one remaining RE
task; it is small and fully symbol-located.

### BNVR — server → client, verdict

- **Success:** 21 B, byte 4 = `0x41`, followed by version fields
  echoing the build (37 / git hash / 17).
- **Rejection:** 6 B: `BNVR` + `R` (0x52) + code byte.
  Observed code **0x03 = bad password** (wrong-password run).

### Password enforcement (spike server, stock EE behaviour)

- Correct password → BNVR success, session proceeds, server logs
  the Game Master join.
- **No password** → client still sends BNCS/BNVS (CD-key auth is
  password-independent), then the server **silently drops** the
  session: no BNVR at all.
- **Wrong password** → BNVR rejection `R` 0x03, no join.

So both factors are enforced server-side: the CD-key
challenge-response (BNVS) and the password material in BNCS.

## 7. Layer 4 — frames and messages (post-login)

After BNVR success, traffic switches to framed messages. A frame
plaintext is:

| Offset | Field |
|---|---|
| 0 | magic `0x4D` |
| 1–2 | checksum (see open item below) |
| 3–4 | frame id, u16 **BE**, incrementing per sender |
| 5–6 | ack: last frame id received from the peer, u16 BE (`0xFFFF` = none yet) |
| 7 | type/flags: `0x0A` DATA (login phase), `0x4A` DATA (in-world phase), `0x10` control/ack, `0x50` keepalive variant |
| 8–9 | `00 01` in DATA frames, `00 00` in control frames |
| 10 | `00` |
| 11 | length of the first message in the payload |
| 12… | payload: one or more concatenated messages |

A **message** is: `[dir][major][minor][u32 LE length]` + body,
where `dir` is `p` (0x70) client→server or `P` (0x50)
server→client, and the length counts everything after the dir
byte. Payloads are **not** compressed at these sizes (the settings
and status messages below are raw); the binary does contain a
compression path (`CNetLayerInternal::UncompressMessage`, zlib,
uncompressed size in the first 4 bytes of the frame data) that
presumably engages for large messages.

**Open item — frame checksum.** Bytes 1–2 are not CRC-16
CCITT-FALSE / XMODEM / KERMIT / ARC / MODBUS / USB / X25 over the
frame-minus-checksum, header+payload, or payload-only ranges
(all tested against 117 captured frames). Synacktiv's writeup
describes a CRC in this position; pinning the exact variant/range
needs one more RE pass over `CNetLayerWindow::PacketizeMessages`.
This blocks *building* frames, not parsing them.

**Keepalive cadence.** In steady state the peers exchange 12-byte
control frames (53 B on the wire) roughly every **2 s**,
ping-pong: neither side stays silent. A held session must answer
control frames and ack DATA frames (ack field above) or the peer
will drop it.

**What the real DM client sends after BNVR** (in order, from the
Frida plaintext log):

1. Three tiny requests: `p 01 00`, `p 11 01`, `p 31 01` (3 B each).
2. A flood of **settings-sync messages** (69 in the capture):
   `p 36 01` + serialized key/value pairs uploading the client's
   own settings (`ui.tooltip-delay`, `ui.scale`,
   `graphics.lighting.enhanced`, …). These look optional for login
   completion — they are the client's settings.toml sync, not
   auth — but that has not been proven by omission yet.
3. Nothing else. There is **no major-2 "Login" message** and no
   separate password message in EE; §6 is the whole login.

**What the server sends back:**

1. `P 01 03` **ServerStatus** (125 B for a DM): carries the
   NWSync content hash (32-hex) and the NWSync URL — the client
   must hold that content.
2. `P 31 03` **character message** (50 B): the DM avatar's name
   and portrait resref — the DM is then in-world. Server log:
   `Joined as Game Master 2`.

Chat was not exercised in the DM capture (the client sat idle), so
the chat message's major/minor is not yet identified from our own
traffic; the message taxonomy (Chat is its own major category) is
documented by Synacktiv. Identifying it is a first task once a
prototype session can be held — the spike server log prints chat,
which makes it directly testable.

## 8. Player login vs DM login (comparative capture)

One player direct-connect (same client, no `-dmc`) was captured
the same way on 2026-12-01; server log: `<account> (<public-id>) Joined
as Player 2`, 15:54:07 UTC. A second player session (another
client) is also visible inside the DM pcap for cross-checking.

**Identical:** everything through BNVR — polling, BNK exchange,
secretbox transport, BNCS (same 126 B size; the DM/player
distinction and which password applies are data inside the
established fields, not a different packet shape), BNCR/BNVS,
frame layer, keepalives, the settings flood, and the same three
tiny post-BNVR requests.

**Different:**

| Aspect | DM login | Player login |
|---|---|---|
| ServerStatus `P 01 03` | 125 B | **183 B** (extra player-side fields, incl. character/module data) |
| Character step | `P 31 03` (50 B) puts the DM avatar in-world immediately | Same `P 31 03`, then the client sends **`p 11 03`** (25 B, enter-world/confirm) |
| Post-entry traffic | none (idle keepalives) | server streams **~2.9 KB of area data** (3 × ~948 B frames + 86 B) |
| Server log | `Joined as Game Master N` | `Joined as Player N` |

In short: one shared session/auth protocol; the flows diverge
only after the character message, where a player explicitly
confirms entry and is streamed the area, while a DM is placed
directly.

## 9. Prototype status and evidence

Implemented and **live-verified against the spike**:

- `prototype/hydrogen.py` — old-API libhydrogen via ctypes
  (build recipe in its docstring; the library itself is a local
  build artifact, not vendored).
- `prototype/kx_selftest.py` — in-process XX exchange: PASS
  (packet sizes 32/80/48, mirrored session keys).
- `prototype/live_probe.py` — full BNK handshake from scratch:
  PASS (BNK4 + session id; e.g. session `1aa062ad` on the silent
  session probe, which also established the "server waits for the
  client's first frame" behaviour).
- `prototype/dm_client.py` — consolidated client: handshake +
  BNCS + BNCR, with the two auth constructions stubbed at clean
  seams. Live run 2026-12-01: fresh handshake OK, **replayed BNCS
  accepted** (the server does not bind BNCS to the kx session or
  to per-run freshness), fresh BNCR received (106 B, 3 challenges).
  It stops at `community_name_response()` by design.
- `prototype/dissect_pcap.py` — pcap parser used for §2/§4/§5.
- `prototype/frida_dump.py`, `prototype/frida_strings.py` — the
  crypto-boundary and string-tracing rigs used for §6/§7.

**Gate check** (login + 60 s hold, server log join): **not met.**
The prototype cannot yet answer a fresh BNCR, so it cannot reach
the in-world phase where the hold would be demonstrated. The
60 s hold itself is expected to be mechanical once login passes:
answer control frames ~2 s, ack DATA frames — both formats are
fully dissected above except the frame checksum (§7).

## 10. Next steps — RESOLVED 2026-12-01 (see AUTH.md)

1. ~~Finish `GenerateCommunityNameResponse`~~ — **done**:
   md5hex(md5hex(in1) + in2), oracle-verified; BNVS + BNCS/PSI
   constructions solved (AUTH.md §2–4).
2. ~~Frame checksum~~ — **done**: low 16 bits of the raw
   reflected CRC-32 (init 0, no final XOR) over frame[3:],
   big-endian at [1:3]; 108/108 captured frames matched
   (AUTH.md §5).
3. ~~Prove the settings flood is optional~~ — **it is not**:
   omission blocks the character message; flood required
   (AUTH.md §6). Minimal sufficient subset still open.
4. **Chat**: construction identified statically (9, 14; no
   total-length field) and implemented, but delivery could not
   be confirmed — the spike server logs no client chat and key
   auth blocks a fabricated witness (AUTH.md §7). Still open.
5. ~~Hold test~~ — **done**: 68–80 s in-world holds across gate
   runs (AUTH.md §6). A 10-min hold remains a good MCP-phase
   check.

## 11. Wrapping it as an MCP server (plan)

Shape: a Python MCP server whose session core is `dm_client.py`
grown up, holding one persistent DM connection to a configured
server (host/port/password/CD key from env or a secrets store —
never in the repo).

- **Presence/chat over the wire** (this protocol work):
  `dm_say` (chat message once §10.4 lands), `dm_who`
  (player-list messages), connection keepalive owned by the
  session core.
- **DM actions server-side, not wire-side**: our persistent world
  already runs a DB-queue bridge (`dm_voice_queue` pattern: the
  MCP server writes a row; a server-side NWScript/NWNX consumer
  executes it in-engine). Route `dm_jump`, `dm_spawn`,
  `dm_freeze`, `dm_inspect` through that bridge rather than
  reverse-engineering the DM action messages — it is more robust,
  works even where the wire protocol is version-sensitive, and
  matches how DM voice already works in this world.
- **Open-source hygiene**: no server names, keys, passwords, or
  capture files with real auth material in the repo; the pcap in
  `captures/` contains only encrypted session traffic plus
  cleartext polls naming the test module, and is kept out of any
  future public tree regardless. Protocol constants and the
  libhydrogen pin are documented (this file) so others can
  reproduce the build.

## 12. Citations

- Synacktiv, *Exploiting Neverwinter Nights* (2024) —
  synacktiv.com. Frame/message layer taxonomy, compression, and
  the Frida-on-crypto-boundary technique.
- niv, neverwinter.nim network documentation — BNES/BNER,
  BNXI/BNXR, BNDS/BNDR, BNLM/BNLR polling formats.
- NWNWiki, "CD key" — public key id derivation.
- Luigi Auriemma, NWN fake-players writeup (2004) — the legacy
  cleartext BNCS/BNVS login; EE's direct-connect does **not** use
  it (no cleartext BNCS exists in EE captures), but the BNVS
  three-challenge shape descends from it.
- LibHydrogen (jedisct1/libhydrogen) — commit `850c6bd`
  (2019-11-22) is the wire-compatible API; `cf8b2bc` (2019-11-23)
  is the overhaul that breaks compatibility.
- The `nwmain-linux` binary itself (8193.37.17): symbol table and
  disassembly of `CNetLayerInternal`, `NWCrypto`,
  `CMstNetLayer`, `CExoEncrypt` — primary source for §4–§7.

## 13. File inventory

```
captures/
  dm-login-spike-2026-12-01.pcap   real DM login, 3m19s session
prototype/
  hydrogen.py        pre-overhaul libhydrogen ctypes wrapper
  kx_selftest.py     in-process XX exchange test (PASS)
  live_probe.py      live BNK handshake probe (PASS)
  session_probe.py   handshake + silent-listen probe
  dm_client.py       consolidated client (BNCS replay -> BNCR)
  dissect_pcap.py    pcap parser
  frida_dump.py      secretbox plaintext dumper (DM/player modes)
  frida_strings.py   auth-string construction tracer (redacting)
SPIKE.md             this file
README.md            project overview
```
