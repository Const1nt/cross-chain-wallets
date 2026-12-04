import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
import collect

from analyze import calculate, inactive_periods, load_data, run
from collect import fetch_endpoint, rank_candidates, result, sample_wallets, select_wallets, transactions
from settings import CHAINS, END, MIN_THREE_CHAIN, MIN_TWO_CHAIN, START
from tests.example import A, B, C, make_example, transaction


def ok(rows):
    return {"status": "1", "message": "OK", "result": rows}


class FakeAPI:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def get(self, chain, **params):
        self.calls.append(params)
        return next(self.replies)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        make_example(self.folder)

    def test_counts_self_transfer_failures_and_multichain(self):
        manifest, tx = load_data(self.folder)
        self.assertEqual(len(tx), 7)
        summary, gaps, daily = calculate(tx, manifest["wallets"])
        all_chains = summary[summary.network == "All chains"].set_index("wallet")
        self.assertEqual(all_chains.loc[A, "outgoing"], 5)
        self.assertEqual(all_chains.loc[A, "incoming"], 1)
        self.assertEqual(all_chains.loc[A, "active_days"], 4)
        self.assertEqual(all_chains.loc[A, "active_chains"], 3)
        self.assertEqual(all_chains.loc[A, "multichain_days"], 1)
        self.assertAlmostEqual(all_chains.loc[A, "tx_per_day"], 5 / 91)
        self.assertEqual(all_chains.loc[B, "failed"], 1)
        self.assertEqual(all_chains.loc[B, "successful"], 1)
        self.assertEqual(all_chains.loc[C, "outgoing"], 0)
        self.assertEqual(all_chains.loc[C, "incoming"], 2)
        self.assertEqual(gaps[(gaps.wallet == C) & (gaps.network == "All chains")].days.tolist(), [91])
        self.assertEqual(daily.outgoing.sum(), 7)

    def test_missing_coverage_is_not_zero(self):
        path = self.folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["coverage"].pop(0)
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "Not all"):
            load_data(self.folder)
        manifest["complete"] = False
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            load_data(self.folder)

    def test_window_and_duplicate_copies(self):
        path = self.folder / f"1_{A}.json"
        rows = json.loads(path.read_text())
        rows += [rows[0], transaction(90, "2026-08-31", A, A), transaction(91, END, A, A)]
        path.write_text(json.dumps(rows))
        manifest_path = self.folder / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["coverage"][0]["records"] = len(rows)
        manifest_path.write_text(json.dumps(manifest))
        _, tx = load_data(self.folder)
        self.assertEqual(len(tx), 7)
        self.assertEqual(tx.time.min(), pd.Timestamp(START, tz="UTC"))

    def test_inactivity_includes_window_edges_and_seven_days(self):
        days = pd.date_range("2026-09-01", periods=30, tz="UTC")
        periods = inactive_periods([days[7], days[15], days[23]], days)
        self.assertEqual([p["days"] for p in periods], [7, 7, 7])
        self.assertEqual(periods[0]["start"], "2026-09-01")
        self.assertEqual(inactive_periods([], days)[0]["days"], 30)

    def test_complete_empty_dataset(self):
        path = self.folder / "manifest.json"
        manifest = json.loads(path.read_text())
        for entry in manifest["coverage"]:
            entry["records"] = 0
            (self.folder / f'{entry["chain_id"]}_{entry["address"]}.json').write_text("[]")
        path.write_text(json.dumps(manifest))
        summary, gaps, daily = run(self.folder)
        self.assertEqual(summary.outgoing.sum(), 0)
        self.assertEqual(set(gaps.days), {91})
        self.assertEqual(daily.outgoing.sum(), 0)
        self.assertTrue((self.folder / "results" / "timeline.png").exists())


