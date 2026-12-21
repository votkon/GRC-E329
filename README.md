# GRC-E329: Kimi confirmation PoC rejections in epoch 329

This is a chain-exact reconstruction of a reward loss in epoch 329 (15–16 July 2026). Every number is computed from on-chain state with code ported from the chain release running at the time, `release/v0.2.13-post8`. That release ran until the v0.2.14 upgrade at height 5,195,700.

## Findings

1. **Every Kimi submission in epoch 329 was rejected.** All 25 Kimi-K2.6 submissions across the epoch's four confirmation PoC rounds were rejected, even though every validator vote on them was valid.
2. **The cause was a vote-counting rule.** In v0.2.13-post8, a submission passes when its valid votes are more than 2/3 of the total network weight. Only votes from validators with voting power on the submission's model count toward that 2/3. If there is no majority, the genesis guardians break the tie.
   - In epoch 329, Kimi's total voting power was 190,244 in the first round and 150,825 in the later rounds. The thresholds were 260,632 and about 188,000, so even a unanimous Kimi vote could not pass.
   - The guardian tiebreak used the same filtered list of votes. The guardians held no Kimi voting power that epoch, so their valid votes were removed before they were counted, and the tiebreak rejected every Kimi submission.
3. **v0.2.14 changed the rule.** The tiebreak now counts all votes, as `guardianProtection` reads `wc.Validations[key]`. Under that rule all 25 submissions are accepted.
4. **Effects in epoch 329.**
   - `gonka1l6emtgat9xn9yr8q9lcg2ph6qkqgnkdg8xwa3d` was excluded for the whole epoch. About 80% of its confirmation weight was Kimi. After the first round it was credited 8,134 of the 39,419 expected (ratio 0.227, below the 0.5 alpha). It was marked `failed_confirmation_poc` at block 5,076,151.
   - Four other Kimi hosts stayed above alpha but were paid on reduced confirmation weight.
5. **Epoch 328 was not affected.** Kimi voting power was 410,712, above every threshold, so all 27 Kimi submissions passed.

## Losses

| address | paid (GNK) | with the v0.2.14 rule (GNK) | loss (GNK) |
| --- | ---: | ---: | ---: |
| `gonka1l6emtgat9xn9yr8q9lcg2ph6qkqgnkdg8xwa3d` | 0 | 27,869.227972748 | 27,869.227972748 |
| `gonka1kzq2efqktcu47dzxmlhaxlkut5uue46wagdjyp` | 11,768.719877073 | 15,513.698201527 | 3,744.978324454 |
| `gonka16dgkvx7mh609ntkzknckwaskgq9lcdp86j0skk` | 41,027.202599218 | 42,963.675249903 | 1,936.472650685 |
| `gonka1kvmerzu64094dt9t62ea0cp75larh39ulzldum` | 46,256.880655851 | 48,100.029323371 | 1,843.148667520 |
| `gonka1ym3np7guxart483yfdxnlztuazx22cjt0e4a2p` | 3,460.057375850 | 4,129.586255075 | 669.528879225 |
| **total** | | | **36,063.356494632** |

- **No other address is affected.** The reward denominator is the full epoch weight (390,949), so no other reward changes.
- **No other adjustments apply.** The epoch has no power cap, no delegation transfers and no delegation penalties.
- **Other exclusions are genuine.** The six other hosts excluded in epoch 329 fall below alpha under both rules, because they submitted no proofs.

## Context: Kimi around epoch 329

The table is from `kimi_timeline.py`. Times are UTC.

| Epoch | PoC start | Kimi group | Kimi weight | Network weight | Notes |
| ---: | --- | ---: | ---: | ---: | --- |
| 328 | 14 Jul 16:38 | 7 | 101,847 | 507,436 | Kimi passes in every round |
| 329 | 15 Jul 15:33 | 5 | 54,148 | 390,949 | Two Kimi hosts with 167,871 of Kimi voting power are not in the epoch 329 Kimi group, and network weight drops |
| 330 | 16 Jul 14:00 | 0 | 0 | 441,704 | Kimi not in the model list |
| 331 | 17 Jul 12:43 | 7 | 79,840 | 559,533 | Kimi back, scale 0.945 |

