import csv
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from http.client import HTTPException
from getpass import getpass
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from settings import (
    CANDIDATES_PER_CHAIN,
    CHAINS,
    END,
    ENDPOINTS,
    MIN_THREE_CHAIN,
    MIN_TWO_CHAIN,
    SAMPLE_SEED,
    SAMPLE_SIZE,
    SCREEN_OFFSET,
    START,
    timestamp,
)

ROOT = Path(__file__).resolve().parent
PAGE_SIZE = 1000
ZERO_ADDRESS = "0x" + "0" * 40

ENDPOINT_ACTIONS = {
    "normal": "txlist",
    "internal": "txlistinternal",
    "tokentx": "tokentx",
}
ENDPOINT_SUBDIRS = {
    "normal": "",
    "internal": "internal",
    "tokentx": "tokentx",
}


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


class Etherscan:
    def __init__(self, key, folder):
        self.key = key
        self.folder = folder
        self.calls = 0
        self.cache = {}
        for path in sorted(folder.glob("*.json")):
            data = json.loads(path.read_text())
            response = data["response"]
            self.calls = max(self.calls, int(path.stem))
            if (response.get("status") == "1" or isinstance(response.get("result"), dict)
                    or str(response.get("message", "")).startswith("No ")):
                query = json.dumps([data["chain_id"], data["parameters"]], sort_keys=True)
                self.cache[query] = path

    def get(self, chain, **params):
        cached = self.cache.get(json.dumps([chain, params], sort_keys=True))
        if cached:
            return json.loads(cached.read_text())["response"]
        for attempt in range(3):
            time.sleep(0.3)
            try:
                query = urlencode({"chainid": chain, "apikey": self.key, **params})
                with urlopen("https://api.etherscan.io/v2/api?" + query, timeout=120) as response:
                    data = json.load(response)
                break
            except (URLError, OSError, ValueError, HTTPException) as error:
                if attempt == 2:
                    # Request exceptions can contain the API key in the URL
                    detail = f"{type(error).__name__}, HTTP {getattr(error, 'code', 'n/a')}"
                    raise RuntimeError(f"Etherscan request failed ({detail}); collection is incomplete") from None
                time.sleep(2 * (attempt + 1))
        self.calls += 1
        save(self.folder / f"{self.calls:05}.json", {
            "chain_id": chain,
            "parameters": params,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "response": data,
        })
        return data


def result(data, empty=False):
    if data.get("status") == "1":
        return data["result"]
    message = str(data.get("message", ""))
    if (empty and data.get("status") == "0" and data.get("result") == []
            and message.startswith("No ")):
        return []
    raise RuntimeError("Etherscan returned an error; see the saved response")


def normal_key(tx):
    return tx["hash"].lower()


def internal_key(tx):
    return (tx["hash"].lower(), str(tx.get("traceId", "")))


def token_key(tx):
    # Etherscan does not expose logIndex for tokentx. Identical transfers inside
    # one transaction are therefore collapsed by this key.
    return (
        tx["hash"].lower(),
        (tx.get("contractAddress") or "").lower(),
        (tx.get("from") or "").lower(),
        (tx.get("to") or "").lower(),
        str(tx.get("value", "")),
    )


KEY_FUNCTIONS = {
    "normal": normal_key,
    "internal": internal_key,
    "tokentx": token_key,
}


