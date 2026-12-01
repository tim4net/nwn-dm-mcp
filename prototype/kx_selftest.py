#!/usr/bin/env python3
"""In-process self-test of the old-LibHydrogen XX handshake harness.

Runs a full client<->server hydro_kx_XX exchange in memory and checks
that both sides derive mirrored session keys and learn each other's
static public keys. No network, no game secrets involved.
"""
import hydrogen


def main():
    hydrogen.load()
    c_pk, c_sk = hydrogen.keygen()
    s_pk, s_sk = hydrogen.keygen()
    client = hydrogen.XXClient(c_pk, c_sk)
    server = hydrogen.XXServer(s_pk, s_sk)

    p1 = client.packet1()
    assert len(p1) == 32, len(p1)
    p2 = server.answer(p1)
    assert len(p2) == 80, len(p2)
    p3 = client.finish(p2)
    assert len(p3) == 48, len(p3)
    server.finish(p3)

    assert client.peer_static_pk == s_pk, "client learned wrong server pk"
    assert server.peer_static_pk == c_pk, "server learned wrong client pk"
    c_rx, c_tx = client.session
    s_rx, s_tx = server.session
    assert c_rx == s_tx and c_tx == s_rx, "session keys do not mirror"
    print("XX self-test PASS: packets 32/80/48, session keys mirrored, "
          "static keys exchanged")


if __name__ == "__main__":
    main()
