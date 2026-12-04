import argparse
import json
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LogNorm

from settings import CHAINS, END, INACTIVE_DAYS, START

ROOT = Path(__file__).resolve().parent
COLUMNS = ["chain_id", "hash", "time", "from", "to", "failed"]


def load_data(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if not manifest.get("complete"):
        raise ValueError("Collection is incomplete; missing data cannot be treated as inactivity")
    if (manifest["start"], manifest["end"]) != (START, END):
        raise ValueError("Dataset dates do not match settings.py")
    if {int(k): v for k, v in manifest["chains"].items()} != CHAINS:
        raise ValueError("Dataset chains do not match settings.py")
    wallets = manifest["wallets"]
    if not wallets or len(set(wallets)) != len(wallets):
        raise ValueError("Wallet list is empty or contains duplicates")
    if any(not re.fullmatch(r"0x[0-9a-f]{40}", w) for w in wallets):
        raise ValueError("Invalid address in the dataset")
    expected = {(w, chain) for w in wallets for chain in CHAINS}
    normal_entries = [
        c for c in manifest["coverage"] if c.get("endpoint", "normal") == "normal"
    ]
    coverage = {(c["address"], c["chain_id"]): c for c in normal_entries}
    if set(coverage) != expected or len(coverage) != len(normal_entries):
        raise ValueError("Not all wallet/chain pairs were collected")
    rows = {}
    for (wallet, chain), entry in coverage.items():
        transactions = json.loads((folder / f"{chain}_{wallet}.json").read_text())
        if len(transactions) != entry["records"]:
            raise ValueError("Saved record count does not match the manifest")
        for tx in transactions:
            if tx["isError"] not in ("0", "1"):
                raise ValueError("Unknown transaction status")
            row = {"chain_id": chain, "hash": tx["hash"].lower(),
                   "time": pd.to_datetime(int(tx["timeStamp"]), unit="s", utc=True),
                   "from": tx["from"].lower(), "to": tx["to"].lower(),
                   "failed": tx["isError"] == "1"}
            if wallet not in (row["from"], row["to"]):
                raise ValueError("Transaction saved under the wrong wallet")
            key = (chain, row["hash"])
            if key in rows and row != rows[key]:
                raise ValueError("Conflicting copies of the same transaction")
            rows[key] = row
    tx = pd.DataFrame(rows.values(), columns=COLUMNS)
    tx["time"] = pd.to_datetime(tx["time"], utc=True)
    tx = tx[(tx.time >= pd.Timestamp(START, tz="UTC")) &
            (tx.time < pd.Timestamp(END, tz="UTC"))].copy()
    tx["day"] = tx.time.dt.floor("D")
    return manifest, tx


def inactive_periods(active_days, days):
    active_days = set(active_days)
    periods = []
    start = None
    for day in list(days) + [days[-1] + pd.Timedelta(days=1)]:
        if day in days and day not in active_days:
            if start is None:
                start = day
        elif start is not None:
            length = (day - start).days
            if length >= INACTIVE_DAYS:
                periods.append({"start": start.date().isoformat(),
                                "end_exclusive": day.date().isoformat(), "days": length})
            start = None
    return periods


def calculate(tx, wallets):
    days = pd.date_range(START, END, inclusive="left", tz="UTC")
    summaries, inactivity, daily = [], [], []
    for wallet in wallets:
        own = tx[tx["from"] == wallet]
        chain_counts = own.groupby("day").chain_id.nunique()
        for chain, name in [(None, "All chains")] + list(CHAINS.items()):
            out = own if chain is None else own[own.chain_id == chain]
            incoming = tx[(tx["to"] == wallet) & (tx["from"] != wallet)]
            if chain is not None:
                incoming = incoming[incoming.chain_id == chain]
            summaries.append({"wallet": wallet, "network": name,
                "outgoing": len(out), "successful": int((out.failed == False).sum()),
                "failed": int((out.failed == True).sum()), "incoming": len(incoming),
                "tx_per_day": len(out) / len(days), "active_days": out.day.nunique(),
                "active_chains": out.chain_id.nunique(),
                "share": len(out) / len(own) if len(own) else 0,
                "multichain_days": int((chain_counts >= 2).sum()) if chain is None else None,
                "first_outgoing": out.time.min(), "last_outgoing": out.time.max()})
            for gap in inactive_periods(out.day, days):
                inactivity.append({"wallet": wallet, "network": name, **gap})
            if chain is not None:
                counts = out.groupby("day").size().reindex(days, fill_value=0)
                failed_counts = out.groupby("day").failed.sum().reindex(days, fill_value=0)
                daily.extend({"wallet": wallet, "network": name, "day": day,
                              "outgoing": int(count),
                              "failed": int(failed_counts.loc[day])}
                             for day, count in counts.items())
    return (pd.DataFrame(summaries), pd.DataFrame(inactivity, columns=
            ["wallet", "network", "start", "end_exclusive", "days"]), pd.DataFrame(daily))


def _month_axis(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))