def fetch_endpoint(api, endpoint, chain, address, first, last):
    action = ENDPOINT_ACTIONS[endpoint]
    key_function = KEY_FUNCTIONS[endpoint]
    rows = []
    seen = set()
    page = 1
    for _ in range(10000):
        batch = result(api.get(
            chain, module="account", action=action, address=address,
            startblock=first, endblock=last, page=page, offset=PAGE_SIZE, sort="asc",
        ), empty=True)
        if not isinstance(batch, list):
            raise ValueError("Invalid response list")
        unique = {}
        for tx in batch:
            unique.setdefault(key_function(tx), tx)
        fresh = {key: tx for key, tx in unique.items() if key not in seen}
        if batch and not fresh:
            raise ValueError("Repeated transaction in pagination; collection is incomplete")
        for tx in fresh.values():
            if not first <= int(tx["blockNumber"]) <= last:
                raise ValueError("Transaction outside the requested block range")
            participants = {(tx.get("from") or "").lower(), (tx.get("to") or "").lower()}
            if address not in participants:
                raise ValueError("Transaction does not belong to the requested address")
        seen.update(fresh)
        rows.extend(fresh.values())
        if len(batch) < PAGE_SIZE:
            return rows
        if page == 10:
            # Etherscan allows only 10,000 rows per block range
            next_block = int(batch[-1]["blockNumber"])
            if next_block <= first:
                raise ValueError("Too many transactions in one block; collection is incomplete")
            rows = [tx for tx in rows if int(tx["blockNumber"]) < next_block]
            seen = {key_function(tx) for tx in rows}
            first = next_block
            page = 1
        else:
            page += 1
    raise ValueError("Pagination limit reached; collection is incomplete")


def transactions(api, chain, address, first, last):
    return fetch_endpoint(api, "normal", chain, address, first, last)


def block_number(api, chain, day, closest):
    return int(result(api.get(
        chain, module="block", action="getblocknobytime",
        timestamp=timestamp(day), closest=closest,
    )))


def period_bounds(api, chain):
    first = block_number(api, chain, START, "after")
    last = int(result(api.get(
        chain, module="block", action="getblocknobytime",
        timestamp=timestamp(END) - 1, closest="before",
    )))
    if first > last:
        raise ValueError("Invalid block range")
    return first, last


def sample_wallets(api, block_number_value):
    wallets = {}
    for number in range(block_number_value, block_number_value + 100):
        data = api.get(1, module="proxy", action="eth_getBlockByNumber",
                       tag=hex(number), boolean="true")
        block = data.get("result")
        if not isinstance(block, dict) or "transactions" not in block:
            raise ValueError("Could not read the sample block")
        if int(block["number"], 16) != number:
            raise ValueError("Wrong sample block")
        for tx in sorted(block["transactions"], key=lambda tx: int(tx["transactionIndex"], 16)):
            address = tx["from"].lower()
            if address not in wallets:
                wallets[address] = {"address": address, "source_block": number,
                                    "source_tx": tx["hash"]}
            if len(wallets) == SAMPLE_SIZE:
                return list(wallets.values())
    raise ValueError("Not enough distinct senders in the sample blocks")


def discover_candidates(api, bounds):
    """Collect far more than 20 senders per network from random blocks."""
    candidates = {}
    for chain, (first, last) in bounds.items():
        target = CANDIDATES_PER_CHAIN
        rng = random.Random(SAMPLE_SEED + chain)
        found = 0
        used = set()
        attempts = 0
        span = last - first + 1
        while found < target and len(used) < span and attempts < 300:
            attempts += 1
            number = rng.randint(first, last)
            if number in used:
                continue
            used.add(number)
            data = api.get(chain, module="proxy", action="eth_getBlockByNumber",
                           tag=hex(number), boolean="true")
            block = data.get("result")
            if not isinstance(block, dict) or not isinstance(block.get("transactions"), list):
                raise ValueError("Could not read the sample block")
            for tx in sorted(block["transactions"],
                             key=lambda item: int(item.get("transactionIndex", "0x0"), 16)):
                address = (tx.get("from") or "").lower()
                if not re.fullmatch(r"0x[0-9a-f]{40}", address) or address == ZERO_ADDRESS:
                    continue
                if address in candidates:
                    continue
                candidates[address] = {
                    "address": address,
                    "source_chain": chain,
                    "source_block": number,
                    "source_tx": tx.get("hash", ""),
                }
                found += 1
                if found == target:
                    break
        print(f"{CHAINS[chain]}: {found} candidate addresses from {len(used)} blocks")
    if not candidates:
        raise ValueError("No candidate addresses found")
    return list(candidates.values())


