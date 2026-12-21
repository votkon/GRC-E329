#!/usr/bin/env python3
"""Replay confirmation PoC evaluation for epochs 328 and 329 (release/v0.2.13-post8).

Ports module/confirmation_poc.go (evaluateConfirmation, foldEventReadings,
computeRatio) and module/chainvalidation.go (PoCWeightCalculator: vote filter,
2/3-of-network majority, guardian tiebreak, time normalization).

Two modes:
  chain   the guardian tiebreak sees the validations filtered to the model's
          voting powers (v0.2.13-post8 behaviour)
  fixed   the guardian tiebreak sees all validations (v0.2.14 behaviour)

"chain" must reproduce every on-chain confirmation_weight before and after
every round; "fixed" gives the weights the epoch would have had.
"""
import collections
import glob
import json
import os
from decimal import ROUND_DOWN, Decimal as D

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(HERE, "output")
POC_DEVIATION = D("0.909")             # pocDeviationCoeff
BLOCK_SEC = D("5.41")                  # expectedBlockDurationSec
ALPHA = D("0.5")                       # confirmation_poc_params.alpha_threshold


def trunc(x):
    return int(x.to_integral_value(rounding=ROUND_DOWN))


def J(d, n):
    with open(os.path.join(d, n + ".json")) as f:
        return json.load(f)


def evaluate(d, mode, guardians, epoch_params):
    snap = J(d, "snap")
    snap = snap.get("snapshot") or snap
    vp = {m["model_id"]: {x["address"]: int(x["voting_power"]) for x in m["voting_powers"]}
          for m in snap["model_voting_powers"]}
    tnw = int(snap["total_network_weight"])
    two = tnw * 2 // 3
    commits = {(c["participant_address"], c["model_id"]): c for c in J(d, "commits")["commits"]}
    wd = {(c["participant_address"], c["model_id"]): c for c in J(d, "wd")["distributions"]}
    vals = collections.defaultdict(list)
    for e in J(d, "val")["poc_validation"]:
        for v in e["poc_validation"]:
            vals[(v["participant_address"], v["model_id"])].append(v)
    eg = J(d, "eg_before")["epoch_group_data"]
    present = {m["model_id"] for m in snap["model_voting_powers"]}
    coef = {s["model_id"]: D(s["weight_scale_factor"]["value"]) * D(10) ** int(s["weight_scale_factor"]["exponent"])
            for s in eg["confirmation_weight_scales"] if s["model_id"] in present}
    trigger = int(os.path.basename(d).split("_")[1])
    ps = J(d, "pres")["snapshot"]
    pres = {}
    if int(ps.get("episode_anchor_height", 0)) == trigger:
        for m in ps["model_preserved_nodes"]:
            for p in m["participants"]:
                pres.setdefault(m["model_id"], {})[p["participant_id"]] = set(p["node_ids"])
    blocks = int(epoch_params["poc_stage_duration"]) + int(epoch_params["poc_exchange_duration"])
    norm = (D(blocks) * BLOCK_SEC / D(int(snap["exchange_end_timestamp"]) - int(snap["generation_start_timestamp"]))
            ).quantize(D("1e-18"), rounding=ROUND_DOWN)

    def weight(model_nodes):
        return sum(trunc(coef[m] * sum(model_nodes[m])) for m in sorted(model_nodes) if m in coef)

    measured, outcomes = collections.defaultdict(dict), {}
    for key in sorted(commits):
        addr, model = key
        allv, mvp = vals.get(key, []), vp.get(model, {})
        if not allv or commits[key]["count"] == 0 or key not in wd or not mvp:
            outcomes[key] = "no_votes_or_data"
            continue
        fv = [v for v in allv if v["validator_participant_address"] in mvp]
        valid = sum(mvp[v["validator_participant_address"]] for v in fv if int(v["validated_weight"]) > 0)
        invalid = sum(mvp[v["validator_participant_address"]] for v in fv if int(v["validated_weight"]) <= 0)
        if valid > two:
            ok, why = True, "valid_majority"
        elif invalid > two:
            ok, why = False, "invalid_majority"
        else:
            pool = fv if mode == "chain" else allv
            gv = sum(1 for v in pool if v["validator_participant_address"] in guardians and int(v["validated_weight"]) > 0)
            gi = sum(1 for v in pool if v["validator_participant_address"] in guardians and int(v["validated_weight"]) <= 0)
            ok = gv > 0 and gi == 0
            why = "guardian_accept" if ok else "guardian_reject"
        outcomes[key] = {"result": why, "valid_weight": valid, "threshold": two, "model_voting_power": sum(mvp.values())}
        if ok:
            measured[addr][model] = [trunc(D(w["weight"]) * norm) for w in wd[key]["weights"]]

    readings = {}
    for p in J(d, "ap"):
        a, mn, pn = p["index"], {}, {}
        for i, m in enumerate(p["models"]):
            if i < len(p["ml"]):
                mn[m] = [n["poc_weight"] for n in p["ml"][i]]
                pn[m] = [n["poc_weight"] for n in p["ml"][i] if n.get("node_id") in pres.get(m, {}).get(a, set())]
        expected = weight(mn)
        if expected == 0:
            continue
        reading = weight(pn) + weight(measured.get(a, {}))
        readings[a] = {"expected": expected, "reading": reading,
                       "ratio": min(D(reading) / D(expected) / POC_DEVIATION, D(1))}
    return readings, outcomes, eg, J(d, "eg_after")["epoch_group_data"]


