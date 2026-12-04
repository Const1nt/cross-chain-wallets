# Cross-Chain Wallet Activity Analysis

*Course project, December 2026. Data collected on 5 December 2026.*

## Problem Statement

A wallet can be active on several EVM networks, but a block explorer shows one chain at a time. Comparing the same address across networks is the usual way to tell whether it belongs to a single-chain user, a cross-chain user, a bridge user or an automated trader. Doing that by hand does not scale: the networks use different native currencies, transaction volumes and contract interfaces, and a call to a bridge contract is not the same as a completed transfer.

The project makes that comparison for a small sample. The answers describe 20 addresses in one 91-day window and are not estimates for EVM users in general.

## Objectives and Scope

We set out to do four things:

- measure how outgoing activity is split between Ethereum, Polygon and Arbitrum One;
- describe the wallet behaviour visible in transaction counts, values and method calls;
- find out whether the addresses used bridges and which bridge contracts can be recognised;
- trace how native and token value moved through the addresses during the period.

The study covers 1 September to 30 November 2026 (UTC) on Ethereum (chain ID 1), Polygon (137) and Arbitrum One (42161). BNB Chain was excluded because the free Etherscan V2 key rejects it with `Free API access is not supported for this chain` [2].

For every address and network we collected three endpoints [1]:

- `txlist`: normal transactions, including failed attempts;
- `txlistinternal`: value movements inside contracts;
- `tokentx`: ERC-20 and BEP-20 transfers.

The dataset contains 20 addresses, 60 address/network pairs and 180 endpoint triples. Normal transactions are the basis for the activity metrics; internal and token histories feed the flow analysis. The scope excludes identity attribution, USD prices, P&L and end-to-end matching of bridge legs.

## Requirements (Functional & Non-functional)

Two kinds of requirements shaped the implementation. The functional ones describe what the pipeline has to produce; the non-functional ones describe the conditions under which it has to run.

### Functional

The collector finds candidates from the networks themselves rather than from a list of known bridge users. It screens every candidate on all three networks and keeps a mix of two- and three-network addresses plus a one-chain baseline. For each selected address and network it downloads every page of `txlist`, `txlistinternal` and `tokentx`, and stops on incomplete coverage instead of recording missing data as inactivity. The analysis then deduplicates normal transactions by `(chain_id, hash)`, internal transfers by `(chain_id, hash, traceId)` and token transfers by a key built from the transfer fields, and writes the activity, flow, fee and method tables with their plots.

### Non-functional

The collection must survive an interrupted download: raw responses are cached and coverage is persisted in `manifest.json`. The API key must never appear in raw data, the manifest, the notebook or the repository. Candidate sampling uses a fixed seed, ETH and POL are kept apart, token values use each token's own decimals, and the whole run stays inside the limits of a free Etherscan key.

## Approach and Design

The pipeline has five stages: candidate discovery, screening, selection, collection and analysis (Figure 1).

![Data pipeline](../data/real/results/advanced/pipeline_diagram.png)

*Figure 1. Data pipeline, from candidate discovery to analysis.*

Candidate discovery takes 150 distinct senders per network from random blocks across the period. Each candidate is screened on all three networks using the first 25 normal transactions, and the selection keeps addresses that appear on more than one chain plus a few one-chain addresses as a baseline. It ended with two 3-network addresses, thirteen 2-network addresses and five 1-network addresses. The five baseline addresses were added because low-volume 3-network candidates were scarce and the remaining candidates had 31,000 to 65,000 transactions each.

Screening was interrupted by provider timeouts at 550 of the 2,100 address/network pairs, so the selection used only the 137 candidates that had been fully screened.

### Collection and deduplication

Collection fixes block boundaries for each network [3] and reads pages of 1,000 rows. After ten pages the collector continues from the last returned block and re-reads that boundary block, because the API returns at most 10,000 rows per query. Raw responses, request parameters and record counts are saved per address, network and endpoint, and `manifest.complete` is set only when all 180 triples are covered.

Normal transactions are deduplicated by `(chain_id, hash)`, internal transfers by `(chain_id, hash, traceId)` and token transfers by a key built from the transfer fields.

### Measures

Activity means an outgoing normal transaction [4], including a failed one. Frequency is the number of outgoing transactions divided by all 91 days, including days with no activity. An active day has at least one outgoing normal transaction, and a multichain day has outgoing transactions on at least two of the selected networks. An inactive period is at least seven complete UTC days without outgoing transactions. Seven days is a study choice, not a standard: shorter gaps are common for occasional users, and a longer threshold would merge separate pauses.

For flows, normal and internal transfers are reported separately so that a value forwarded by a contract is not counted twice. Native values use 18 decimals, token values use each token's own decimals and are never summed across contracts. Bridge use is inferred from verified method signatures rather than from address overlap.

## Implementation

