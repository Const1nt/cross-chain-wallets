"""Additional overview plots used in the report and deck.

They read the current results tables and write to data/real/results/advanced/.
"""

from datetime import timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LogNorm
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from settings import CHAINS

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "data" / "real" / "results"
OUT = RESULTS / "advanced"


def load():
    daily = pd.read_csv(RESULTS / "daily.csv")
    summary = pd.read_csv(RESULTS / "summary.csv")
    tx = pd.read_csv(RESULTS / "transactions.csv")
    labels = pd.read_csv(RESULTS / "labels.csv")
    daily["day"] = pd.to_datetime(daily["day"], utc=True)
    tx["time"] = pd.to_datetime(tx["time"], utc=True)
    label_map = dict(zip(labels["address"], labels["label"]))
    return daily, summary, tx, label_map


def cohorts(summary):
    all_chains = summary[summary.network == "All chains"].copy()
    all_chains["per_day"] = all_chains["outgoing"] / 91
    result = {}
    for _, row in all_chains.iterrows():
        if row["per_day"] >= 20:
            result[row["wallet"]] = "High-volume"
        elif row["per_day"] >= 0.5:
            result[row["wallet"]] = "Active"
        else:
            result[row["wallet"]] = "Low-activity"
    return result


def weekly_shares(daily):
    part = daily.copy()
    part["week"] = part["day"].dt.tz_localize(None).dt.to_period("W-SUN").dt.start_time
    table = part.pivot_table(index="week", columns="network", values="outgoing",
                             aggfunc="sum").reindex(columns=CHAINS.values()).fillna(0)
    totals = table.sum(axis=1).replace(0, np.nan)
    shares = table.div(totals, axis=0).fillna(0) * 100
    fig, ax = plt.subplots(figsize=(12, 5))
    colours = {"Ethereum": "#2563EB", "Polygon": "#7C3AED", "Arbitrum": "#0F766E"}
    ax.stackplot(shares.index, [shares[name] for name in CHAINS.values()],
                 labels=list(CHAINS.values()),
                 colors=[colours[name] for name in CHAINS.values()], alpha=0.9)
    ax.set_ylim(0, 100)
    ax.set_ylabel("Share of outgoing transactions, %")
    ax.set_xlabel("Week starting (Monday)")
    ax.set_title("Weekly share of outgoing transactions", loc="left")
    ax.legend(loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, -0.12))
    ax.grid(axis="y", alpha=0.2)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    fig.tight_layout()
    fig.savefig(OUT / "weekly_network_shares.png", dpi=170)
    plt.close(fig)


def weekday_hour(tx, wallets):
    part = tx[tx["from"].isin(wallets)].copy()
    part["weekday"] = part["time"].dt.dayofweek
    part["hour"] = part["time"].dt.hour
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), sharey=True)
    fig.subplots_adjust(right=0.9, top=0.84, bottom=0.18, wspace=0.12)
    image = None
    for ax, (chain, name) in zip(axes, CHAINS.items()):
        subset = part[part["chain_id"] == chain]
        matrix = subset.pivot_table(index="weekday", columns="hour",
                                    values="hash", aggfunc="count")
        matrix = matrix.reindex(index=range(7), columns=range(24)).fillna(0)
        image = ax.imshow(matrix.values, aspect="auto", cmap="YlOrRd",
                          norm=LogNorm(vmin=1, vmax=max(1, matrix.values.max())))
        ax.set_title(name, loc="left")
        ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
        ax.set_yticks(range(7), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
        ax.set_xlabel("UTC hour")
    cax = fig.add_axes([0.925, 0.22, 0.012, 0.58])
    fig.colorbar(image, cax=cax, label="Transactions (log)")
    fig.suptitle("Activity by weekday and hour", x=0.01, ha="left")
    fig.savefig(OUT / "weekday_hour_heatmap.png", dpi=170)
    plt.close(fig)


def annotated_timeline(daily):
    totals = daily.groupby("day").outgoing.sum()
    fig, ax = plt.subplots(figsize=(13, 4.8))
    ax.bar(totals.index, totals.values, width=0.8, color="#CBD5E1", label="daily outgoing")
    ax.plot(totals.index, totals.rolling(7, min_periods=1).mean(),
            color="#0F766E", linewidth=2, label="7-day mean")
    peak_day = totals.idxmax()
    low_day = totals.idxmin()
    ax.axvline(peak_day, color="#B91C1C", linestyle="--", linewidth=1)
    ax.annotate(f"peak {totals.max():,}\n{peak_day:%d %b}",
                xy=(peak_day, totals.max()), xytext=(-90, -45),
                textcoords="offset points", fontsize=9, color="#B91C1C",
                arrowprops=dict(arrowstyle="-", color="#B91C1C"))
    ax.annotate(f"trough {totals.min():,}\n{low_day:%d %b}",
                xy=(low_day, totals.min()), xytext=(25, 30),
                textcoords="offset points", fontsize=9, color="#6B7280",
                arrowprops=dict(arrowstyle="-", color="#6B7280"))
    ax.set_ylabel("Outgoing transactions")
    ax.set_xlabel("UTC date")
    ax.set_title("Activity timeline", loc="left")
    ax.legend(frameon=False, fontsize=8)
    ax.grid(axis="y", alpha=0.2)
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    fig.tight_layout()
    fig.savefig(OUT / "annotated_timeline.png", dpi=170)
    plt.close(fig)


def old_timeline(daily, label_map):
    """Rebuild the original dot-per-active-day timeline on current data."""
    wallets = list(label_map)
    fig, ax = plt.subplots(figsize=(10, max(3, len(wallets) * 0.35)))
    for index, name in enumerate(CHAINS.values()):
        offset = (index - (len(CHAINS) - 1) / 2) * 0.2
        active = daily[(daily["network"] == name) & (daily["outgoing"] > 0)]
        ax.scatter(active["day"], [wallets.index(w) + offset for w in active["wallet"]],
                   label=name, s=12)
    ax.set_yticks(range(len(wallets)), [label_map[w] for w in wallets])
    ax.set_xlim(pd.Timestamp("2026-09-01", tz="UTC"), pd.Timestamp("2026-12-01", tz="UTC"))
    ax.set_xlabel("UTC date")
    ax.set_title("Days with outgoing transactions")
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT / "timeline_old.png", dpi=140)
    plt.close(fig)


