# nwn-dm-mcp

A protocol-level Neverwinter Nights: Enhanced Edition DM client,
intended to grow into an MCP server for DM presence, chat, and
(server-side bridged) DM actions.

**Status: spike complete — verdict PARTIAL.** The session layer
(key exchange, encrypted transport, login message formats, frame
layer) is reversed and reproduced live by an independent Python
client. The login is blocked at one step — the BNVS
challenge-response construction — which is located, bounded, and
documented. See [SPIKE.md](SPIKE.md) for the full dissection,
evidence, and next steps.

## Layout

- `SPIKE.md` — protocol findings, verdict, MCP plan, citations.
- `captures/` — pcap of a real DM login against a test server
  (encrypted session traffic + cleartext polls).
- `prototype/` — the spike code: libhydrogen wrapper, handshake
  probes, the consolidated `dm_client.py`, pcap dissector, and the
  Frida rigs used to observe the real client's crypto boundary.

## Guardrails baked into the code

- The client refuses to connect to port 5121 (a live server port);
  the spike target is a dedicated test server on UDP 5122.
- No credentials, CD keys, or auth material are stored in this
  tree. Passwords and keys are runtime inputs only.

## Build note

The protocol needs LibHydrogen's **pre-overhaul** `hydro_kx_XX`
API (commit `850c6bd`, 2019-11-22); current libhydrogen is not
wire-compatible. `prototype/hydrogen.py` documents the build.