Collection and analysis are separate scripts. Collection is slow and network-bound, so it is resumable; analysis only reads saved files and can be rerun at any time. `settings.py` holds the dates, networks and selection rules. `collect.py` discovers candidates, screens them, downloads the three endpoints and writes `manifest.json` and `wallets.csv`. `analyze.py` builds the normal-transaction tables and the activity plots, `flows.py` adds native, internal and token flows with the method counts, and `advanced_plots.py` produces the overview plots. `build_presentation.py` rebuilds the deck from the current results.

A full run is `python collect.py`, then `python analyze.py real`, then `python flows.py`; the demo dataset follows the same path without an API key.

### Dataset

Table 1 gives the size of the finished dataset.

*Table 1. Dataset after collection.*

| Item | Value |
|---|---:|
| Addresses | 20 |
| Address/network pairs | 60 |
| Endpoint triples | 180 |
| Normal transactions | 13,202 |
| Internal transactions | 589 |
| Token transfers | 26,894 |
| Total records | 40,685 |
| Token contracts / symbols | 703 / 194 |

All 180 coverage entries have a saved file whose row count matches the manifest, and the collection finished with `manifest.complete = true`.

### Outputs

The results are written to `data/real/results/`: summary and inactivity tables, daily counts, chart labels, flow and token tables, method counts and the plots used in this report. The normalised transaction table is `transactions.csv`, which is not tracked in Git.

### Validation

Fifteen automated tests cover the counting rules, self-transfers, failed attempts, window boundaries, inactivity edges, pagination, repeated pages, incomplete coverage, endpoint keys and selection. The synthetic demo dataset reproduces the whole pipeline without an API key. The real run can be reproduced from `manifest.json`, `wallets.csv` and the saved raw responses; the raw histories and the rest of the 984 MB data directory are excluded from Git.

## Results

The results are grouped by question: activity first, then native value and tokens, then the wallet types and the bridge calls.

### Activity and inactivity

The sample made 13,033 outgoing normal transactions, 783 of them failed, and received 169 from outside the sample. Table 2 splits the outgoing count by network.

*Table 2. Outgoing normal transactions by network.*

| Network | Outgoing | Failed |
|---|---:|---:|
| Ethereum | 4,109 | 713 |
| Polygon | 7,870 | 70 |
| Arbitrum | 1,054 | 0 |

Two addresses sent outgoing transactions on all three networks, twelve on two and six on one. The selection itself used screening presence, which counts one more two-network address (2/13/5); the gap is a candidate whose second network has only incoming activity. `0x9abe1355...` was active on all 91 days and had a multichain day on every day of the period. `0xad8bf903...` had 63 active days and 12 multichain days. At the other extreme, five baseline addresses made one or two transactions, all in Ethereum. Figure 2 shows the active days behind these counts.

![Days with outgoing transactions](../data/real/results/advanced/timeline_old.png)

*Figure 2. Days with outgoing transactions, by address and network.*

### Native value

ETH is used on Ethereum and Arbitrum, POL on Polygon, so the totals are not comparable across networks. Table 3 gives the values and fees.

*Table 3. Native value and fees by network.*

| Network | Normal out | Normal in | Out value | In value | Internal in value | Gas fee |
|---|---:|---:|---:|---:|---:|---:|
| Ethereum | 4,109 | 146 | 2,189.4468 ETH | 725.7343 ETH | 1,470.0943 ETH | 0.4232 ETH |
| Polygon | 7,870 | 2 | 444.9735 POL | 0.0010 POL | 825.2594 POL | 945.4789 POL |
| Arbitrum | 1,054 | 21 | 0.3772 ETH | 0.4456 ETH | 0.0083 ETH | 0.0084 ETH |

`0xad8bf903...` sent 1,990.13 ETH and received 608.60 ETH in normal transfers plus 1,381.80 ETH in internal transfers, about 1,990.39 ETH in total, almost exactly the amount sent. It paid 0.167 ETH in fees. Money going out and coming back in almost equal amounts looks more like funds cycling through DeFi positions or routing than like accumulation.

`0x9abe1355...` has near-zero native value in most transactions, 842.63 in internal native inflows (784.89 of it on Polygon) and 942.77 POL of Polygon gas. Its activity is token turnover, not native payments. Figure 3 shows the daily pattern behind these totals.

![Daily normal and token activity by network](../data/real/results/flows.png)

*Figure 3. Daily normal and token activity by network.*

### Tokens

Token transfers add up to 26,894: 13,677 outgoing and 13,217 incoming, across 703 contracts and 194 symbols. Table 4 lists the six most frequent contracts.

*Table 4. Most frequent token contracts.*

| Token | Contract | Out | In |
|---|---|---:|---:|
| USDC (Polygon) | `0x3c499c542cef5e3811e1192ce70d8cc03d5c3359` | 5,055 | 2,141 |
| TEL (Polygon) | `0xdf7837de1f2fa4631d716cf2502f8b230f1dcc32` | 2,798 | 5,222 |
| ACN (Ethereum) | `0x3e76dd57e649a263a532cc9bcc58b32a065fb2a4` | 646 | 518 |
| USD₮0 (Arbitrum) | `0xfd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9` | 598 | 580 |
| USDT (Ethereum) | `0xdac17f958d2ee523a2206206994597c13d831ec7` | 549 | 1,095 |
| KNC (Ethereum) | `0xdefa4e8a7bcba345f687a2f1456f5edd9ce97202` | 458 | 136 |

