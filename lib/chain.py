"""Chain access and small decoders shared by the E329 scripts.

Point the scripts at any Gonka archive node (full history from epoch 328 on):
    export GONKA_REST=http://<archive-node>:1317
    export GONKA_RPC=http://<archive-node>:26657
Fetching is only needed to refresh data/; the replays run from the cached files.
"""
import base64
import json
import os
import struct
import urllib.parse
import urllib.request


def _env(name):
    v = os.environ.get(name)
    if not v:
        raise SystemExit(f"set {name} to an archive node endpoint (see README)")
    return v.rstrip("/")


def rest(path, height=None):
    headers = {"x-cosmos-block-height": str(height)} if height else {}
    rq = urllib.request.Request(_env("GONKA_REST") + path, headers=headers)
    with urllib.request.urlopen(rq, timeout=300) as r:
        return json.load(r)


def inf(path, height=None):
    return rest("/productscience/inference/inference" + path, height)


def rpc(path):
    with urllib.request.urlopen(_env("GONKA_RPC") + path, timeout=300) as r:
        return json.load(r)


def raw_store(key: bytes, height: int) -> bytes:
    """Raw read from the inference module store via abci_query."""
    q = urllib.parse.quote('"/store/inference/key"')
    r = rpc(f"/abci_query?path={q}&data=0x{key.hex()}&height={height}")["result"]["response"]
    return base64.b64decode(r["value"]) if r.get("value") else b""


def varint(b, i):
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7F) << s
        s += 7
        if x < 0x80:
            return r, i


def fields(b):
    i, out = 0, []
    while i < len(b):
        k, i = varint(b, i)
        f, wt = k >> 3, k & 7
        if wt == 0:
            v, i = varint(b, i)
        elif wt == 2:
            n, i = varint(b, i)
            v, i = b[i:i + n], i + n
        elif wt == 1:
            v, i = b[i:i + 8], i + 8
        elif wt == 5:
            v, i = b[i:i + 4], i + 4
        else:
            raise ValueError(wt)
        out.append((f, v))
    return out


def active_participants(epoch: int, height: int):
    """ActiveParticipants (activeparticipants.proto): index, models, ml_nodes[].poc_weight."""
    data = raw_store(b"ActiveParticipants/value/" + struct.pack(">Q", epoch) + b"/", height)
    parts = []
    for f, v in fields(data):
        if f != 1:
            continue
        p = {"models": [], "ml": []}
        for f2, v2 in fields(v):
            if f2 == 1:
                p["index"] = v2.decode()
            elif f2 == 5:
                p["models"].append(v2.decode())
            elif f2 == 7:
                arr = []
                for f3, v3 in fields(v2):
                    if f3 == 1:
                        n = {"poc_weight": 0}
                        for f4, v4 in fields(v3):
                            if f4 == 1:
                                n["node_id"] = v4.decode()
                            elif f4 == 3:
                                n["poc_weight"] = v4
                        arr.append(n)
                p["ml"].append(arr)
        parts.append(p)
    return parts


def genesis_guardians(height: int):
    """GenesisOnlyParams fields 13 (enabled) and 16 (guardian operator addresses)."""
    enabled, addrs = False, []
    for f, v in fields(raw_store(b"GenesisOnlyData/value/\x00", height)):
        if f == 13:
            enabled = bool(v)
        elif f == 16:
            addrs.append(v.decode())
    return enabled, addrs


def _pbdec(b):
    d = {"value": 0, "exponent": 0}
    for f, v in fields(b):
        v = v - (1 << 64) if v >= 1 << 63 else v
        d["value" if f == 1 else "exponent"] = v
    return d


def delegation_snapshot(height: int):
    """DelegationRewardTransferSnapshot, store prefix 0x6c."""
    snap = {"epoch_index": None, "transfers": [], "penalties": []}
    for f, v in fields(raw_store(b"\x6c", height)):
        if f == 1:
            snap["epoch_index"] = v
        elif f == 2:
            t = {}
            for g, x in fields(v):
                t[{1: "model_id", 2: "from", 3: "to"}.get(g, "share")] = _pbdec(x) if g == 4 else x.decode()
            snap["transfers"].append(t)
        elif f == 3:
            p = {}
            for g, x in fields(v):
                p["participant" if g == 1 else "penalty_fraction"] = x.decode() if g == 1 else _pbdec(x)
            snap["penalties"].append(p)
    return snap


# bech32, to turn guardian operator addresses (gonkavaloper...) into account addresses
_C = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _polymod(v):
    g = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    c = 1
    for x in v:
        b = c >> 25
        c = (c & 0x1FFFFFF) << 5 ^ x
        for i in range(5):
            c ^= g[i] if (b >> i) & 1 else 0
    return c


def rehrp(addr: str, hrp: str) -> str:
    data = [_C.index(x) for x in addr[addr.rfind("1") + 1:]][:-6]
    hx = [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]
    p = _polymod(hx + data + [0] * 6) ^ 1
    return hrp + "1" + "".join(_C[x] for x in data) + "".join(_C[(p >> 5 * (5 - i)) & 31] for i in range(6))