class CollectionTests(unittest.TestCase):
    def test_saved_response_is_reused_without_network(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            collect.save(folder / "00001.json", {"chain_id": 1,
                "parameters": {"module": "block", "action": "getblocknobytime"},
                "response": ok("123")})
            api = collect.Etherscan("test-only", folder)
            with patch("collect.urlopen", side_effect=AssertionError("Unexpected network request")):
                data = api.get(1, module="block", action="getblocknobytime")
            self.assertEqual(data, ok("123"))
            self.assertEqual(api.calls, 1)

    def test_pagination(self):
        api = FakeAPI([ok([transaction(1, START), transaction(2, START)]),
                       ok([transaction(3, START)])])
        with patch("collect.PAGE_SIZE", 2):
            rows = transactions(api, 1, A, 1, 10)
        self.assertEqual(len(rows), 3)
        self.assertEqual([c["page"] for c in api.calls], [1, 2])

    def test_repeated_page_stops_collection(self):
        api = FakeAPI([ok([transaction(1, START)]), ok([transaction(1, START)])])
        with patch("collect.PAGE_SIZE", 1), self.assertRaisesRegex(ValueError, "Repeated"):
            transactions(api, 1, A, 1, 10)

    def test_large_history_continues_at_last_block(self):
        rows = [transaction(i, START) for i in range(1, 12)]
        rows[9]["blockNumber"] = "9"
        api = FakeAPI([ok([row]) for row in rows[:10] + rows[8:]] + [ok([])])
        with patch("collect.PAGE_SIZE", 1):
            result_rows = transactions(api, 1, A, 1, 20)
        self.assertEqual(len(result_rows), 11)
        self.assertEqual(api.calls[10]["page"], 1)
        self.assertEqual(api.calls[10]["startblock"], 9)

    def test_empty_response_is_distinct_from_error(self):
        self.assertEqual(result({"status": "0", "message": "No transactions found",
                                 "result": []}, True), [])
        self.assertEqual(result({"status": "0", "message": "No internal transactions found",
                                 "result": []}, True), [])
        self.assertEqual(result({"status": "0", "message": "No token transfers found",
                                 "result": []}, True), [])
        with self.assertRaises(RuntimeError):
            result({"status": "0", "message": "NOTOK", "result": "rate limit"}, True)

    def test_sample_follows_transaction_order(self):
        block = {"number": "0xa", "transactions": [
            {"from": B, "hash": "b", "transactionIndex": "0x2"},
            {"from": A, "hash": "a", "transactionIndex": "0x0"},
            {"from": A, "hash": "c", "transactionIndex": "0x1"}]}
        with patch("collect.SAMPLE_SIZE", 2):
            wallets = sample_wallets(FakeAPI([{"result": block}]), 10)
        self.assertEqual([row["address"] for row in wallets], [A, B])

    def test_internal_transactions_are_kept_per_trace(self):
        rows = [
            {"hash": "0x" + "a" * 64, "traceId": "0", "blockNumber": "1",
             "from": A, "to": B, "value": "1"},
            {"hash": "0x" + "a" * 64, "traceId": "1", "blockNumber": "1",
             "from": A, "to": C, "value": "2"},
        ]
        rows = fetch_endpoint(FakeAPI([ok(rows)]), "internal", 1, A, 1, 10)
        self.assertEqual(len(rows), 2)

    def test_collect_all_writes_every_endpoint(self):
        row = {"hash": "0x" + "1" * 64, "timeStamp": str(collect.timestamp(START)),
               "from": A, "to": B, "isError": "0", "blockNumber": "5",
               "traceId": "0", "contractAddress": C, "value": "1"}

        class DatasetAPI:
            def get(self, chain, **params):
                return ok([row])

        with TemporaryDirectory() as temp:
            target = Path(temp)
            manifest = {"coverage": []}
            collect.collect_all(
                DatasetAPI(), [{"address": A}],
                {chain: (1, 10) for chain in CHAINS}, target, manifest,
            )
            self.assertEqual(len(manifest["coverage"]), len(CHAINS) * len(collect.ENDPOINTS))
            self.assertTrue((target / f"1_{A}.json").exists())
            self.assertTrue((target / "internal" / f"1_{A}.json").exists())
            self.assertTrue((target / "tokentx" / f"1_{A}.json").exists())

    def test_rank_candidates_counts_networks(self):
        candidate = {"address": A, "source_chain": 1, "source_block": 1, "source_tx": "x"}
        progress = {
            f"{chain}:{A}": {
                "chain_id": chain,
                "has": chain in (1, 137),
                "sample_count": 2,
                "outgoing_sample": 1,
            }
            for chain in CHAINS
        }
        records = rank_candidates([candidate], progress)
        self.assertEqual(records[0]["n_chains"], 2)
        self.assertEqual(records[0]["chains"], ["Ethereum", "Polygon"])

    def test_selection_keeps_two_and_three_chain_cases(self):
        records = []
        for index in range(30):
            if index < 5:
                chains = 4
            elif index < 10:
                chains = 3
            elif index < 20:
                chains = 2
            else:
                chains = 1
            records.append({
                "address": f"0x{index:040x}",
                "n_chains": chains,
                "n_chains_out": chains,
                "outgoing_sample": 100 - index,
                "sample_count": 100 - index,
                "chains": ["Ethereum"] * chains,
                "source_chain": 1,
                "source_block": 1,
                "source_tx": "x",
            })
        chosen = select_wallets(records, 20)
        self.assertEqual(len(chosen), 20)
        self.assertEqual(len({record["address"] for record in chosen}), 20)
        self.assertGreaterEqual(sum(1 for record in chosen if record["n_chains"] == 2),
                                MIN_TWO_CHAIN)
        self.assertGreaterEqual(sum(1 for record in chosen if record["n_chains"] >= 3),
                                MIN_THREE_CHAIN)


if __name__ == "__main__":
    unittest.main()