Token symbols can be spoofed, so the contract address is the identifier we use. Figure 4 compares incoming and outgoing transfers for the same contracts.

![Most frequent token contracts](../data/real/results/tokens.png)

*Figure 4. Transfers per token contract, outgoing and incoming.*

### Wallet types

Table 5 lists the types we can defend. Confidence refers to the label: high means two independent signals agree (method calls, values, timing), medium means one signal or several that fit another type, and low means indirect evidence only.

*Table 5. Wallet types, evidence and confidence.*

| Address | Tentative type | Evidence | Confidence |
|---|---|---|---|
| `0x9abe1355...` | Automated DEX/aggregator bot | 9,570 `swap(tuple execution)` calls across three networks, 23,065 token records, 782 of 783 failures, 93.4% of all outgoing, active 91/91 days; purpose unclear (arbitrage or farming) | High |
| `0xad8bf903...` | DeFi user or treasury | 505 outgoing transactions, 1,990.13 ETH sent, 62 Morpho `withdraw`, Aave `depositETH`, 1,287 outgoing token transfers, 364 token contracts | Medium |
| `0xa21cb038...` | Manual cross-chain user | 22 Across `depositV3` calls, 8 `bridge(adapterId,...)` calls, 27 Universal Router `execute` calls, 98 transactions; bridge use itself is certain | Medium |
| `0xb0d497...`, `0x6f407b...`, `0xd562cd...` | Occasional bridge/swap users | 1 to 5 `bridge(adapterId,...)` calls and low transaction counts | Medium |
| `0x7821f1...` | Unclear contract interaction | 20 `depositNative(address,bytes32)` calls, no bridge-method evidence | Low |
| `0x3b30cc...` to `0x1c186d...` | One-off users | one or two Ethereum transactions in 91 days; purpose unknown | High |

Figure 5 places the types by activity and token turnover.

![Activity versus token turnover](../data/real/results/scatter.png)

*Figure 5. Activity against token turnover; bubble size is failures.*

### Bridge calls

Method names from verified contracts are a strong sign of bridge interaction. Table 6 lists the ones found in the sample.

*Table 6. Bridge method calls.*

| Method signature | Likely protocol | Calls |
|---|---|---:|
| `depositERC20(address _l1Token, address _l2Token, uint256 _amount, uint32 _l2Gas, bytes _data)` | Polygon PoS bridge | 128 (`0x9abe...`) |
| `ccipSend(uint64 destinationChainSelector, tuple message)` | Chainlink CCIP | 76 (`0x9abe...`) |
| `proveWithdrawalTransaction` / `finalizeWithdrawalTransactionExternalProof` | Arbitrum rollup withdrawal | 4 + 4 (`0x9abe...`) |
| `depositForBurn(...)`, `batchDepositForBurnWithAuth(...)`, `receiveMessage(bytes,bytes)` | Circle CCTP | 2 + 3 + 27 |
| `depositV3(...)` | Across | 22 (`0xa21c...`) |
| `bridge(string adapterId, address srcToken, uint256 amount, bytes data)` | Generic bridge adapter | 16 total |
| `deposit(address token, uint256 amount, uint256 toId)` | Another bridge-style deposit | 4 (`0x9abe...`) |

At least six addresses called bridge contracts. A call is not a completed transfer: the destination leg may be outside the sample, and a wrapper contract can expose the same method name.

## Limitations

- only 20 addresses and 137 fully screened candidates, because screening stopped early on provider timeouts;
- one address dominates every aggregate, so sample averages describe it rather than a typical wallet;
- no USD prices, no P&L and no end-to-end matching of bridge legs;
- bridge labels rely on verified method signatures and known protocol selectors;
- token symbols can be spoofed, and internal and normal flows are reported separately instead of being summed;
- BNB Chain is not available on the free API key.

Further work would mean adding USD prices and a bridge contract registry, matching both legs of a transfer, and extending the sample with more low-volume 3-network addresses to compare against these archetypes.

## Conclusion

Activity is extremely uneven. One address, `0x9abe1355...`, produces 93.4% of outgoing transactions and 85.8% of token records and accounts for 782 of the 783 failures. The rest is a tail: four types describe it, from a DeFi user with balanced ETH flow to five addresses with one or two transactions.

The strongest new evidence is bridge use. Polygon PoS `depositERC20`, Chainlink CCIP `ccipSend`, Circle CCTP, Across `depositV3`, Arbitrum withdrawal proofs and a generic bridge adapter all appear in the method calls, and at least six addresses called bridge contracts. The two main profiles also move money in opposite ways: `0xad8bf903...` returns almost exactly what it sends (1,990.13 ETH out, 1,990.39 ETH in, 0.167 ETH in fees), while the bot moves almost no native value, turns over tokens and pays 942.77 POL of Polygon gas.

The limitations above are about the sample rather than the measurement: 20 addresses, 137 fully screened candidates, no USD values and no matching of bridge legs.
