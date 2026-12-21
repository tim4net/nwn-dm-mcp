#!/usr/bin/env python3
"""In-process self-test of the old-LibHydrogen XX handshake harness.

Checks survive python -O: failures raise SystemExit with a named,
value-free reason instead of assert. PASS requires a secretbox
roundtrip in both directions plus tamper rejection, not just
mirrored session keys (#452 class 8).
"""
import hydrogen

CTX = b"selftest"


def _check(cond, reason):
    if not cond:
        raise SystemExit("XX self-test FAIL: " + reason)


def _run():
    hydrogen.load()
    c_pk, c_sk = hydrogen.keygen()
    s_pk, s_sk = hydrogen.keygen()
    _check(c_pk != s_pk and c_sk != s_sk, "keypairs not distinct")
    _check(any(c_pk) and any(s_pk), "public key all zero")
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
    _check(any(c_rx) and any(c_tx), "session key all zero")
    _check(c_rx != c_tx, "rx and tx keys not distinct")
    # Secretbox witness both directions.
    msg = b"kx selftest secretbox witness"
    cipher = hydrogen.secretbox_encrypt(msg, 7, CTX, c_tx)
    _check(hydrogen.secretbox_decrypt(cipher, 7, CTX, s_rx) == msg,
           "client-to-server secretbox roundtrip")
    cipher2 = hydrogen.secretbox_encrypt(msg, 8, CTX, s_tx)
    _check(hydrogen.secretbox_decrypt(cipher2, 8, CTX, c_rx) == msg,
           "server-to-client secretbox roundtrip")
    # Tamper and wrong-key rejection.
    bad = bytearray(cipher); bad[-1] ^= 1
    for label, blob, key in (("tampered cipher", bytes(bad), s_rx),
                             ("wrong key", cipher, c_rx)):
        try:
            hydrogen.secretbox_decrypt(blob, 7, CTX, key)
        except Exception:
            continue
        raise SystemExit("XX self-test FAIL: " + label + " accepted")
    print("XX self-test PASS: packets 32/80/48, session keys mirrored, "
          "static keys exchanged, secretbox roundtrip both ways, "
          "tamper rejected")


def main():
    try:
        _run()
    except SystemExit:
        raise
    except Exception as exc:
        raise SystemExit("XX self-test FAIL: " + type(exc).__name__) from None


if __name__ == "__main__":
    main()
