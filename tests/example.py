from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collect import save
from settings import CHAINS, END, START, timestamp

A, B, C = ["0x" + digit * 40 for digit in "123"]


def transaction(number, day, sender=A, recipient=B, failed=False):
    return {"hash": "0x" + f"{number:064x}", "timeStamp": str(timestamp(day)),
            "from": sender, "to": recipient, "isError": str(int(failed)),
            "blockNumber": str(number)}


def make_example(folder):
    rows = {
        1: [transaction(1, START), transaction(2, "2026-09-02", A, A),
            transaction(3, "2026-09-10", B, A, True),
            transaction(4, "2026-11-30", A, B)],
        137: [transaction(1, START, A, C), transaction(5, "2026-10-13", B, C)],
        42161: [transaction(6, "2026-09-20", A, B)],
    }
    manifest = {"kind": "synthetic", "complete": True, "start": START, "end": END,
                "chains": CHAINS, "wallets": [A, B, C], "coverage": [],
                "selection": "Artificial addresses and transactions for checking the code only"}
    for wallet in manifest["wallets"]:
        for chain, transactions in rows.items():
            own = [tx for tx in transactions if wallet in (tx["from"], tx["to"])]
            save(folder / f"{chain}_{wallet}.json", own)
            manifest["coverage"].append({"address": wallet, "chain_id": chain, "records": len(own)})
    save(folder / "manifest.json", manifest)


if __name__ == "__main__":
    make_example(Path(__file__).resolve().parents[1] / "data" / "demo")