def screen_candidates(api, candidates, bounds, folder, progress):
    """Check on every network whether the address appears in the period.

    Only the first SCREEN_OFFSET transactions are requested. The goal is chain
    presence and a rough activity tie-breaker, not the final counts.
    """
    path = folder / "screening.json"
    total = len(candidates) * len(bounds)
    for candidate in candidates:
        address = candidate["address"]
        for chain, (first, last) in bounds.items():
            key = f"{chain}:{address}"
            if key in progress:
                continue
            data = api.get(chain, module="account", action="txlist", address=address,
                           startblock=first, endblock=last, page=1,
                           offset=SCREEN_OFFSET, sort="asc")
            rows = result(data, empty=True)
            if not isinstance(rows, list):
                raise ValueError("Invalid screening response")
            progress[key] = {
                "chain_id": chain,
                "has": bool(rows),
                "sample_count": len(rows),
                "outgoing_sample": sum(
                    1 for tx in rows if (tx.get("from") or "").lower() == address
                ),
            }
            if len(progress) % 25 == 0:
                save(path, progress)
                print(f"screened {len(progress)}/{total} address/network pairs")
    save(path, progress)
    return progress


def rank_key(record):
    return (record["n_chains"], record["n_chains_out"],
            record["outgoing_sample"], record["sample_count"])


def rank_candidates(candidates, progress):
    records = []
    for candidate in candidates:
        address = candidate["address"]
        entries = [progress[f"{chain}:{address}"] for chain in CHAINS]
        records.append({
            "address": address,
            "n_chains": sum(1 for entry in entries if entry["has"]),
            "n_chains_out": sum(1 for entry in entries if entry["outgoing_sample"] > 0),
            "outgoing_sample": sum(entry["outgoing_sample"] for entry in entries),
            "sample_count": sum(entry["sample_count"] for entry in entries),
            "chains": [CHAINS[chain] for chain in CHAINS
                       if progress[f"{chain}:{address}"]["has"]],
            "source_chain": candidate["source_chain"],
            "source_block": candidate["source_block"],
            "source_tx": candidate["source_tx"],
        })
    return records


def select_wallets(records, size=SAMPLE_SIZE):
    """Pick the most multichain addresses while keeping 2- and 3+-chain cases."""
    ranked = sorted(records, key=rank_key, reverse=True)
    two_chain = [record for record in ranked if record["n_chains"] == 2]
    three_plus = [record for record in ranked if record["n_chains"] >= 3]
    reserve_two = min(MIN_TWO_CHAIN, len(two_chain))
    reserve_three = min(MIN_THREE_CHAIN, len(three_plus))
    base_size = max(0, size - reserve_two - reserve_three)
    chosen = ranked[:base_size]
    selected = {record["address"] for record in chosen}

    def fill(pool, minimum, predicate):
        while sum(1 for record in chosen if predicate(record)) < minimum:
            candidate = next((record for record in pool
                              if record["address"] not in selected), None)
            if candidate is None:
                return
            chosen.append(candidate)
            selected.add(candidate["address"])

    fill(two_chain, reserve_two, lambda record: record["n_chains"] == 2)
    fill(three_plus, reserve_three, lambda record: record["n_chains"] >= 3)
    for record in ranked:
        if len(chosen) >= size:
            break
        if record["address"] not in selected:
            chosen.append(record)
            selected.add(record["address"])
    return sorted(chosen, key=rank_key, reverse=True)


def write_wallets(path, wallets):
    fields = ["address", "n_chains", "chains", "n_chains_out", "outgoing_sample",
              "sample_count", "source_chain", "source_block", "source_tx"]
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for wallet in wallets:
            writer.writerow({**wallet, "chains": "|".join(wallet["chains"])})