def main():
    with open(os.path.join(DATA, "guardians.json")) as f:
        g = json.load(f)
    guardians = set(g["accounts"]) if g["enabled"] else set()
    with open(os.path.join(DATA, "params_329.json")) as f:
        epoch_params = json.load(f)["params"]["epoch_params"]
    os.makedirs(OUT, exist_ok=True)
    result = {}
    for epoch in (328, 329):
        rounds = sorted(glob.glob(os.path.join(DATA, "rounds", f"{epoch}_*")), key=lambda x: int(x.split("_")[-1]))
        rounds = [r for r in rounds if os.path.exists(os.path.join(r, "eg_after.json"))]
        for mode in ("chain", "fixed"):
            cw, below, checked, mismatches, log = None, {}, 0, 0, []
            for d in rounds:
                readings, outcomes, before, after = evaluate(d, mode, guardians, epoch_params)
                cb = {v["member_address"]: int(v["confirmation_weight"]) for v in before["validation_weights"]}
                if cw is None:
                    cw = dict(cb)
                if mode == "chain":
                    mismatches += sum(1 for a in cb if cb[a] != cw.get(a))
                    checked += len(cb)
                for a, r in readings.items():
                    if a in cw and r["reading"] < cw[a]:
                        cw[a] = r["reading"]
                    if r["ratio"] < ALPHA and a not in below:
                        below[a] = os.path.basename(d)
                if mode == "chain":
                    ca = {v["member_address"]: int(v["confirmation_weight"]) for v in after["validation_weights"]}
                    mismatches += sum(1 for a in ca if ca[a] != cw.get(a))
                    checked += len(ca)
                kimi = {k: v for k, v in outcomes.items() if "Kimi" in k[1]}
                rejected = sum(1 for v in kimi.values()
                               if isinstance(v, dict) and v["result"] not in ("valid_majority", "guardian_accept"))
                sample = next((v for v in kimi.values() if isinstance(v, dict)), None)
                log.append({"round": os.path.basename(d), "kimi_submissions": len(kimi), "kimi_rejected": rejected,
                            "kimi_voting_power": sample and sample["model_voting_power"],
                            "threshold": sample and sample["threshold"]})
            result[f"{epoch}_{mode}"] = {"rounds": log, "final_confirmation_weight": cw, "below_alpha": below,
                                         "chain_values_checked": checked if mode == "chain" else None,
                                         "chain_values_mismatched": mismatches if mode == "chain" else None}
            hdr = f"epoch {epoch} [{mode}]"
            if mode == "chain":
                hdr += f"  on-chain confirmation weights reproduced: {checked - mismatches}/{checked}"
            print(hdr)
            for x in log:
                print(f"   {x['round']}: Kimi submissions {x['kimi_submissions']}, rejected {x['kimi_rejected']}, "
                      f"Kimi voting power {x['kimi_voting_power']} vs threshold {x['threshold']}")
            print("   below alpha:", sorted(below))
    print("\nconfirmation weight differences (fixed vs chain):")
    for epoch in (328, 329):
        c, f = result[f"{epoch}_chain"], result[f"{epoch}_fixed"]
        for a in sorted(c["final_confirmation_weight"]):
            cc, ff = c["final_confirmation_weight"][a], f["final_confirmation_weight"][a]
            if cc != ff or (a in c["below_alpha"]) != (a in f["below_alpha"]):
                print(f"  epoch {epoch} {a}: chain {cc}, fixed {ff}, excluded chain {a in c['below_alpha']}, "
                      f"excluded fixed {a in f['below_alpha']}")
    with open(os.path.join(OUT, "cpoc_replay.json"), "w") as fh:
        json.dump(result, fh, indent=1)


if __name__ == "__main__":
    main()
