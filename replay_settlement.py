#!/usr/bin/env python3
"""Replay the epoch 329 settlement, as paid and with the v0.2.14 guardian rule.

1. Replica: the settlement port must reproduce rewarded_coins for every
   participant exactly (ngonka).
2. Corrected: confirmation weights from replay_cpoc.py "fixed" mode, and
   participants that stay above alpha under that rule set back to ACTIVE.
   Loss = corrected reward - paid reward, per address.

Run replay_cpoc.py first.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))
import settlement  # noqa: E402


def load(rel):
    with open(os.path.join(HERE, rel)) as f:
        return json.load(f)


def main():
    snap = load("data/settlement_329.json")
    deleg = load("data/delegation_snapshot_329.json")
    cpoc = load("output/cpoc_replay.json")

    paid, meta = settlement.settle(snap, deleg)
    exact = sum(1 for a, r in paid.items()
                if r["reward_ngonka"] == int((snap["performance"][a].get("epochPerformanceSummary") or {})
                                             .get("rewarded_coins") or 0))
    print(f"replica vs on-chain rewarded_coins: {exact}/{len(paid)} exact")
    print(f"  fixed epoch reward {meta['fixed_epoch_reward_ngonka'] / 1e9:.9f} GNK, total weight "
          f"{meta['total_full_weight']}, power cap {meta['power_cap']}, delegation transfers "
          f"{len(deleg['transfers'])}, penalties {len(deleg['penalties'])}")
    if exact != len(paid):
        raise SystemExit("settlement port does not reproduce the chain; stopping")

    fixed_cw = cpoc["329_fixed"]["final_confirmation_weight"]
    chain_below, fixed_below = cpoc["329_chain"]["below_alpha"], cpoc["329_fixed"]["below_alpha"]
    restored = sorted(a for a in chain_below if a not in fixed_below)
    cf = copy.deepcopy(snap)
    for v in cf["parent"]["validation_weights"]:
        a = v["member_address"]
        if a in fixed_cw:
            v["confirmation_weight"] = str(fixed_cw[a])
    corrected, cmeta = settlement.settle(cf, deleg, status_override={a: "ACTIVE" for a in restored})

    rows = []
    for a in paid:
        d = corrected[a]["reward_ngonka"] - paid[a]["reward_ngonka"]
        if d:
            rows.append({"address": a, "paid_ngonka": paid[a]["reward_ngonka"],
                         "corrected_ngonka": corrected[a]["reward_ngonka"], "loss_ngonka": d,
                         "excluded_on_chain": a in chain_below})
    rows.sort(key=lambda r: -r["loss_ngonka"])
    print("restored to ACTIVE:", restored)
    for r in rows:
        print(f"  {r['address']}  paid {r['paid_ngonka'] / 1e9:>16.9f}  corrected {r['corrected_ngonka'] / 1e9:>16.9f}"
              f"  loss {r['loss_ngonka'] / 1e9:>15.9f}")
    total = sum(r["loss_ngonka"] for r in rows)
    print(f"total loss {total / 1e9:.9f} GNK; no address is worse off: {all(r['loss_ngonka'] > 0 for r in rows)}")
    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    with open(os.path.join(HERE, "output", "settlement_replay.json"), "w") as f:
        json.dump({"replica_exact": f"{exact}/{len(paid)}", "paid_meta": meta, "corrected_meta": cmeta,
                   "restored": restored, "losses": rows, "total_loss_ngonka": total}, f, indent=1)
    with open(os.path.join(HERE, "output", "losses.csv"), "w") as f:
        f.write("address,paid_ngonka,corrected_ngonka,loss_ngonka\n")
        for r in rows:
            f.write(f"{r['address']},{r['paid_ngonka']},{r['corrected_ngonka']},{r['loss_ngonka']}\n")


if __name__ == "__main__":
    main()
