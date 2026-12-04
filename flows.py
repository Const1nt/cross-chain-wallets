"""Flows and token analysis for the collected dataset.

Reads the normal, internal and token-transfer histories from data/real and
writes per-wallet flow tables, token summaries, daily flows and five plots.
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from settings import CHAINS, END, START

ROOT = Path(__file__).resolve().parent
WEI = 10 ** 18


def read(folder, chain, address, endpoint, expected):
    if endpoint == "normal":
        path = folder / f"{chain}_{address}.json"
    elif endpoint == "internal":
        path = folder / "internal" / f"{chain}_{address}.json"
    else:
        path = folder / "tokentx" / f"{chain}_{address}.json"
    rows = json.loads(path.read_text())
    if len(rows) != expected:
        raise ValueError(f"Record count mismatch in {path}: {len(rows)} != {expected}")
    return rows


def load(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if not manifest.get("complete"):
        raise ValueError("Collection is incomplete")
    wallets = manifest["wallets"]
    coverage = {
        (entry["address"], entry["chain_id"], entry["endpoint"]): entry["records"]
        for entry in manifest["coverage"]
    }
    normal, internal, tokens = [], [], []
    for wallet in wallets:
        for chain in CHAINS:
            for tx in read(folder, chain, wallet, "normal",
                           coverage[(wallet, chain, "normal")]):
                normal.append({
                    "wallet": wallet,
                    "chain_id": chain,
                    "hash": tx["hash"].lower(),
                    "time": pd.to_datetime(int(tx["timeStamp"]), unit="s", utc=True),
                    "from": (tx.get("from") or "").lower(),
                    "to": (tx.get("to") or "").lower(),
                    "value": int(tx.get("value") or 0) / WEI,
                    "gas_used": int(tx.get("gasUsed") or 0),
                    "fee": int(tx.get("gasUsed") or 0) * int(tx.get("gasPrice") or 0) / WEI,
                    "failed": tx.get("isError") == "1",
                    "method": tx.get("functionName") or tx.get("methodId") or "",
                })
            for tx in read(folder, chain, wallet, "internal",
                           coverage[(wallet, chain, "internal")]):
                internal.append({
                    "wallet": wallet,
                    "chain_id": chain,
                    "hash": tx["hash"].lower(),
                    "trace_id": str(tx.get("traceId", "")),
                    "time": pd.to_datetime(int(tx["timeStamp"]), unit="s", utc=True),
                    "from": (tx.get("from") or "").lower(),
                    "to": (tx.get("to") or "").lower(),
                    "value": int(tx.get("value") or 0) / WEI,
                    "failed": tx.get("isError") == "1",
                    "type": tx.get("type", ""),
                })
            for tx in read(folder, chain, wallet, "tokentx",
                           coverage[(wallet, chain, "tokentx")]):
                decimals = int(tx.get("tokenDecimal") or 0)
                tokens.append({
                    "wallet": wallet,
                    "chain_id": chain,
                    "hash": tx["hash"].lower(),
                    "time": pd.to_datetime(int(tx["timeStamp"]), unit="s", utc=True),
                    "token": (tx.get("contractAddress") or "").lower(),
                    "symbol": tx.get("tokenSymbol") or "?",
                    "decimals": decimals,
                    "value": int(tx.get("value") or 0) / (10 ** decimals),
                    "from": (tx.get("from") or "").lower(),
                    "to": (tx.get("to") or "").lower(),
                })
    normal = pd.DataFrame(normal)
    internal = pd.DataFrame(internal)
    tokens = pd.DataFrame(tokens)
    for frame in (normal, internal, tokens):
        if not frame.empty:
            frame["day"] = frame["time"].dt.floor("D")
    return manifest, normal, internal, tokens


def flows_summary(wallets, normal, internal, tokens):
    def outgoing(frame):
        return frame[frame["from"].isin(wallets)].assign(wallet=frame["from"])

    def incoming(frame):
        selected = frame[frame["to"].isin(wallets)
                        & (frame["from"] != frame["to"])].copy()
        selected["wallet"] = selected["to"]
        return selected

    normal_out = outgoing(normal).groupby(["wallet", "chain_id"]).agg(
        normal_out=("hash", "size"), normal_out_value=("value", "sum"),
        failed_out=("failed", "sum"), gas_used=("gas_used", "sum"),
        fee=("fee", "sum"))
    normal_in = incoming(normal).groupby(["wallet", "chain_id"]).agg(
        normal_in=("hash", "size"), normal_in_value=("value", "sum"))
    internal_out = outgoing(internal).groupby(["wallet", "chain_id"]).agg(
        internal_out=("hash", "size"), internal_out_value=("value", "sum"))
    internal_in = incoming(internal).groupby(["wallet", "chain_id"]).agg(
        internal_in=("hash", "size"), internal_in_value=("value", "sum"))
    token_out = outgoing(tokens).groupby(["wallet", "chain_id"]).agg(
        token_out=("hash", "size"))
    token_in = incoming(tokens).groupby(["wallet", "chain_id"]).agg(
        token_in=("hash", "size"))
    unique = tokens.assign(wallet=None)
    unique = pd.concat([
        outgoing(tokens)[["wallet", "chain_id", "token"]],
        incoming(tokens)[["wallet", "chain_id", "token"]],
    ]).drop_duplicates().groupby(["wallet", "chain_id"]).agg(unique_tokens=("token", "nunique"))

    table = pd.concat([normal_out, normal_in, internal_out, internal_in,
                       token_out, token_in, unique], axis=1).fillna(0)
    table = table.reset_index()
    table["network"] = table["chain_id"].map(CHAINS)
    table["net_normal"] = (table["normal_in_value"] - table["normal_out_value"]
                           - table["fee"])
    columns = ["wallet", "network", "chain_id", "normal_out", "normal_in",
               "normal_out_value", "normal_in_value", "failed_out", "gas_used",
               "fee", "net_normal", "internal_out", "internal_in",
               "internal_out_value", "internal_in_value", "token_out",
               "token_in", "unique_tokens"]
    return table[columns].sort_values(["wallet", "chain_id"])


def token_table(tokens):
    rows = []
    for (wallet, chain, token, symbol, decimals), group in tokens.groupby(
            ["wallet", "chain_id", "token", "symbol", "decimals"]):
        out = group[group["from"] == wallet]
        inc = group[(group["to"] == wallet) & (group["from"] != group["to"])]
        rows.append({
            "wallet": wallet, "network": CHAINS[chain], "chain_id": chain,
            "token": token, "symbol": symbol, "decimals": decimals,
            "out_count": len(out), "in_count": len(inc),
            "out_value": out["value"].sum(), "in_value": inc["value"].sum(),
        })
    return pd.DataFrame(rows).sort_values(
        ["wallet", "chain_id", "out_count", "in_count"], ascending=[True, True, False, False])


def daily_table(wallets, normal, internal, tokens):
    def out(frame):
        return frame[frame["from"].isin(wallets)].assign(wallet=frame["from"])

    def inc(frame):
        selected = frame[frame["to"].isin(wallets)
                        & (frame["from"] != frame["to"])].copy()
        selected["wallet"] = selected["to"]
        return selected

    parts = []
    for label, frame, prefix in (("normal", normal, "normal"), ("internal", internal, "internal")):
        out_daily = out(frame).groupby(["wallet", "chain_id", "day"]).agg(
            **{f"{prefix}_out": ("hash", "size"), f"{prefix}_out_value": ("value", "sum")})
        in_daily = inc(frame).groupby(["wallet", "chain_id", "day"]).agg(
            **{f"{prefix}_in": ("hash", "size"), f"{prefix}_in_value": ("value", "sum")})
        parts.extend([out_daily, in_daily])
    token_daily = out(tokens).groupby(["wallet", "chain_id", "day"]).agg(
        token_out=("hash", "size"))
    token_in_daily = inc(tokens).groupby(["wallet", "chain_id", "day"]).agg(
        token_in=("hash", "size"))
    parts.extend([token_daily, token_in_daily])
    table = pd.concat(parts, axis=1).fillna(0).reset_index()
    table["network"] = table["chain_id"].map(CHAINS)
    return table.sort_values(["wallet", "chain_id", "day"])


def method_table(wallets, normal):
    out = normal[normal["from"].isin(wallets)].assign(wallet=normal["from"])
    table = out.groupby(["wallet", "chain_id", "method"]).agg(
        count=("hash", "size"), value=("value", "sum")).reset_index()
    table["network"] = table["chain_id"].map(CHAINS)
    return table.sort_values(["wallet", "count"], ascending=[True, False])


def _dates(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))


def charts(folder, normal, internal, tokens, wallets, summary):
    days = pd.date_range(START, END, inclusive="left", tz="UTC")
    days = pd.DatetimeIndex(days)

    def daily_counts(frame, direction):
        if direction == "out":
            part = frame[frame["from"].isin(wallets)].assign(wallet=frame["from"])
        else:
            part = frame[frame["to"].isin(wallets) & (frame["from"] != frame["to"])].copy()
            part["wallet"] = part["to"]
        return part.groupby(["day", "chain_id"]).size()

    normal_out = daily_counts(normal, "out")
    normal_in = daily_counts(normal, "in")
    token_out = daily_counts(tokens, "out")
    token_in = daily_counts(tokens, "in")

    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharex=True)
    for column, chain in enumerate(CHAINS):
        name = CHAINS[chain]
        ax = axes[0, column]
        out_series = normal_out.xs(chain, level="chain_id").reindex(days, fill_value=0) \
            if chain in normal_out.index.get_level_values("chain_id") else pd.Series(0, index=days)
        in_series = normal_in.xs(chain, level="chain_id").reindex(days, fill_value=0) \
            if chain in normal_in.index.get_level_values("chain_id") else pd.Series(0, index=days)
        ax.bar(days, out_series, width=0.8, color="#2563EB", label="out")
        ax.bar(days, in_series, width=0.8, color="#94A3B8", label="in", alpha=0.7)
        ax.set_title(name, fontsize=12, loc="left")
        ax.set_ylabel("Normal transactions")
        ax.grid(axis="y", alpha=0.2)
        _dates(ax)

        ax = axes[1, column]
        t_out = token_out.xs(chain, level="chain_id").reindex(days, fill_value=0) \
            if chain in token_out.index.get_level_values("chain_id") else pd.Series(0, index=days)
        t_in = token_in.xs(chain, level="chain_id").reindex(days, fill_value=0) \
            if chain in token_in.index.get_level_values("chain_id") else pd.Series(0, index=days)
        ax.bar(days, t_out, width=0.8, color="#0F766E", label="out")
        ax.bar(days, t_in, width=0.8, color="#CBD5E1", label="in", alpha=0.8)
        ax.set_ylabel("Token transfers")
        ax.grid(axis="y", alpha=0.2)
        _dates(ax)
    axes[0, 0].legend(frameon=False, fontsize=8, loc="upper left")
    axes[1, 0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle("Daily normal and token flows by network",
                 fontsize=14, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(folder / "flows.png", dpi=160)
    plt.close(fig)

    # Gas: horizontal, log scale, sorted.
    gas = normal[normal["from"].isin(wallets)].pivot_table(
        index="wallet", columns="chain_id", values="gas_used",
        aggfunc="sum", fill_value=0).reindex(wallets).fillna(0)
    gas = gas.loc[gas.sum(axis=1).sort_values(ascending=False).index]
    labels = [f"W{wallets.index(w) + 1}" for w in gas.index]
    fig, ax = plt.subplots(figsize=(11, 8))
    left = np.zeros(len(gas))
    colours = {1: "#2563EB", 137: "#7C3AED", 42161: "#0F766E"}
    for chain in CHAINS:
        if chain in gas:
            ax.barh(labels, gas[chain], left=left,
                    color=colours.get(chain, "#94A3B8"), label=CHAINS[chain])
            left += gas[chain].values
    ax.set_xscale("log")
    ax.set_yticks(range(len(labels)), labels)
    ax.invert_yaxis()
    ax.set_xlabel("Gas used (log scale)")
    ax.set_title("Gas used by outgoing normal transactions", loc="left")
    ax.legend(frameon=False, fontsize=8, loc="center left", bbox_to_anchor=(1.01, 0.5))
    ax.grid(axis="x", alpha=0.2)
    fig.tight_layout()
    fig.savefig(folder / "gas.png", dpi=160)
    plt.close(fig)

    # Tokens: top contracts, in/out stacked, coloured by chain.
    token_counts = tokens.groupby(["token", "symbol", "chain_id"]).size()
    totals = token_counts.groupby(level="token").sum().sort_values(ascending=False).head(8)
    rows = []
    for token in totals.index:
        symbol = token_counts.xs(token, level="token").index.get_level_values("symbol")[0]
        chain = token_counts.xs(token, level="token").index.get_level_values("chain_id")[0]
        part = tokens[tokens["token"] == token]
        out_count = int((part["from"].isin(wallets)).sum())
        in_count = int((part["to"].isin(wallets) & (part["from"] != part["to"])).sum())
        rows.append((f"{symbol} · {token[:6]}", CHAINS[chain], out_count, in_count))
    labels = [row[0] for row in rows][::-1]
    out_values = [row[2] for row in rows][::-1]
    in_values = [row[3] for row in rows][::-1]
    chain_names = [row[1] for row in rows][::-1]
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.barh(labels, out_values, color="#0F766E", label="out")
    ax.barh(labels, in_values, left=out_values, color="#CBD5E1", label="in")
    for index, (out_value, in_value, chain_name) in enumerate(zip(out_values, in_values, chain_names)):
        ax.text(out_value + in_value + 20, index, f"{out_value + in_value:,} · {chain_name}",
                va="center", fontsize=8, color="#1F2937")
    ax.set_xlabel("Transfers")
    ax.set_title("Top token contracts by transfers", loc="left")
    ax.legend(frameon=False, fontsize=8)
    ax.grid(axis="x", alpha=0.2)
    fig.tight_layout()
    fig.savefig(folder / "tokens.png", dpi=160)
    plt.close(fig)

    # Slide-sized version: six contracts, larger labels.
    rows = rows[:6]
    labels = [row[0] for row in rows][::-1]
    out_values = [row[2] for row in rows][::-1]
    in_values = [row[3] for row in rows][::-1]
    chain_names = [row[1] for row in rows][::-1]
    fig, ax = plt.subplots(figsize=(10, 5.2))
    ax.barh(labels, out_values, color="#0F766E", label="out")
    ax.barh(labels, in_values, left=out_values, color="#CBD5E1", label="in")
    for index, (out_value, in_value, chain_name) in enumerate(zip(out_values, in_values, chain_names)):
        ax.text(out_value + in_value + 40, index, f"{out_value + in_value:,} · {chain_name}",
                va="center", fontsize=11, color="#1F2937")
    ax.set_xlabel("Transfers", fontsize=12)
    ax.set_title("Top token contracts", loc="left", fontsize=15)
    ax.tick_params(labelsize=12)
    ax.legend(frameon=False, fontsize=10)
    ax.grid(axis="x", alpha=0.2)
    fig.tight_layout()
    fig.savefig(folder / "tokens_slide.png", dpi=180)
    plt.close(fig)

    # Scatter: activity vs token turnover, bubble = failures.
    agg = summary.groupby("wallet").agg(
        outgoing=("normal_out", "sum"), failed=("failed_out", "sum"),
        token_out=("token_out", "sum"), token_in=("token_in", "sum"),
        gas=("gas_used", "sum")).reset_index()
    agg["tokens"] = agg["token_out"] + agg["token_in"]
    agg["per_day"] = agg["outgoing"] / 91
    agg = agg[agg["tokens"] > 0].copy()
    labels_all = [f"W{wallets.index(w) + 1}" for w in agg["wallet"]]
    cohorts = ["High-volume" if p >= 20 else "Active" if p >= 0.5 else "Low-activity"
               for p in agg["per_day"]]
    colours = {"High-volume": "#B91C1C", "Active": "#0F766E", "Low-activity": "#94A3B8"}
    fig, ax = plt.subplots(figsize=(10, 6))
    for cohort in ("High-volume", "Active", "Low-activity"):
        mask = [value == cohort for value in cohorts]
        ax.scatter(agg["outgoing"][mask], agg["tokens"][mask],
                   s=np.minimum(500, np.maximum(30, agg["failed"][mask] * 1.5 + 20)),
                   color=colours[cohort], alpha=0.85, label=cohort, edgecolor="white")
    for position, (_, row) in enumerate(agg.iterrows()):
        label = labels_all[position]
        if label in ("W1", "W2", "W13", "W14", "W15"):
            ax.annotate(label, (row["outgoing"], row["tokens"]),
                        textcoords="offset points", xytext=(6, 4),
                        fontsize=9, fontweight="bold")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Outgoing normal transactions (log)")
    ax.set_ylabel("Token transfers, in + out (log)")
    ax.set_title("Activity against token turnover", loc="left")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(folder / "scatter.png", dpi=160)
    plt.close(fig)


def run(folder=ROOT / "data" / "real"):
    manifest, normal, internal, tokens = load(folder)
    wallets = manifest["wallets"]
    output = folder / "results"
    output.mkdir(exist_ok=True)
    summary = flows_summary(wallets, normal, internal, tokens)
    token_summary = token_table(tokens)
    daily = daily_table(wallets, normal, internal, tokens)
    methods = method_table(wallets, normal)
    summary.to_csv(output / "flows_summary.csv", index=False)
    token_summary.to_csv(output / "token_summary.csv", index=False)
    daily.to_csv(output / "daily_flows.csv", index=False)
    methods.to_csv(output / "method_summary.csv", index=False)
    charts(output, normal, internal, tokens, wallets, summary)
    print("flows:", len(summary), "wallet/network rows")
    print("tokens:", len(token_summary), "wallet/network/token rows")
    print("daily:", len(daily), "rows")
    print("methods:", len(methods), "rows")
    print("normal:", len(normal), "internal:", len(internal), "token:", len(tokens))
    return summary, token_summary, daily


if __name__ == "__main__":
    run()
