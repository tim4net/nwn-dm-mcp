#!/usr/bin/env python3
"""In-process self-test of the old-LibHydrogen XX handshake harness.

Checks survive python -O: failures raise SystemExit with a named,
value-free reason instead of assert.
"""
import hydrogen


def _check(cond, reason):
    if not cond:
        raise SystemExit("XX self-test FAIL: " + reason)


def main():
    hydrogen.load()
    c_pk, c_sk = hydrogen.keygen()
    s_pk, s_sk = hydrogen.keygen()
    client = hydrogen.XXClient(c_pk, c_sk)
    server = hydrogen.XXServer(s_pk, s_sk)
    p1 = client.packet1(); _check(len(p1) == 32, "packet1 length")
    p2 = server.answer(p1); _check(len(p2) == 80, "packet2 length")
    p3 = client.finish(p2); _check(len(p3) == 48, "packet3 length")
    server.finish(p3)
    _check(client.peer_static_pk == s_pk, "client peer pk mismatch")
    _check(server.peer_static_pk == c_pk, "server peer pk mismatch")
    c_rx, c_tx = client.session
    s_rx, s_tx = server.session
    _check(c_rx == s_tx and c_tx == s_rx, "session keys do not mirror")
    print("XX self-test PASS: packets 32/80/48, session keys mirrored, "
          "static keys exchanged")


if __name__ == "__main__":
    main()
