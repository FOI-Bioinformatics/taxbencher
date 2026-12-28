#!/usr/bin/env python3
"""
Cross-sample benchmark summary.

Aggregates the per-sample wide OPAL metric tables written by comparative_analysis.py
(``<sample>_metrics_wide.tsv``: sample, tool, classifier, rank, one column per metric) over all
samples of a run and produces:

  * ``<prefix>_summary.tsv``        per classifier, rank and metric: n_samples, n_missing, mean, median, sd, min, max
  * ``<prefix>_ranking.tsv``        per metric at the summary rank: mean value, rank of each classifier
                                    (1 = best, direction-aware) and an overall mean rank, computed on the
                                    samples in which every classifier has results (see below)
  * ``<prefix>_table_mqc.tsv``      MultiQC table: mean of the key metrics per classifier at the summary rank
  * ``<prefix>_f1_by_rank_mqc.tsv`` MultiQC line graph: mean F1 score per classifier across ranks
  * ``<prefix>_l1_by_rank_mqc.tsv`` MultiQC line graph: mean L1 norm error per classifier across ranks

Samples are combined per classifier: the samplesheet ``classifier`` column, followed by
``_<variant>`` when the ``variant`` column is set. The per-sample labels (``tool``) are unique per
samplesheet row and only identify a classifier within a sample. When one sample lists the same
name several times (e.g. two databases without a ``variant``), those rows are kept apart as
``<name> (<label>)`` and a warning is logged. Files without a ``classifier`` column fall back to the label.

OPAL writes no F1 score when a classifier predicts nothing at a rank (precision is undefined);
F1 is then counted as 0. Other metrics that are missing for an evaluated classifier (Purity,
L1 norm error, Bray-Curtis, ...) are counted in ``n_missing`` and rank the classifier last for
that metric, so that predicting nothing never looks better than predicting something.

Means over different sets of samples are not comparable, so the ranking uses only the shared samples,
those in which every classifier has results at the summary rank. Per metric, shared samples in which no
classifier has a value are left out. Classifiers with a value in every remaining sample are ranked first, by
their mean. The others follow, ordered by the number of samples they lack; those lacking the same number are
ordered by their mean over the samples in which all of these have a value. They get no mean. Scores that agree
to 12 decimals tie. A metric without any value is not ranked
(``comparable`` = no) and does not enter the overall rank. If there is no shared sample, every classifier is
ranked on its own samples, ``comparable`` is set to no and a warning is logged. ``_summary.tsv`` and the
MultiQC files use all samples.

The gold standard pseudo-tool is excluded. With a single sample the summary equals that
sample's values (sd is empty).

Author: taxbencher pipeline
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd

__version__ = "1.2.0"

GOLD_STANDARD_LABEL = "Gold standard"
RANK_ORDER = ["superkingdom", "phylum", "class", "order", "family", "genus", "species", "strain"]
KEY_METRICS = ["Completeness", "Purity", "F1 score", "L1 norm error", "Bray-Curtis distance",
               "Weighted UniFrac error", "Unweighted UniFrac error", "Jaccard index",
               "True positives", "False positives", "False negatives", "Taxon counts"]
LOWER_IS_BETTER = {"L1 norm error", "Bray-Curtis distance", "Weighted UniFrac error",
                   "Unweighted UniFrac error", "False positives", "False negatives"}
RANKED_METRICS = ["Completeness", "Purity", "F1 score", "L1 norm error", "Bray-Curtis distance",
                  "Weighted UniFrac error", "Jaccard index"]


def log(msg: str) -> None:
    print(f"[summarise_benchmark.py] {msg}", file=sys.stderr)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Summarise OPAL metrics across samples")
    parser.add_argument("--metrics", type=Path, nargs="+", required=True,
                        help="Per-sample *_metrics_wide.tsv files from comparative_analysis.py")
    parser.add_argument("--output-prefix", type=str, default="benchmark", help="Output file prefix")
    parser.add_argument("--summary-rank", type=str, default="species",
                        help="Rank used for the ranking and the MultiQC table (default: species)")
    parser.add_argument("--version", action="version", version=f"summarise_benchmark.py {__version__}")
    return parser.parse_args()


ID_COLUMNS = ("sample", "tool", "classifier", "rank")


def load_metrics(files: List[Path]) -> pd.DataFrame:
    frames = []
    for path in files:
        try:
            # keep_default_na=False: labels such as "NA" or "None" are valid classifier names
            df = pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False)
        except Exception as exc:
            log(f"WARNING: could not read {path}: {exc}")
            continue
        if df.empty or not {"tool", "rank"}.issubset(df.columns):
            log(f"WARNING: {path} has no metrics; skipped")
            continue
        if "sample" not in df.columns:
            df.insert(0, "sample", path.name.replace("_metrics_wide.tsv", ""))
        if "classifier" not in df.columns:
            df.insert(df.columns.get_loc("tool") + 1, "classifier", df["tool"])
        df["classifier"] = df["classifier"].where(df["classifier"] != "", df["tool"])
        for col in df.columns:
            if col not in ID_COLUMNS:
                df[col] = pd.to_numeric(df[col].replace("", float("nan")), errors="coerce")
        frames.append(df)
    if not frames:
        return pd.DataFrame(columns=list(ID_COLUMNS))
    data = pd.concat(frames, ignore_index=True)
    data = data[data["tool"] != GOLD_STANDARD_LABEL].copy()
    # A classifier listed several times within one sample cannot be pooled with itself
    repeated = data.groupby(["sample", "classifier"])["tool"].transform("nunique") > 1
    for classifier in sorted(data.loc[repeated, "classifier"].unique()):
        log(f"WARNING: classifier '{classifier}' is listed more than once in a sample; those rows are reported "
            f"as '{classifier} (<label>)' and not pooled over samples. "
            "Give each such row a distinct samplesheet 'variant' to pool them.")
    # A label alone could equal the name of another classifier; samplesheet values have no blanks or parentheses
    data.loc[repeated, "classifier"] += " (" + data.loc[repeated, "tool"] + ")"
    # OPAL writes no F1 score when nothing is predicted at a rank (recall is still reported)
    if {"F1 score", "Completeness"}.issubset(data.columns):
        no_f1 = data["F1 score"].isna() & data["Completeness"].notna()
        data.loc[no_f1, "F1 score"] = 0.0
    return data


def summarise(data: pd.DataFrame) -> pd.DataFrame:
    metric_cols = [c for c in data.columns if c not in ID_COLUMNS and pd.api.types.is_numeric_dtype(data[c])]
    long = data.melt(id_vars=list(ID_COLUMNS), value_vars=metric_cols, var_name="metric", value_name="value")
    grouped = long.groupby(["classifier", "rank", "metric"])["value"]
    summary = grouped.agg(n_samples="count", mean="mean", median="median", sd="std", min="min", max="max").reset_index()
    summary["n_missing"] = grouped.apply(lambda values: int(values.isna().sum())).values
    # metrics that are missing in every evaluated sample carry no information of their own
    summary = summary[summary["n_samples"] > 0].copy()
    # exact zeros for identical values (std of equal floats can be ~1e-17)
    same = (summary["max"] - summary["min"]).abs() <= 1e-12
    summary.loc[same & summary["sd"].notna(), "sd"] = 0.0
    summary["rank_order"] = summary["rank"].map({r: i for i, r in enumerate(RANK_ORDER)}).fillna(len(RANK_ORDER))
    summary = summary.sort_values(["metric", "rank_order", "classifier"]).drop(columns="rank_order")
    columns = ["classifier", "rank", "metric", "n_samples", "n_missing", "mean", "median", "sd", "min", "max"]
    return summary[columns]


def effective_rank(summary: pd.DataFrame, summary_rank: str) -> str:
    """The requested rank, or the deepest rank with metrics when it is absent (e.g. OPAL -r)."""
    if summary_rank in set(summary["rank"]):
        return summary_rank
    available = [r for r in RANK_ORDER if r in set(summary["rank"])]
    if available:
        log(f"WARNING: no metrics at rank '{summary_rank}'; using '{available[-1]}'")
        return available[-1]
    return summary_rank


def shared_samples(data: pd.DataFrame, rank: Optional[str] = None) -> List[str]:
    """Samples in which every classifier of the run has rows (at ``rank``, when given)."""
    if data.empty:
        return []
    classifiers = set(data["classifier"])
    at_rank = data if rank is None else data[data["rank"] == rank]
    present = at_rank.groupby("sample")["classifier"].agg(set)
    return sorted(sample for sample, found in present.items() if found == classifiers)


SCORE_DECIMALS = 12  # scores are compared to this precision

RANKING_COLUMNS = ["classifier", "metric", "rank", "mean", "n_missing", "n_samples_ranked", "comparable",
                   "rank_position", "direction"]


def positions(tier: pd.Series, score: pd.Series) -> pd.Series:
    """Competition ranking (1 = best) by tier, then score; a missing score sorts last within its tier.

    Scores are rounded, so that means of the same values in another order tie.
    """
    keys = list(zip(tier, score.round(SCORE_DECIMALS).fillna(float("inf"))))
    return pd.Series([1 + sum(other < key for other in keys) for key in keys], index=tier.index, dtype="Int64")


def shared_metric_stats(values: pd.DataFrame, ascending: bool) -> pd.DataFrame:
    """Statistics of one metric over shared samples (``values``: samples x classifiers).

    Samples without any value are left out. Complete classifiers form tier 0 and are ordered by mean.
    The others are ordered by the number of samples they lack; those lacking the same number are ordered
    by the mean over the samples in which all of these have a value. They get no mean.
    """
    support = values[values.notna().any(axis=1)]
    n_missing = support.isna().sum()
    incomplete = n_missing[n_missing > 0].index
    mean = support.mean()
    mean[incomplete] = float("nan")
    order = mean.copy()
    for _, group in n_missing[incomplete].groupby(n_missing[incomplete]):
        order[group.index] = support.loc[support[group.index].notna().all(axis=1), group.index].mean()
    stats = pd.DataFrame({"mean": mean, "n_missing": n_missing, "n_samples_ranked": len(support)})
    stats["rank_position"] = positions(n_missing, order if ascending else -order) if len(support) else pd.NA
    return stats


def unpaired_metric_stats(values: pd.DataFrame, present: pd.DataFrame, ascending: bool) -> pd.DataFrame:
    """Statistics of one metric when there is no shared sample: each classifier over its own samples.

    ``present`` (samples x classifiers) marks the samples in which a classifier has results.
    Classifiers lacking a value in one of them are ranked after the others.
    """
    n_values = values.notna().sum()
    n_missing = present.sum() - n_values
    mean = values.mean()
    stats = pd.DataFrame({"mean": mean, "n_missing": n_missing, "n_samples_ranked": n_values})
    incomplete = ((n_missing > 0) | mean.isna()).astype(int)
    stats["rank_position"] = positions(incomplete, mean if ascending else -mean) if n_values.any() else pd.NA
    return stats


def overall_rows(ranking: pd.DataFrame, n_samples: pd.Series, comparable: bool) -> pd.DataFrame:
    """Mean rank of each classifier over the ranked metrics, on ``n_samples`` samples per classifier."""
    grouped = ranking.groupby("classifier")
    overall = grouped["rank_position"].mean().astype(float).rename("mean").reset_index()
    ranked = overall["mean"].notna().any()
    overall["metric"] = "Overall (mean rank)"
    overall["rank"] = ranking["rank"].iloc[0]
    overall["n_missing"] = grouped["n_missing"].sum().values
    overall["n_samples_ranked"] = n_samples.reindex(overall["classifier"]).values
    overall["comparable"] = "yes" if comparable and ranked else "no"
    overall["rank_position"] = overall["mean"].round(SCORE_DECIMALS).rank(method="min").astype("Int64")
    overall["direction"] = "lower is better"
    return overall[ranking.columns]


def rank_classifiers(data: pd.DataFrame, summary_rank: str, shared: Optional[List[str]] = None) -> pd.DataFrame:
    """Rank the classifiers of the per-sample table ``data`` per metric, on the shared samples.

    ``shared`` defaults to ``shared_samples(data, rank)``. A metric is computed from the per-sample values,
    because the samples behind it depend on which classifiers have a value in each of them.
    """
    summary_rank = effective_rank(data, summary_rank)
    at_rank = data[data["rank"] == summary_rank]
    metrics = sorted(m for m in RANKED_METRICS if m in at_rank.columns)
    if at_rank.empty or not metrics:
        return pd.DataFrame(columns=RANKING_COLUMNS)
    if shared is None:
        shared = shared_samples(data, summary_rank)
    present = at_rank.groupby(["sample", "classifier"]).size().unstack(fill_value=0) > 0
    tables = []
    for metric in metrics:
        ascending = metric in LOWER_IS_BETTER
        values = at_rank.groupby(["sample", "classifier"])[metric].mean().unstack().reindex(columns=present.columns)
        if shared:
            stats = shared_metric_stats(values.loc[shared], ascending)
        else:
            stats = unpaired_metric_stats(values, present, ascending)
        stats = stats.rename_axis("classifier").reset_index()
        stats["metric"] = metric
        stats["rank"] = summary_rank
        stats["comparable"] = "yes" if shared and stats["rank_position"].notna().any() else "no"
        stats["direction"] = "lower is better" if ascending else "higher is better"
        tables.append(stats[RANKING_COLUMNS])
    ranking = pd.concat(tables, ignore_index=True)
    n_samples = pd.Series(len(shared), index=present.columns) if shared else present.sum()
    ranking = pd.concat([ranking, overall_rows(ranking, n_samples, bool(shared))], ignore_index=True)
    return ranking.sort_values(["metric", "rank_position", "classifier"])


def write_mqc_table(summary: pd.DataFrame, summary_rank: str, output: Path, n_shared: int = 0) -> None:
    summary_rank = effective_rank(summary, summary_rank)
    subset = summary[summary["rank"] == summary_rank]
    metrics = [m for m in KEY_METRICS if m in set(subset["metric"])]
    wide = subset.pivot_table(index="classifier", columns="metric", values="mean", aggfunc="first")
    n = subset.groupby("classifier")["n_samples"].max()
    if n_shared:
        ranking_note = (f"The classifier ranking is computed from the {n_shared} sample(s) with results "
                        f"from every classifier at the {summary_rank} rank.")
    else:
        ranking_note = (f"Not comparable: no sample has results from every classifier at the {summary_rank} rank, "
                        "so the means and the ranking cover different samples.")
    header = [
        "# id: 'taxbencher_benchmark_summary'",
        "# section_name: 'Benchmark summary across samples'",
        f"# description: 'Mean CAMI OPAL metrics per classifier over all samples at the {summary_rank} rank "
        "(n_samples = samples contributing). Completeness = recall, Purity = precision; L1 norm error, "
        f"Bray-Curtis and UniFrac: lower is better. {ranking_note}'",
        "# plot_type: 'table'",
        "# pconfig:",
        "#     id: 'taxbencher_benchmark_summary_table'",
        "#     namespace: 'taxbencher'",
    ]
    with open(output, "w") as handle:
        handle.write("\n".join(header) + "\n")
        handle.write("\t".join(["Classifier", "Rank", "n_samples"] + metrics) + "\n")
        for classifier in wide.index:
            vals = ["" if pd.isna(wide.loc[classifier, m]) else f"{wide.loc[classifier, m]:.6g}" for m in metrics]
            handle.write("\t".join([classifier, summary_rank, str(int(n.get(classifier, 0)))] + vals) + "\n")


def write_mqc_linegraph(summary: pd.DataFrame, metric: str, section_id: str, title: str, ylab: str, output: Path) -> None:
    subset = summary[summary["metric"] == metric]
    ranks = [r for r in RANK_ORDER if r in set(subset["rank"])]
    header = [
        f"# id: '{section_id}'",
        f"# section_name: '{title}'",
        f"# description: 'Mean {metric} per classifier at each taxonomic rank, averaged over samples.'",
        "# plot_type: 'linegraph'",
        "# pconfig:",
        f"#     id: '{section_id}_plot'",
        f"#     title: 'taxbencher: {title}'",
        f"#     ylab: '{ylab}'",
        "#     xlab: 'Taxonomic rank'",
        "#     categories: true",
    ]
    with open(output, "w") as handle:
        handle.write("\n".join(header) + "\n")
        if not ranks:
            return
        # MultiQC reads the header row as x-axis categories only when its first cell is empty;
        # "nan" cells become gaps in the line
        handle.write("\t".join([""] + ranks) + "\n")
        wide = subset.pivot_table(index="classifier", columns="rank", values="mean", aggfunc="first")
        for classifier in wide.index:
            vals = ["nan" if r not in wide.columns or pd.isna(wide.loc[classifier, r]) else f"{wide.loc[classifier, r]:.6g}" for r in ranks]
            handle.write("\t".join([classifier] + vals) + "\n")


def main() -> None:
    args = parse_args()
    data = load_metrics(args.metrics)
    prefix = args.output_prefix
    summary_tsv = Path(f"{prefix}_summary.tsv")
    ranking_tsv = Path(f"{prefix}_ranking.tsv")
    table_mqc = Path(f"{prefix}_table_mqc.tsv")
    f1_mqc = Path(f"{prefix}_f1_by_rank_mqc.tsv")
    l1_mqc = Path(f"{prefix}_l1_by_rank_mqc.tsv")

    if data.empty:
        log("WARNING: no metrics to summarise")
        summary = pd.DataFrame(columns=["classifier", "rank", "metric", "n_samples", "n_missing", "mean", "median", "sd", "min", "max"])
    else:
        log(f"Loaded metrics for {data['sample'].nunique()} sample(s), {data['classifier'].nunique()} classifier(s)")
        summary = summarise(data)

    summary.to_csv(summary_tsv, sep="\t", index=False, float_format="%.6g")
    # rank on the samples that all classifiers have in common, so that the means are paired
    rank = effective_rank(summary, args.summary_rank)
    shared = shared_samples(data, rank)
    if shared:
        log(f"Ranking on {len(shared)} of {data['sample'].nunique()} sample(s) with results from every classifier")
    else:
        if not data.empty:
            log(f"WARNING: no sample has results from every classifier at rank '{rank}'; "
                "the ranking uses all samples and is not comparable between classifiers")
    ranking = rank_classifiers(data, rank, shared)
    ranking.to_csv(ranking_tsv, sep="\t", index=False, float_format="%.6g")
    write_mqc_table(summary, args.summary_rank, table_mqc, n_shared=len(shared))
    write_mqc_linegraph(summary, "F1 score", "taxbencher_f1_by_rank", "F1 score by rank", "F1 score", f1_mqc)
    write_mqc_linegraph(summary, "L1 norm error", "taxbencher_l1_by_rank", "L1 norm error by rank", "L1 norm error", l1_mqc)
    for f in (summary_tsv, ranking_tsv, table_mqc, f1_mqc, l1_mqc):
        log(f"Created: {f}")
    comparable = ranking[(ranking["metric"] == "Overall (mean rank)") & (ranking["comparable"] == "yes")]
    if not comparable.empty:
        best = comparable.iloc[0]
        log(f"Best overall classifier at {best['rank']}: {best['classifier']} (mean rank {best['mean']:.2f})")
    log("SUCCESS")


if __name__ == "__main__":
    main()