def collect_all(api, wallets, bounds, target, manifest):
    for endpoint in ENDPOINTS:
        for wallet in wallets:
            address = wallet["address"]
            for chain, (first, last) in bounds.items():
                already = any(
                    entry.get("address") == address
                    and entry.get("chain_id") == chain
                    and entry.get("endpoint") == endpoint
                    for entry in manifest["coverage"]
                )
                if already:
                    continue
                rows = fetch_endpoint(api, endpoint, chain, address, first, last)
                subdir = ENDPOINT_SUBDIRS[endpoint]
                path = (target / subdir / f"{chain}_{address}.json") if subdir else (
                    target / f"{chain}_{address}.json")
                save(path, rows)
                manifest["coverage"].append({
                    "address": address,
                    "chain_id": chain,
                    "endpoint": endpoint,
                    "startblock": first,
                    "endblock": last,
                    "records": len(rows),
                })
                save(target / "manifest.json", manifest)
                print(f"{endpoint} {CHAINS[chain]} {address}: {len(rows)} records")


def selection_summary(wallets):
    counts = {}
    for wallet in wallets:
        chains = int(wallet.get("n_chains", 0))
        counts[str(chains)] = counts.get(str(chains), 0) + 1
    return counts


def main():
    target = ROOT / "data" / "real"
    manifest_path = target / "manifest.json"
    if target.exists() and not manifest_path.exists():
        raise SystemExit("Existing data/real has no manifest")
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    if manifest:
        if manifest.get("complete"):
            raise SystemExit("Collection already complete; existing data is kept")
        if (manifest["start"], manifest["end"]) != (START, END):
            raise SystemExit("Existing dataset does not match the study settings")
        if {int(k): v for k, v in manifest["chains"].items()} != CHAINS:
            raise SystemExit("Existing dataset has different networks")
        if list(manifest.get("endpoints", [])) != list(ENDPOINTS):
            raise SystemExit("Existing dataset has different endpoints")

    key = os.environ.get("ETHERSCAN_API_KEY") or getpass("Etherscan V2 API key: ").strip()
    if not key:
        raise SystemExit("An API key is required")
    api = Etherscan(key, target / "raw")
    manifest = manifest or {
        "kind": "real",
        "complete": False,
        "start": START,
        "end": END,
        "chains": CHAINS,
        "endpoints": list(ENDPOINTS),
        "coverage": [],
        "selection": "Ten addresses active in exactly two networks and ten active "
                     "in all three, from the fully screened candidates",
    }
    save(manifest_path, manifest)
    try:
        bounds = {chain: period_bounds(api, chain) for chain in CHAINS}

        wallets_path = target / "wallets.csv"
        if wallets_path.exists():
            with wallets_path.open() as file:
                wallets = list(csv.DictReader(file))
            selection = manifest.get("selection", {})
        else:
            candidates_path = target / "candidates.json"
            if candidates_path.exists():
                candidates = json.loads(candidates_path.read_text())
            else:
                candidates = discover_candidates(api, bounds)
                save(candidates_path, candidates)

            screen_dir = target / "screen"
            screen_path = screen_dir / "screening.json"
            progress = json.loads(screen_path.read_text()) if screen_path.exists() else {}
            progress = screen_candidates(api, candidates, bounds, screen_dir, progress)

            records = rank_candidates(candidates, progress)
            chosen = select_wallets(records, SAMPLE_SIZE)
            write_wallets(wallets_path, chosen)
            wallets = chosen
            selection = {"candidates": len(candidates), "screened_pairs": len(progress)}

        manifest["wallets"] = [wallet["address"] for wallet in wallets]
        manifest["selection"] = {
            **selection,
            "selected": len(wallets),
            "by_chain_count": selection_summary(wallets),
            "seed": SAMPLE_SEED,
        }
        save(manifest_path, manifest)

        collect_all(api, wallets, bounds, target, manifest)
        manifest["complete"] = True
    finally:
        save(manifest_path, manifest)


if __name__ == "__main__":
    main()