def charts(summary, daily, wallets, folder, kind):
    label = "SYNTHETIC EXAMPLE: " if kind == "synthetic" else ""
    days = pd.date_range(START, END, inclusive="left", tz="UTC")

    # 1. Small multiples: one panel per network, plus failures.
    fig, axes = plt.subplots(2, 2, figsize=(12, 8), sharex=True)
    panels = [(name, ax) for name, ax in zip(CHAINS.values(), axes.flat[:3])]
    for name, ax in panels:
        part = daily[daily.network == name]
        counts = part.groupby("day").outgoing.sum().reindex(days, fill_value=0)
        failed = part.groupby("day").failed.sum().reindex(days, fill_value=0)
        ax.bar(days, counts, width=0.8, color="#94A3B8", label="outgoing")
        ax.plot(days, counts.rolling(7, min_periods=1).mean(),
                color="#0F766E", linewidth=2, label="7-day mean")
        ax.bar(days, failed, width=0.8, color="#B91C1C", alpha=0.8, label="failed")
        ax.set_title(name, fontsize=12, loc="left")
        ax.set_ylabel("Transactions")
        ax.grid(axis="y", alpha=0.2)
        _month_axis(ax)
    fail_total = daily.groupby("day").failed.sum().reindex(days, fill_value=0)
    axes[1, 1].bar(days, fail_total, width=0.8, color="#B91C1C")
    axes[1, 1].set_title("Failed outgoing transactions", fontsize=12, loc="left")
    axes[1, 1].set_ylabel("Failed")
    axes[1, 1].grid(axis="y", alpha=0.2)
    _month_axis(axes[1, 1])
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False)
    fig.suptitle(label + "Daily activity by network",
                 fontsize=15, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.05, 1, 0.95))
    fig.savefig(folder / "daily.png", dpi=160)
    plt.close(fig)

    # 2. Wallet x network heatmap (log colour) and network-share bars.
    matrix = summary[summary.network != "All chains"].pivot(
        index="wallet", columns="network", values="outgoing"
    ).reindex(index=wallets, columns=CHAINS.values()).fillna(0)
    matrix = matrix.loc[matrix.sum(axis=1).sort_values(ascending=False).index]
    order = list(matrix.index)
    labels = [f"W{wallets.index(w) + 1}" for w in order]

    fig, (heat_ax, share_ax) = plt.subplots(
        1, 2, figsize=(13, 7), gridspec_kw={"width_ratios": [1.1, 1]})
    values = matrix.values.astype(float)
    masked = np.ma.masked_where(values <= 0, values)
    vmax = max(1.0, float(values.max()))
    cmap = plt.get_cmap("Blues").copy()
    cmap.set_bad("#F8FAFC")
    image = heat_ax.imshow(masked, aspect="auto", cmap=cmap,
                           norm=LogNorm(vmin=1, vmax=vmax))
    heat_ax.set_xticks(range(len(CHAINS)), list(CHAINS.values()))
    heat_ax.set_yticks(range(len(order)), labels)
    for i, row in enumerate(values):
        for j, value in enumerate(row):
            if value <= 0:
                continue
            colour = "white" if value > vmax / 30 else "#1F2937"
            heat_ax.text(j, i, f"{int(value):,}", ha="center", va="center",
                         fontsize=8, color=colour)
    heat_ax.set_title("Outgoing transactions (log colour)", fontsize=12, loc="left")
    fig.colorbar(image, ax=heat_ax, fraction=0.046, pad=0.03)

    totals = matrix.sum(axis=1).replace(0, np.nan)
    shares = matrix.div(totals, axis=0).fillna(0) * 100
    left = np.zeros(len(shares))
    colours = {"Ethereum": "#2563EB", "Polygon": "#7C3AED", "Arbitrum": "#0F766E"}
    for chain in CHAINS.values():
        share_ax.barh(range(len(shares)), shares[chain], left=left,
                      color=colours.get(chain, "#94A3B8"), label=chain)
        left += shares[chain].values
    share_ax.set_yticks(range(len(order)), labels)
    share_ax.invert_yaxis()
    share_ax.set_xlim(0, 100)
    share_ax.set_xlabel("Share of the wallet's outgoing transactions, %")
    share_ax.set_title("Network mix per wallet", fontsize=12, loc="left")
    share_ax.legend(frameon=False, fontsize=8, loc="upper center",
                    bbox_to_anchor=(0.5, -0.10), ncol=3)
    share_ax.grid(axis="x", alpha=0.2)
    fig.suptitle(label + "Activity by wallet and network",
                 fontsize=14, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(folder / "wallets.png", dpi=160)
    plt.close(fig)

    # 3. Activity heatmap: one panel per network, rows are wallets.
    fig, axes = plt.subplots(1, 3, figsize=(15, 7), sharey=True)
    all_max = 1.0
    matrices = {}
    for name in CHAINS.values():
        part = daily[daily.network == name]
        pivot = part.pivot(index="wallet", columns="day", values="outgoing")
        pivot = pivot.reindex(index=order, columns=days).fillna(0)
        matrices[name] = pivot
        all_max = max(all_max, float(pivot.values.max()))
    cmap = plt.get_cmap("YlGnBu").copy()
    cmap.set_bad("#F8FAFC")
    image = None
    tick_positions = np.linspace(0, len(days) - 1, 6).astype(int)
    tick_labels = [days[i].strftime("%d %b") for i in tick_positions]
    for ax, name in zip(axes, CHAINS.values()):
        values = matrices[name].values.astype(float)
        masked = np.ma.masked_where(values <= 0, values)
        image = ax.imshow(masked, aspect="auto", cmap=cmap,
                          norm=LogNorm(vmin=1, vmax=all_max))
        ax.set_title(name, fontsize=12, loc="left")
        ax.set_xticks(tick_positions, tick_labels, rotation=0, fontsize=8)
        ax.set_xlabel("UTC day")
    axes[0].set_yticks(range(len(order)), labels)
    fig.colorbar(image, ax=axes, fraction=0.018, pad=0.01, label="Outgoing transactions (log)")
    fig.suptitle(label + "Active days per wallet",
                 fontsize=15, x=0.01, ha="left")
    fig.savefig(folder / "timeline.png", dpi=160, bbox_inches="tight")
    plt.close(fig)

    # Slide-sized version: fewer rows, larger labels.
    subset = order[:7]
    if len(wallets) > 7:
        extra = wallets[-1]
        if extra not in subset:
            subset.append(extra)
    slide_labels = [f"W{wallets.index(w) + 1}" for w in subset]
    fig, axes = plt.subplots(1, 3, figsize=(12, 5.4), sharey=True)
    image = None
    for ax, name in zip(axes, CHAINS.values()):
        values = matrices[name].loc[subset].values.astype(float)
        masked = np.ma.masked_where(values <= 0, values)
        image = ax.imshow(masked, aspect="auto", cmap=cmap,
                          norm=LogNorm(vmin=1, vmax=all_max))
        ax.set_title(name, fontsize=13, loc="left")
        ax.set_xticks(tick_positions, tick_labels, rotation=0, fontsize=9)
        ax.set_xlabel("UTC day")
    axes[0].set_yticks(range(len(subset)), slide_labels)
    fig.colorbar(image, ax=axes, fraction=0.02, pad=0.01, label="Outgoing (log)")
    fig.suptitle(label + "Activity heatmap, eight wallets",
                 fontsize=15, x=0.01, ha="left")
    fig.savefig(folder / "activity_slide.png", dpi=180, bbox_inches="tight")
    plt.close(fig)


def run(folder):
    manifest, tx = load_data(folder)
    summary, inactivity, daily = calculate(tx, manifest["wallets"])
    output = folder / "results"
    output.mkdir(exist_ok=True)
    tx.to_csv(output / "transactions.csv", index=False)
    summary.to_csv(output / "summary.csv", index=False)
    inactivity.to_csv(output / "inactivity.csv", index=False)
    daily.to_csv(output / "daily.csv", index=False)
    pd.DataFrame({"label": [f"W{i + 1}" for i in range(len(manifest["wallets"]))],
                  "address": manifest["wallets"]}).to_csv(output / "labels.csv", index=False)
    charts(summary, daily, manifest["wallets"], output, manifest["kind"])
    print(manifest["kind"], "dataset:", len(tx), "unique normal transactions")
    return summary, inactivity, daily


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", choices=["demo", "real"])
    args = parser.parse_args()
    run(ROOT / "data" / args.dataset)
