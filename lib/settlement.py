"""Python port of the epoch settlement (x/inference/keeper/bitcoin_rewards.go,
CalculateParticipantBitcoinRewardsWithTransfers): confirmation-weight scaling,
30% power cap over ACTIVE participants, downtime binomial test, delegation
penalties and transfers, reward = reward_weight * fixed_epoch_reward / sum(weight).

replay_settlement.py checks it against the on-chain rewarded_coins of every
epoch-329 participant before using it.
"""
import json
import os
from decimal import ROUND_DOWN, ROUND_FLOOR, Decimal as D, getcontext

getcontext().prec = 12000
TABLES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "stats_tables_v0.2.15.json")))
MULT = {50: (1, 20), 100: (1, 10), 200: (1, 5), 300: (3, 10), 400: (2, 5), 500: (1, 2)}


def dec(x):
    return D(str(x["value"])) * (D(10) ** int(x["exponent"])) if isinstance(x, dict) else D(str(x))


def trunc(x: D) -> int:
    return int(x.to_integral_value(rounding=ROUND_DOWN))


def missed_stat_test(n_missed: int, n_total: int, p0: int) -> bool:  # calculations.MissedStatTestLookupWithP0
    if n_total == 0:
        return True
    if n_total > TABLES["max_table_n"]:
        num, den = MULT[p0]
        return n_missed * den <= n_total * num
    crit = None
    for total, c in TABLES["tables"][str(p0)]:
        if total > n_total:
            break
        crit = c
    return True if crit is None else n_missed <= crit


def fixed_epoch_reward(params, epoch: int) -> int:  # CalculateFixedEpochReward with hardcoded exponent475
    br = params["bitcoin_reward_params"]
    assert dec(br["decay_rate"]) == D("-0.000475")
    return trunc(D(int(br["initial_epoch_reward"])) * (D("0.9995251127946402") ** (epoch - int(br["genesis_epoch"]))))


def _ceil_p0(p: int) -> int:
    return next((lim for lim in (50, 100, 200, 300, 400) if p <= lim), 500)


def dynamic_p0(parts, vp):  # getDynamicP0
    gov = 100
    if vp.get("binom_test_p0"):
        g = dec(vp["binom_test_p0"]) * 1000
        gc = int(g.to_integral_value(rounding=ROUND_FLOOR)) + (1 if g % 1 else 0)
        assert gc <= 500
        gov = _ceil_p0(gc) if gc > 0 else gov
    tot = mis = used = 0
    for p in parts:
        s = p.get("current_epoch_stats") or {}
        t = int(s.get("inference_count") or 0) + int(s.get("missed_requests") or 0)
        if t:
            tot, mis, used = tot + t, mis + int(s.get("missed_requests") or 0), used + 1
    if tot < 1000 or used < 5:
        return gov, False
    sel = _ceil_p0(min(mis * 1000 // tot + 20, 500))
    return max(sel, gov), sel == 500


def power_cap(eff):  # ApplyPowerCappingForWeights + CalculateOptimalCap
    pos = sorted(w for _, w in eff if w > 0)
    if len(eff) <= 1 or len(pos) <= 1:
        return dict(eff), None
    maxp = D("0.30") if len(pos) >= 4 else {2: D("0.5"), 3: D("0.4")}[len(pos)]
    n, cap, prev = len(pos), -1, 0
    for k, cur in enumerate(pos):
        if D(cur) > maxp * (prev + cur * (n - k)):
            den = 1 - maxp * (n - k)
            cap = cur if den <= 0 else trunc(maxp * prev / den)
            break
        prev += cur
    if cap <= 0:
        return dict(eff), None
    return {a: min(w, cap) for a, w in eff}, cap


def settle(snap, deleg, status_override=None):
    status_override = status_override or {}
    g, params = snap["parent"], snap["params"]
    R = fixed_epoch_reward(params, int(g["epoch_index"]))
    vws = {v["member_address"]: v for v in g["validation_weights"]}
    scales = {s["model_id"]: dec(s["weight_scale_factor"]) for s in g.get("confirmation_weight_scales") or []}
    nodes = {}
    for m, sg in snap["subgroups"].items():
        for vw in (sg or {}).get("validation_weights") or []:
            nodes.setdefault(vw["member_address"], {})[m] = vw.get("ml_nodes") or []
    parts = []
    for a in vws:
        p = dict(snap["participants"][a]["participant"])
        p["status"] = status_override.get(a, p["status"])
        parts.append(p)

    pw, full, eff = {}, {}, []
    for p in parts:
        a, vw = p["address"], vws[p["address"]]
        W = int(vw.get("weight") or 0)
        full[a] = max(W, 0)
        pw[a] = 0
        if W <= 0 or p["status"] != "ACTIVE":
            continue
        e = W
        if scales:
            raw = sum(
                trunc(scales[m] * sum(int(n.get("poc_weight") or 0) for n in nodes.get(a, {})[m]))
                for m in sorted(nodes.get(a, {})) if m in scales
            )
            e = (max(0, int(vw.get("confirmation_weight") or 0)) * W) // raw if raw > 0 else 0
        eff.append((a, min(e, W)))
    capped, cap = power_cap(eff)
    pw.update({a: max(0, w) for a, w in capped.items()})
    total_full = sum(full.values())

    p0, skip = dynamic_p0(parts, params["validation_params"])
    dt_ok = {}
    for p in parts:
        s = p.get("current_epoch_stats") or {}
        inf, mis = int(s.get("inference_count") or 0), int(s.get("missed_requests") or 0)
        dt_ok[p["address"]] = skip or missed_stat_test(mis, inf + mis, p0)
        if not dt_ok[p["address"]]:
            pw[p["address"]] = 0
    base = dict(pw)
    for pen in deleg.get("penalties") or []:
        a = pen["participant"]
        if a in pw:
            pw[a] -= min(trunc(dec(pen["penalty_fraction"]) * base[a]), pw[a])
    base = dict(pw)
    for t in deleg.get("transfers") or []:
        if t["from"] not in pw:
            continue
        amt = min(trunc(dec(t["share"]) * base[t["from"]]), pw[t["from"]])
        if amt:
            pw[t["from"]] -= amt
            if t["to"] and pw.get(t["to"], 0) > 0:
                pw[t["to"]] += amt

    res, dist = {}, 0
    for p in parts:
        a = p["address"]
        rc = pw[a] * R // total_full if (p["status"] == "ACTIVE" and total_full and pw[a] > 0) else 0
        bal = int(p.get("coin_balance") or 0)
        if bal < 0:
            rc = max(0, rc + bal)
        dist += rc
        res[a] = {
            "status": p["status"], "weight": full[a], "confirmation_weight": int(vws[a].get("confirmation_weight") or 0),
            "effective_weight": dict(eff).get(a), "capped_weight": capped.get(a), "reward_weight": pw[a],
            "downtime_ok": dt_ok[a], "reward_ngonka": rc,
            "work_coins_ngonka": bal if (bal > 0 and p["status"] == "ACTIVE") else 0,
        }
    meta = {"fixed_epoch_reward_ngonka": R, "total_full_weight": total_full, "p0_permille": p0,
            "downtime_skipped": skip, "power_cap": cap, "distributed_ngonka": dist, "governance_ngonka": R - dist}
    return res, meta