def calendar_heatmap(daily):
    totals = daily.groupby("day").outgoing.sum()
    start = totals.index.min().date()
    end = totals.index.max().date()
    grid_start = start - timedelta(days=start.weekday())
    weeks = ((end - grid_start).days // 7) + 1
    matrix = np.full((7, weeks), np.nan)
    for day, value in totals.items():
        row = day.weekday()
        column = (day.date() - grid_start).days // 7
        matrix[row, column] = value
    cmap = plt.get_cmap("YlGnBu").copy()
    cmap.set_bad("#F8FAFC")
    fig, ax = plt.subplots(figsize=(14, 3.8))
    image = ax.imshow(matrix, aspect="auto", cmap=cmap,
                      vmin=np.nanmin(matrix), vmax=np.nanmax(matrix))
    ax.set_xticks(np.arange(-0.5, weeks, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, 7, 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.2)
    ax.tick_params(which="minor", bottom=False, left=False)
    ax.set_yticks(range(7), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
    month_ticks, month_labels = [], []
    for column in range(weeks):
        date = grid_start + timedelta(days=column * 7)
        if date.day <= 7:
            month_ticks.append(column)
            month_labels.append(date.strftime("%b"))
    ax.set_xticks(month_ticks, month_labels)
    ax.set_title("Calendar heatmap of daily outgoing transactions", loc="left")
    fig.colorbar(image, ax=ax, fraction=0.02, pad=0.01, label="Transactions per day")
    fig.tight_layout()
    fig.savefig(OUT / "calendar_heatmap.png", dpi=170)
    plt.close(fig)


def daily_distribution(daily):
    per_wallet_day = daily.groupby(["wallet", "day"]).outgoing.sum()
    values = per_wallet_day[per_wallet_day > 0].values.astype(float)
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    bins = np.logspace(0, np.log10(max(10, values.max()) + 1), 30)
    ax.hist(values, bins=bins, color="#0F766E", alpha=0.85)
    ax.set_xscale("log")
    ax.set_xlabel("Outgoing transactions per active day (log)")
    ax.set_ylabel("Wallet-days")
    ax.set_title("Distribution of active-day counts", loc="left")
    ax.axvline(np.median(values), color="#B91C1C", linestyle="--",
               label=f"median {np.median(values):.0f}")
    ax.legend(frameon=False, fontsize=8)
    ax.grid(alpha=0.2)

    ordered = np.sort(values)
    cumulative = np.arange(1, len(ordered) + 1) / len(ordered)
    ax2.plot(ordered, cumulative, color="#2563EB", linewidth=2)
    ax2.set_xscale("log")
    ax2.set_xlabel("Outgoing transactions per active day (log)")
    ax2.set_ylabel("Share of wallet-days")
    ax2.set_title("ECDF of active-day counts", loc="left")
    ax2.grid(alpha=0.2)
    fig.suptitle("Distribution of active days per wallet",
                 x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(OUT / "daily_count_distribution.png", dpi=170)
    plt.close(fig)


def wallet_boxplot(daily, label_map, cohort_map):
    per_wallet_day = daily.groupby(["wallet", "day"]).outgoing.sum()
    totals = per_wallet_day.groupby("wallet").sum().sort_values(ascending=False)
    order = list(totals.index)
    data = [per_wallet_day.loc[wallet].values for wallet in order]
    colours = {"High-volume": "#B91C1C", "Active": "#0F766E", "Low-activity": "#94A3B8"}
    fig, ax = plt.subplots(figsize=(13, 6))
    boxes = ax.boxplot(data, patch_artist=True, showfliers=False, widths=0.65)
    for patch, wallet in zip(boxes["boxes"], order):
        patch.set_facecolor(colours[cohort_map[wallet]])
        patch.set_alpha(0.65)
    rng = np.random.default_rng(42)
    for index, values in enumerate(data):
        x = np.full(len(values), index + 1) + rng.normal(0, 0.05, len(values))
        ax.scatter(x, values, s=8, color="#1F2937", alpha=0.45, zorder=3)
    ax.set_yscale("log")
    ax.set_xticks(range(1, len(order) + 1), [label_map[w] for w in order], rotation=45)
    ax.set_ylabel("Transactions per active day (log)")
    ax.set_title("Activity per wallet", loc="left")
    handles = [plt.Line2D([0], [0], marker="s", color="w", markerfacecolor=colour,
                          markersize=8, label=name)
               for name, colour in colours.items()]
    ax.legend(handles=handles, frameon=False, fontsize=8, loc="upper right")
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(OUT / "wallet_boxplot.png", dpi=170)
    plt.close(fig)


def cumulative(daily, label_map):
    per_wallet_day = daily.groupby(["wallet", "day"]).outgoing.sum().unstack(fill_value=0)
    totals = per_wallet_day.sum(axis=1).sort_values(ascending=False)
    top = list(totals.head(10).index)
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(13, 5.2))
    for wallet in top:
        series = per_wallet_day.loc[wallet].cumsum()
        ax.plot(pd.to_datetime(series.index), series.values,
                label=label_map[wallet], linewidth=1.8)
    ax.set_ylabel("Cumulative outgoing transactions")
    ax.set_xlabel("UTC date")
    ax.set_title("Cumulative activity, top 10 wallets", loc="left")
    ax.legend(frameon=False, fontsize=7, ncol=2)
    ax.grid(alpha=0.2)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))

    sorted_totals = np.sort(totals.values)
    cumulative_share = np.cumsum(sorted_totals) / sorted_totals.sum()
    x = np.arange(1, len(sorted_totals) + 1) / len(sorted_totals)
    gini = 1 - 2 * np.trapezoid(cumulative_share, x)
    ax2.plot([0, 1], [0, 1], color="#94A3B8", linestyle="--", label="equal share")
    ax2.plot(x, cumulative_share, color="#B91C1C", linewidth=2,
             label=f"observed (Gini {gini:.2f})")
    ax2.set_xlabel("Cumulative share of wallets")
    ax2.set_ylabel("Cumulative share of transactions")
    ax2.set_title("Concentration curve", loc="left")
    ax2.legend(frameon=False, fontsize=8, loc="lower right")
    ax2.grid(alpha=0.2)
    fig.suptitle("Cumulative share of activity", x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(OUT / "cumulative_activity.png", dpi=170)
    plt.close(fig)


def pipeline_diagram():
    fig, ax = plt.subplots(figsize=(13, 3.6))
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 3.6)
    ax.axis("off")
    steps = [
        ("Random blocks", "150 senders\nper network"),
        ("Screen", "first 25 txs\non 3 chains"),
        ("Select", "20 addresses\n2 / 3 / 1 networks"),
        ("Collect", "txlist\ninternal\ntokentx"),
        ("Analyse", "activity\nflows\nmethods"),
    ]
    x = 0.35
    for index, (head, body) in enumerate(steps):
        box = FancyBboxPatch((x, 1.15), 2.15, 1.35, boxstyle="round,pad=0.06",
                             linewidth=1, edgecolor="#0F766E", facecolor="#F3F4F6")
        ax.add_patch(box)
        ax.text(x + 0.15, 2.15, head, fontsize=13, fontweight="bold", color="#0F766E")
        ax.text(x + 0.15, 1.45, body, fontsize=9.5, color="#1F2937", va="bottom")
        if index < len(steps) - 1:
            arrow = FancyArrowPatch((x + 2.22, 1.82), (x + 2.52, 1.82),
                                    arrowstyle="-|>", mutation_scale=14, color="#0F766E")
            ax.add_patch(arrow)
        x += 2.55
    ax.text(0.35, 3.1, "Data pipeline", fontsize=18, fontweight="bold", color="#1F2937")
    ax.text(0.35, 0.45, "Manifest complete: 180 / 180 endpoint triples. Raw responses are cached and resumable.",
            fontsize=10, color="#6B7280")
    fig.tight_layout()
    fig.savefig(OUT / "pipeline_diagram.png", dpi=170)
    plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    daily, summary, tx, label_map = load()
    wallets = list(label_map)
    cohort_map = cohorts(summary)
    weekly_shares(daily)
    weekday_hour(tx, wallets)
    annotated_timeline(daily)
    old_timeline(daily, label_map)
    calendar_heatmap(daily)
    daily_distribution(daily)
    wallet_boxplot(daily, label_map, cohort_map)
    cumulative(daily, label_map)
    pipeline_diagram()
    print("written to", OUT)


if __name__ == "__main__":
    main()
