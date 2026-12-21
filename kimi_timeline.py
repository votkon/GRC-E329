#!/usr/bin/env python3
"""Kimi-K2.6 around epoch 329: model group per epoch, and the epoch 329 main PoC
votes under the same 2/3-of-network rule (voting powers from the epoch 328 set)."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
KIMI = "moonshotai/Kimi-K2.6"


def load(rel):
    with open(os.path.join(HERE, rel)) as f:
        return json.load(f)


def main():
    groups = load("data/kimi_groups.json")
    prev = None
    print("epoch  poc_start  Kimi members  Kimi weight  network weight  Kimi scale  models")
    for e in sorted(groups, key=int):
        g = groups[e]
        mem = g["kimi_members"]
        sc = g["kimi_scale"][0] if g["kimi_scale"] else None
        scale = f"{int(sc['value']) * 10 ** int(sc['exponent']):g}" if sc else "-"
        print(f"{e:>5}  {g['poc_start']:>9}  {len(mem):>12}  {sum(mem.values()):>11}  {g['network_weight']:>14}  {scale:>10}  {len(g['models'] or [])}")
        if prev is not None:
            left, joined = sorted(set(prev) - set(mem)), sorted(set(mem) - set(prev))
            if left or joined:
                print(f"        left: {left}\n        joined: {joined}")
        prev = mem

    d = os.path.join("data", "rounds", "329_5074994")
    snap = load(os.path.join(d, "snap.json"))["snapshot"]
    vp = {m["model_id"]: {x["address"]: int(x["voting_power"]) for x in m["voting_powers"]} for m in snap["model_voting_powers"]}
    two = int(snap["total_network_weight"]) * 2 // 3
    print(f"\nepoch 329 main PoC: network weight {snap['total_network_weight']}, threshold {two}, "
          f"Kimi voting power {sum(vp[KIMI].values())}")
    for e in load(os.path.join(d, "val.json"))["poc_validation"]:
        if e["model_id"] != KIMI:
            continue
        valid = sum(vp[KIMI][v["validator_participant_address"]] for v in e["poc_validation"]
                    if v["validator_participant_address"] in vp[KIMI] and int(v["validated_weight"]) > 0)
        print(f"  {e['participant']}: valid {valid} -> {'pass' if valid > two else 'below threshold'}")


if __name__ == "__main__":
    main()