- **The start-of-epoch PoC still passed.** In epoch 329's main PoC, Kimi submissions passed (313,543 against a threshold of 299,620), because voting powers came from the epoch 328 set. The rejections began with the epoch's own confirmation rounds.
- **Kimi's removal came after the epoch 329 rounds.** Governance proposal #87 removed Kimi-K2.6 at 12:01 on 16 July, after the last epoch 329 round (08:13 on 16 July). It changed no epoch 329 weight.
- **Restoration and rescale.** Proposal #88 restored Kimi from epoch 331. Proposal #86 raised its scale from 0.90 to 0.945 from epoch 331; epoch 329 used 0.90.
- **Not covered here.** Epoch 330 ran without Kimi by governance decision, and this reconstruction doesn't cover it.

## Verification

| Check | Result |
| --- | --- |
| On-chain `confirmation_weight` before and after every round, epoch 328 | 288 / 288 reproduced |
| On-chain `confirmation_weight` before and after every round, epoch 329 | 272 / 272 reproduced |
| On-chain `rewarded_coins`, epoch 329, every participant | 34 / 34 exact to the ngonka |

Not cross-checked: the chain's `estimate_bitcoin_reward` query returns "delegation reward snapshot not found" at these heights.

## Reproduce

The scripts use only the Python standard library.

```sh
python3 -I replay_cpoc.py        # confirmation PoC, epochs 328-329, as on chain and with the v0.2.14 rule
python3 -I replay_settlement.py  # epoch 329 settlement, as paid and corrected; writes output/losses.csv
python3 -I kimi_timeline.py      # Kimi group per epoch and the epoch 329 main PoC votes
```

The replays read the cached chain data in `data/`. To fetch it again from any Gonka archive node:

```sh
export GONKA_REST=http://<archive-node>:1317
export GONKA_RPC=http://<archive-node>:26657
python3 -I fetch.py
```

### What is ported

| Script | Chain code (`release/v0.2.13-post8`, `inference-chain/x/inference/`) |
| --- | --- |
| `replay_cpoc.py` | `module/confirmation_poc.go`: `evaluateConfirmation`, `foldEventReadings`, `computeRatio`. `module/chainvalidation.go`: `PoCWeightCalculator` (vote filter, 2/3-of-network majority, `guardianProtection`, time normalization). `types/weight.go`: confirmation weight with model scales. `calculations/status.go`: `getConfirmationPoCStatus` (alpha 0.5). |
| `lib/settlement.py` | `keeper/bitcoin_rewards.go`: `CalculateParticipantBitcoinRewardsWithTransfers` (confirmation-weight scaling, power cap, downtime test, delegation penalties and transfers) |
| `lib/chain.py` | Raw store reads for `ActiveParticipants`, `GenesisOnlyParams` (guardians) and the delegation snapshot. bech32 for guardian addresses. |

### Data

| File | Contents | Read at |
| --- | --- | --- |
| `data/cpoc_events_{328,329}.json` | confirmation PoC events | 5,090,384 |
| `data/rounds/<epoch>_<trigger>/` | voting-power snapshot, store commits, node weight distributions, votes, preserved-node snapshot, epoch group before and after, active participants | trigger + 280 (before), trigger + 281 (after) |
| `data/rounds/329_5074994/` | epoch 329 main PoC | 5,075,284 |
| `data/guardians.json`, `data/params_329.json` | genesis guardians (enabled), chain params | 5,076,150 |
| `data/settlement_329.json`, `data/delegation_snapshot_329.json` | settlement inputs | 5,090,664 (settlement at 5,090,665) |
| `data/kimi_groups.json` | Kimi model group, epochs 325–333 | latest |

Host inference URLs are removed from the stored participant records. Nothing else is altered.
