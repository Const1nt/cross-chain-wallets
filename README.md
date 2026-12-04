# Cross-Chain Wallet Activity Analysis

Course project. We compare outgoing normal transactions of 20 addresses on Ethereum, Polygon and Arbitrum One between 1 September and 30 November 2026 (UTC).

The data was collected from Etherscan V2 on 5 December 2026: 20 addresses, 60 address/network pairs, 13,202 unique normal transactions (13,033 outgoing, 783 failed). The same collection is used by the report, the presentation and the executed notebook.

- [Report](report.md)
- [Presentation (PowerPoint)](presentation/Cross-Chain%20Wallet%20Activity%20Analysis.pptx)
- [Presentation (PDF)](presentation/Cross-Chain%20Wallet%20Activity%20Analysis.pdf)
- [Executed notebook](analysis.ipynb)
- [Real-data summary](data/real/results/summary.csv)
- [Flow and token analysis](docs/flows.md)

The repository contains the code, the notebook, aggregate tables and plots. The raw transaction histories and the normalised transaction table are too large for Git and stay local. A synthetic example dataset is included in full.

## Installation and tests

Python 3.9 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -v
```

## Demo dataset

`data/demo` contains three artificial addresses and seven transactions. It is there to check the code without an API key, and every chart made from it is marked `SYNTHETIC EXAMPLE`.

```sh
python tests/example.py
python analyze.py demo
```

## Real dataset

`data/real` is the completed 20-address collection. The raw histories behind it are excluded from Git, so a fresh clone has the manifest, the aggregate tables and the plots, but cannot rerun the analysis until the raw files are collected again. `analysis.ipynb` is already set to `dataset = "real"` and was executed against this collection.

To build the results from the raw histories (when they are present):

```sh
python analyze.py real
python flows.py
```

`analyze.py` uses normal transactions; `flows.py` also reads internal and token histories.

## Collecting again

Create an Etherscan V2 API key in your own account. The key is requested at a hidden prompt and is never written to disk. The collector makes read-only requests and does not connect a wallet, sign anything or send funds.

A complete dataset is never overwritten, so move the old one aside first:

```sh
mv data/real data/real-saved-results
python collect.py
python analyze.py real
python flows.py
```

The collector first takes 150 distinct senders per network from random blocks in the period, screens every candidate on all three networks using the first 25 normal transactions, and keeps up to 20 addresses. This run ended with two 3-network, thirteen 2-network and five 1-network addresses; low-volume 3-network candidates were not available. `data/real/wallets.csv` records the chain count, chain names, screening counters and where each address came from.

For every selected address the collector downloads three endpoints on every network: `txlist`, `txlistinternal` and `tokentx`. After ten pages it continues from the last returned block, because the API caps a query at 10,000 rows. Responses, request parameters and record counts are saved without the API key.

The collector stops on a provider error, a repeated page or an unexpected record, and does not mark a partial download complete. Running `python collect.py` again continues an interrupted collection from the cached responses.

## What counts as activity

- an outgoing normal transaction, including a failed attempt;
- successful and failed outgoing transactions are also counted separately;
- incoming transactions are not owner activity, and a self-transfer counts once, as outgoing;
- a transaction is identified by `(chain_id, hash)` and stored once even if it involves two sampled addresses;
- frequency is outgoing transactions divided by all 91 days, including inactive ones;
- an active day is a UTC day with at least one outgoing transaction;
- a multichain day has outgoing transactions on at least two selected networks;
- inactivity is at least seven complete UTC days without outgoing transactions, measured only inside the study period;
- an address with no outgoing transactions has zero active chains and 91 inactive days.

Incoming transfers, internal calls, token-event-only transfers and account-abstraction operations are not a complete measure of wallet use. We do not infer bridge transfers or common ownership from matching addresses, and nothing outside these networks and dates is observed.

## Files

`collect.py` downloads data, `analyze.py` calculates the normal-transaction metrics, `flows.py` adds native, internal and token flows, and `settings.py` holds dates, networks and selection rules. `build_presentation.py` rebuilds the deck from the current results.

Each dataset has its own `results/` folder:

- `transactions.csv`: unique normal transactions inside the period
- `summary.csv`: per-address and per-network metrics; `share` is a fraction of that address's outgoing transactions
- `inactivity.csv`: intervals with an exclusive end date
- `daily.csv`: daily counts, including zeros
- `labels.csv`: the address behind each chart label
- `daily.png`, `wallets.png`, `timeline.png`, `activity_slide.png`: activity plots
- `advanced/timeline_old.png`: dot-per-active-day timeline used in the report and deck
- `flows_summary.csv`, `token_summary.csv`, `daily_flows.csv`, `method_summary.csv`: flow, token and method tables
- `flows.png`, `gas.png`, `tokens.png`, `scatter.png`, `tokens_slide.png`: flow, gas, token and profile plots

The collection manifest has one coverage entry per address, network and endpoint. Normal histories sit at the dataset root, internal histories in `internal/` and token transfers in `tokentx/`.

## Sources

- [Course materials](https://drive.google.com/drive/folders/1BWVtr15Wo7dooLuua6_qxtD9KmVAJhQp): Ethereum accounts, transactions, blocks and receipts; More into EVMs; Advanced Ethereum Programming
- [Etherscan normal transactions](https://docs.etherscan.io/api-reference/endpoint/txlist)
- [Block number by timestamp](https://docs.etherscan.io/api-reference/endpoint/getblocknobytime)
- [Block with transactions](https://docs.etherscan.io/api-reference/endpoint/ethgetblockbynumber)
- [Supported networks](https://docs.etherscan.io/supported-chains)

This is off-chain analysis of blockchain data; it does not need a smart contract or a token.
