import argparse
import os
import glob
import pandas as pd
import numpy as np
from scipy.stats import wilcoxon

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RESULTS_FOLDER = os.path.join(MODULE_DIR, "results", "logs")

def load_results(results_folder="results"):
    csv_files = [
        file
        for file in glob.glob(os.path.join(results_folder, "*.csv"))
        if not os.path.basename(file).startswith("summary_")
    ]
    dfs = []
    for file in csv_files:
        df = pd.read_csv(file)
        dfs.append(df)
    if dfs:
        return pd.concat(dfs, ignore_index=True)
    else:
        raise FileNotFoundError("No CSV result files found in the folder.")

METRIC_ALIASES = {
    "delay": ("delay", "cost"),
    "congestion": ("congestion", "risk"),
    "success_rate": ("success_rate",),
    "unhandled_flights": ("unhandled_flights", "unmet"),
    "time": ("time",),
}


def _metric_column(df, canonical_name):
    for column in METRIC_ALIASES[canonical_name]:
        if column in df.columns:
            return column
    return None


def summarize_metrics(df):
    """Summarize current logs and tolerate the older cost/risk schema."""
    rows = []
    for method, group in df.groupby("method"):
        row = {"method": method, "count": len(group)}
        for metric in METRIC_ALIASES:
            column = _metric_column(group, metric)
            if column is None:
                continue
            values = pd.to_numeric(group[column], errors="coerce")
            row[f"{metric}_mean"] = values.mean()
            row[f"{metric}_std"] = values.std()
        rows.append(row)
    return pd.DataFrame(rows).set_index("method")

def wilcoxon_test(df, metric, method1, method2):
    column = _metric_column(df, metric) or metric
    data1 = pd.to_numeric(df[df["method"] == method1][column], errors="coerce").dropna()
    data2 = pd.to_numeric(df[df["method"] == method2][column], errors="coerce").dropna()
    n = min(len(data1), len(data2))
    if n < 2:
        raise ValueError(f"Not enough paired samples for {method1} vs {method2}")
    data1 = data1.iloc[:n]
    data2 = data2.iloc[:n]
    stat, p = wilcoxon(data1, data2)
    return stat, p

def main():
    parser = argparse.ArgumentParser(description="Summarize DQN-GNN scheduling logs")
    parser.add_argument("--results-folder", default=DEFAULT_RESULTS_FOLDER)
    args = parser.parse_args()
    results_folder = args.results_folder
    df = load_results(results_folder)
    summary = summarize_metrics(df)
    print(summary.to_string())
    summary.to_csv(os.path.join(results_folder, "summary_metrics.csv"))

    if {"ppo_gnn", "ppo"}.issubset(set(df["method"])):
        try:
            stat, p = wilcoxon_test(df, "delay", "ppo_gnn", "ppo")
            print(f"Wilcoxon delay PPO-GNN vs PPO: stat={stat}, p-value={p}")
        except ValueError as exc:
            print(f"Wilcoxon skipped: {exc}")

if __name__ == "__main__":
    main()
