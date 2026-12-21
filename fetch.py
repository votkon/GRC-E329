#!/usr/bin/env python3
"""Fetch every chain input used by the E329 replays into data/.

Needs GONKA_REST and GONKA_RPC (see README). Host inference URLs are removed
from the stored participant records; nothing else is altered.
"""
import concurrent.futures as cf
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
import chain  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
KIMI = "moonshotai/Kimi-K2.6"
SETTLE_329 = 5_090_385 + 280      # epoch 330 PoC start + 280 = settlement of epoch 329
MAIN_POC_329 = 5_074_994          # epoch 329 PoC start
GUARDIAN_HEIGHT = 5_076_150


def save(rel, obj):
    p = os.path.join(DATA, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(obj, f)


def stage(epoch, trigger, height, with_after=True):
    d = f"rounds/{epoch}_{trigger}"
    for name, path in [("snap", f"/poc_validation_snapshot/{trigger}"),
                       ("commits", f"/all_poc_v2_store_commits/{trigger}"),
                       ("wd", f"/all_mlnode_weight_distributions/{trigger}"),
                       ("val", f"/poc_v2_validations_for_stage/{trigger}"),
                       ("pres", "/preserved_nodes_snapshot"),
                       ("eg_before", f"/epoch_group_data/{epoch}")]:
        save(f"{d}/{name}.json", chain.inf(path, height))
    if with_after:
        save(f"{d}/eg_after.json", chain.inf(f"/epoch_group_data/{epoch}", height + 1))
    save(f"{d}/ap.json", chain.active_participants(epoch, height))
    print("fetched", d)


def main():
    # confirmation PoC rounds of epochs 328 and 329; each is evaluated at trigger + 281
    for e in (328, 329):
        ev = chain.inf(f"/confirmation_poc_events/{e}", 5_090_384)
        save(f"cpoc_events_{e}.json", ev)
        for x in ev["events"]:
            t = int(x["trigger_height"])
            stage(e, t, t + 280)
    # epoch 329 main PoC (weights for the epoch are formed from it)
    stage(329, MAIN_POC_329, MAIN_POC_329 + 290, with_after=False)

    enabled, ops = chain.genesis_guardians(GUARDIAN_HEIGHT)
    save("guardians.json", {"height": GUARDIAN_HEIGHT, "enabled": enabled, "operators": ops,
                            "accounts": [chain.rehrp(a, "gonka") for a in ops]})
    save("params_329.json", chain.inf("/params", GUARDIAN_HEIGHT))

    # Kimi model group per epoch, around the incident
    groups = {}
    for e in range(325, 334):
        root = chain.inf(f"/epoch_group_data/{e}")["epoch_group_data"]
        try:
            sub = chain.inf(f"/epoch_group_data/{e}?model_id=" + urllib.parse.quote(KIMI, safe=""))["epoch_group_data"]
        except Exception:
            sub = {}
        groups[e] = {"poc_start": root["poc_start_block_height"], "models": root.get("sub_group_models"),
                     "network_weight": sum(int(v["weight"]) for v in root["validation_weights"]),
                     "kimi_members": {v["member_address"]: int(v["weight"]) for v in sub.get("validation_weights") or []},
                     "kimi_scale": [s["weight_scale_factor"] for s in root.get("confirmation_weight_scales") or []
                                    if s["model_id"] == KIMI]}
    save("kimi_groups.json", groups)

    # settlement inputs for epoch 329, one block before settlement
    h = SETTLE_329 - 1
    g = chain.inf("/epoch_group_data/329", h)["epoch_group_data"]
    snap = {"epoch": 329, "settle_height": SETTLE_329, "state_height": h,
            "params": chain.inf("/params", h)["params"], "parent": g,
            "subgroups": {m: chain.inf("/epoch_group_data/329?model_id=" + urllib.parse.quote(m, safe=""), h).get("epoch_group_data")
                          for m in g.get("sub_group_models") or []}}
    addrs = [v["member_address"] for v in g["validation_weights"]]
    with cf.ThreadPoolExecutor(8) as ex:
        parts = list(ex.map(lambda a: chain.inf(f"/participant/{a}", h), addrs))
        perf = list(ex.map(lambda a: chain.inf(f"/epoch_performance_summary/329/{a}", SETTLE_329 + 5), addrs))
    for p in parts:
        p["participant"].pop("inference_url", None)
    snap["participants"] = dict(zip(addrs, parts))
    snap["performance"] = dict(zip(addrs, perf))
    snap["excluded"] = chain.inf("/excluded_participants/329", h)
    save("settlement_329.json", snap)
    save("delegation_snapshot_329.json", chain.delegation_snapshot(h))
    print("done")


if __name__ == "__main__":
    main()
