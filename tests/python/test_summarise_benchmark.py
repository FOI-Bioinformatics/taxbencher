"""Unit tests for bin/summarise_benchmark.py (cross-sample aggregation)."""

from pathlib import Path

import pandas as pd
import pytest


def make_wide(sample, scale=1.0):
    rows = []
    for tool, f1, l1 in (("kraken2", 0.8, 0.4), ("metaphlan", 0.6, 0.8), ("Gold standard", 1.0, 0.0)):
        for rank in ("genus", "species"):
            rows.append({"sample": sample, "tool": tool, "rank": rank,
                         "F1 score": f1 * scale, "L1 norm error": l1 * scale,
                         "Completeness": f1 * scale, "Purity": 1.0})
    return pd.DataFrame(rows)


@pytest.fixture
def wide_files(tmp_path):
    files = []
    for sample, scale in (("s1", 1.0), ("s2", 0.5)):
        f = tmp_path / f"{sample}_metrics_wide.tsv"
        make_wide(sample, scale).to_csv(f, sep="\t", index=False)
        files.append(f)
    return files


def test_summary_excludes_gold_standard_and_aggregates(summariser, wide_files):
    data = summariser.load_metrics(wide_files)
    assert "Gold standard" not in set(data["tool"])
    summary = summariser.summarise(data)
    row = summary[(summary.classifier == "kraken2") & (summary["rank"] == "species") & (summary.metric == "F1 score")].iloc[0]
    assert row["n_samples"] == 2
    assert row["mean"] == pytest.approx(0.6)       # (0.8 + 0.4) / 2
    assert row["min"] == pytest.approx(0.4) and row["max"] == pytest.approx(0.8)
    assert row["sd"] == pytest.approx(pd.Series([0.8, 0.4]).std())


def test_ranking_is_direction_aware(summariser, wide_files):
    ranking = summariser.rank_classifiers(summariser.load_metrics(wide_files), "species")
    f1 = ranking[ranking.metric == "F1 score"].set_index("classifier")["rank_position"]
    l1 = ranking[ranking.metric == "L1 norm error"].set_index("classifier")["rank_position"]
    assert f1["kraken2"] == 1 and f1["metaphlan"] == 2          # higher F1 is better
    assert l1["kraken2"] == 1 and l1["metaphlan"] == 2          # lower L1 is better
    overall = ranking[ranking.metric == "Overall (mean rank)"].set_index("classifier")
    assert overall.loc["kraken2", "rank_position"] == 1


def test_sample_derived_from_filename_when_column_missing(summariser, tmp_path):
    df = make_wide("ignored").drop(columns="sample")
    f = tmp_path / "mysample_metrics_wide.tsv"
    df.to_csv(f, sep="\t", index=False)
    data = summariser.load_metrics([f])
    assert set(data["sample"]) == {"mysample"}


def test_mqc_outputs(summariser, wide_files, tmp_path):
    summary = summariser.summarise(summariser.load_metrics(wide_files))
    table = tmp_path / "t_mqc.tsv"
    line = tmp_path / "f1_mqc.tsv"
    summariser.write_mqc_table(summary, "species", table)
    summariser.write_mqc_linegraph(summary, "F1 score", "x", "F1", "F1", line)
    tl = [row for row in table.read_text().splitlines() if not row.startswith("#")]
    assert tl[0].split("\t")[:3] == ["Classifier", "Rank", "n_samples"]
    assert len(tl) == 3  # header + 2 classifiers
    ll = [row for row in line.read_text().splitlines() if not row.startswith("#")]
    # MultiQC only uses the header row as x categories when its first cell is empty
    assert ll[0] == "\tgenus\tspecies"
    assert "# plot_type: 'linegraph'" in line.read_text()


def test_empty_input_produces_headers_only(summariser, tmp_path):
    f = tmp_path / "empty_metrics_wide.tsv"
    f.write_text("sample\ttool\trank\n")
    data = summariser.load_metrics([f])
    assert data.empty


def labelled_wide(sample, classifiers, values):
    """Wide table with schema-conformant unique labels (<sample>_<classifier>) and a classifier column."""
    rows = []
    for classifier, (f1, l1) in zip(classifiers, values):
        for rank in ("genus", "species"):
            rows.append({"sample": sample, "tool": f"{sample}_{classifier}", "classifier": classifier,
                         "rank": rank, "F1 score": f1, "L1 norm error": l1, "Completeness": f1, "Purity": 1.0})
    return pd.DataFrame(rows)


def test_samples_are_pooled_per_classifier_not_per_label(summariser, tmp_path):
    files = []
    for sample, vals in (("s1", [(0.8, 0.4), (0.6, 0.8)]), ("s2", [(0.4, 0.2), (0.2, 0.6)])):
        f = tmp_path / f"{sample}_metrics_wide.tsv"
        labelled_wide(sample, ["kraken2", "metaphlan"], vals).to_csv(f, sep="\t", index=False)
        files.append(f)
    summary = summariser.summarise(summariser.load_metrics(files))
    assert set(summary["classifier"]) == {"kraken2", "metaphlan"}
    row = summary[(summary.classifier == "kraken2") & (summary["rank"] == "species") & (summary.metric == "F1 score")].iloc[0]
    assert row["n_samples"] == 2 and row["mean"] == pytest.approx(0.6)


def test_repeated_classifier_within_a_sample_stays_separate(summariser, tmp_path, capsys):
    df = pd.concat([labelled_wide("s1", ["kraken2"], [(0.8, 0.4)]),
                    labelled_wide("s1", ["kraken2"], [(0.6, 0.8)]).assign(tool="s1_kraken2_db2")])
    f = tmp_path / "s1_metrics_wide.tsv"
    df.to_csv(f, sep="\t", index=False)
    summary = summariser.summarise(summariser.load_metrics([f]))
    assert set(summary["classifier"]) == {"kraken2 (s1_kraken2)", "kraken2 (s1_kraken2_db2)"}
    warnings = [line for line in capsys.readouterr().err.splitlines() if "WARNING" in line]
    assert len(warnings) == 1       # once per classifier, not per sample or rank
    # the rows may already have a variant (the same one), so the advice is a distinct value per row
    assert "'kraken2'" in warnings[0] and "distinct samplesheet 'variant'" in warnings[0]
    assert "'kraken2 (<label>)'" in warnings[0]


def test_label_of_a_repeated_classifier_is_not_pooled_with_an_equal_name(summariser, tmp_path):
    s1 = pd.concat([labelled_wide("s1", ["kraken2"], [(0.8, 0.4)]).assign(tool="kraken2"),
                    labelled_wide("s1", ["kraken2"], [(0.6, 0.8)]).assign(tool="k2b")])
    # the second profile has no results at genus: its counterpart must have one name at all ranks
    s1 = s1[(s1["tool"] == "kraken2") | (s1["rank"] == "species")]
    files = []
    for name, df in (("s1", s1), ("s2", labelled_wide("s2", ["kraken2"], [(0.2, 0.9)]))):
        files.append(tmp_path / f"{name}_metrics_wide.tsv")
        df.to_csv(files[-1], sep="\t", index=False)
    data = summariser.load_metrics(files)
    summary = summariser.summarise(data)
    assert set(summary["n_samples"]) == {1}
    names = {"kraken2", "kraken2 (kraken2)", "kraken2 (k2b)"}
    assert set(summary["classifier"]) == names
    assert set(summary.loc[summary["rank"] == "genus", "classifier"]) == {"kraken2", "kraken2 (kraken2)"}
    assert set(summariser.rank_classifiers(data, "species")["classifier"]) == names


def test_no_warning_without_repeated_classifiers(summariser, wide_files, capsys):
    summariser.load_metrics(wide_files)
    assert "WARNING" not in capsys.readouterr().err


def test_missing_opal_values_count_as_zero_f1_and_rank_last(summariser, tmp_path):
    # s1: 'empty' predicted nothing at species -> OPAL writes Completeness 0 but no F1/L1/Purity
    s1 = labelled_wide("s1", ["good", "empty"], [(0.6, 0.5), (0.9, 0.1)])
    mask = (s1.classifier == "empty") & (s1["rank"] == "species")
    s1.loc[mask, ["F1 score", "L1 norm error", "Purity"]] = float("nan")
    s1.loc[mask, "Completeness"] = 0.0
    s2 = labelled_wide("s2", ["good", "empty"], [(0.6, 0.5), (0.9, 0.1)])
    files = []
    for name, df in (("s1", s1), ("s2", s2)):
        f = tmp_path / f"{name}_metrics_wide.tsv"
        df.to_csv(f, sep="\t", index=False)
        files.append(f)
    summary = summariser.summarise(summariser.load_metrics(files))
    f1 = summary[(summary.classifier == "empty") & (summary["rank"] == "species") & (summary.metric == "F1 score")].iloc[0]
    assert f1["n_samples"] == 2 and f1["mean"] == pytest.approx(0.45)   # (0 + 0.9) / 2
    l1 = summary[(summary.classifier == "empty") & (summary["rank"] == "species") & (summary.metric == "L1 norm error")].iloc[0]
    assert l1["n_missing"] == 1
    ranking = summariser.rank_classifiers(summariser.load_metrics(files), "species")
    l1_rank = ranking[ranking.metric == "L1 norm error"].set_index("classifier")["rank_position"]
    assert l1_rank["good"] == 1 and l1_rank["empty"] == 2    # lower mean, but missing in one sample


def test_ranking_falls_back_to_deepest_available_rank(summariser, tmp_path):
    df = labelled_wide("s1", ["kraken2", "metaphlan"], [(0.8, 0.4), (0.6, 0.8)])
    df = df[df["rank"] == "genus"]
    f = tmp_path / "s1_metrics_wide.tsv"
    df.to_csv(f, sep="\t", index=False)
    ranking = summariser.rank_classifiers(summariser.load_metrics([f]), "species")
    assert not ranking.empty and set(ranking["rank"]) == {"genus"}


def test_na_like_labels_are_kept(summariser, tmp_path):
    df = labelled_wide("s1", ["NA", "None"], [(0.8, 0.4), (0.6, 0.8)])
    f = tmp_path / "s1_metrics_wide.tsv"
    df.to_csv(f, sep="\t", index=False)
    data = summariser.load_metrics([f])
    assert set(data["classifier"]) == {"NA", "None"}


def run_main(summariser, tmp_path, monkeypatch, samples):
    """Write one wide table per sample, {sample: {classifier: value or row overrides}}, and run main()."""
    files = []
    for sample, classifiers in samples.items():
        rows = []
        for classifier, value in classifiers.items():
            row = {"sample": sample, "tool": f"{sample}_{classifier}", "classifier": classifier, "rank": "species"}
            if not isinstance(value, dict):
                value = {"Completeness": value, "Purity": value, "F1 score": value}
            rows.append({**row, **value})
        f = tmp_path / f"{sample}_metrics_wide.tsv"
        pd.DataFrame(rows).to_csv(f, sep="\t", index=False)
        files.append(str(f))
    prefix = tmp_path / "b"
    monkeypatch.setattr("sys.argv", ["summarise_benchmark.py", "--metrics", *files, "--output-prefix", str(prefix)])
    summariser.main()
    return prefix


def ranking_for(summariser, tmp_path, monkeypatch, samples):
    return pd.read_csv(f"{run_main(summariser, tmp_path, monkeypatch, samples)}_ranking.tsv", sep="\t")


def summary_for(summariser, tmp_path, monkeypatch, samples):
    return pd.read_csv(f"{run_main(summariser, tmp_path, monkeypatch, samples)}_summary.tsv", sep="\t")


def metric_rows(ranking, metric):
    return ranking[ranking["metric"] == metric].set_index("classifier")


def test_ranking_uses_only_shared_samples(summariser, tmp_path, monkeypatch):
    # A: easy 0.95, hard 0.30; B: easy 0.80
    samples = {"easy": {"A": .95, "B": .80}, "hard": {"A": .30}}
    ranking = ranking_for(summariser, tmp_path, monkeypatch, samples)
    top = ranking[ranking["metric"] == "Overall (mean rank)"].iloc[0]
    assert top["classifier"] == "A"
    assert top["n_samples_ranked"] == 1 and top["comparable"] == "yes"
    assert set(ranking["n_samples_ranked"]) == {1} and set(ranking["comparable"]) == {"yes"}
    assert metric_rows(ranking, "F1 score").loc["A", "mean"] == pytest.approx(.95)
    # the summary still uses all samples
    summary = summary_for(summariser, tmp_path, monkeypatch, samples)
    row = summary[(summary.classifier == "A") & (summary.metric == "F1 score")].iloc[0]
    assert row["n_samples"] == 2 and row["mean"] == pytest.approx(.625)


def test_ranking_without_shared_samples_is_marked(summariser, tmp_path, monkeypatch, capsys):
    ranking = ranking_for(summariser, tmp_path, monkeypatch, {"s1": {"A": .9}, "s2": {"B": .8}, "s3": {"B": .6}})
    assert set(ranking["comparable"]) == {"no"}
    rows = metric_rows(ranking, "F1 score")
    assert rows.loc["A", "n_samples_ranked"] == 1 and rows.loc["B", "n_samples_ranked"] == 2
    overall = metric_rows(ranking, "Overall (mean rank)")
    assert overall.loc["A", "n_samples_ranked"] == 1 and overall.loc["B", "n_samples_ranked"] == 2
    assert "WARNING: no sample has results" in capsys.readouterr().err


def test_median_differs_from_mean(summariser, tmp_path, monkeypatch):
    summary = summary_for(summariser, tmp_path, monkeypatch, {"s1": {"A": .1}, "s2": {"A": .2}, "s3": {"A": .9}})
    row = summary[summary["metric"] == "Completeness"].iloc[0]
    assert row["median"] == pytest.approx(.2) and row["mean"] == pytest.approx(.4)


@pytest.mark.parametrize("metric", ["Bray-Curtis distance", "Weighted UniFrac error"])
def test_lower_distance_ranks_first(summariser, tmp_path, monkeypatch, metric):
    # the better classifier sorts last by name, so that name order cannot produce the result
    ranking = ranking_for(summariser, tmp_path, monkeypatch, {"s1": {"A": {metric: .7}, "B": {metric: .2}}})
    rows = metric_rows(ranking, metric)
    assert rows.loc["B", "rank_position"] == 1 and rows.loc["A", "rank_position"] == 2
    assert set(rows["direction"]) == {"lower is better"}


def test_shared_samples_need_rows_at_the_ranking_rank(summariser):
    rows = [("s1", "A", "species"), ("s1", "B", "species"), ("s2", "A", "species"), ("s2", "B", "genus")]
    data = pd.DataFrame(rows, columns=["sample", "classifier", "rank"])
    assert summariser.shared_samples(data) == ["s1", "s2"]
    assert summariser.shared_samples(data, "species") == ["s1"]


def test_missing_metric_does_not_give_unpaired_means(summariser, tmp_path, monkeypatch):
    # C has no L1 value in the hard sample. A and B are still compared over both shared samples,
    # and C gets no mean, which would cover the easy sample only.
    def l1(value):
        return {"Completeness": .5, "L1 norm error": value}

    ranking = ranking_for(summariser, tmp_path, monkeypatch, {
        "easy": {"A": l1(.1), "B": l1(.2), "C": l1(.05)},
        "hard": {"A": l1(.9), "B": l1(.6), "C": l1(float("nan"))},
    })
    rows = metric_rows(ranking, "L1 norm error")
    assert rows["rank_position"].to_dict() == {"B": 1, "A": 2, "C": 3}
    assert rows.loc["A", "mean"] == pytest.approx(.5) and rows.loc["B", "mean"] == pytest.approx(.4)
    assert pd.isna(rows.loc["C", "mean"])
    assert rows["n_samples_ranked"].to_dict() == {"A": 2, "B": 2, "C": 2}
    assert rows.loc["C", "n_missing"] == 1
    assert set(metric_rows(ranking, "Completeness")["n_samples_ranked"]) == {2}


def test_single_classifier_and_sample(summariser, tmp_path, monkeypatch):
    ranking = ranking_for(summariser, tmp_path, monkeypatch, {"s1": {"A": .9}})
    assert set(ranking["rank_position"]) == {1} and set(ranking["n_samples_ranked"]) == {1}
    assert set(ranking["comparable"]) == {"yes"}


@pytest.mark.parametrize("samples, text", [
    ({"s1": {"A": .9, "B": .8}, "s2": {"A": .5}}, "computed from the 1 sample(s) with results from every classifier"),
    ({"s1": {"A": .9}, "s2": {"B": .8}}, "no sample has results from every classifier"),
])
def test_mqc_description_states_shared_samples(summariser, tmp_path, monkeypatch, samples, text):
    prefix = run_main(summariser, tmp_path, monkeypatch, samples)
    assert text in Path(f"{prefix}_table_mqc.tsv").read_text()


NAN = float("nan")


def l1_samples(values):
    """{classifier: [L1 per sample, NaN = no value]} as run_main input; Completeness is always reported."""
    n = len(next(iter(values.values())))
    return {f"s{i + 1}": {c: {"Completeness": .5, "L1 norm error": v[i]} for c, v in values.items()}
            for i in range(n)}


def test_sample_without_any_value_is_left_out_of_the_metric(summariser, tmp_path, monkeypatch):
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples({"A": [.1, NAN], "B": [.2, NAN]}))
    rows = metric_rows(ranking, "L1 norm error")
    assert rows["rank_position"].to_dict() == {"A": 1, "B": 2}
    assert rows["mean"].to_dict() == pytest.approx({"A": .1, "B": .2})
    assert set(rows["n_samples_ranked"]) == {1} and set(rows["n_missing"]) == {0}
    assert set(rows["comparable"]) == {"yes"}
    assert set(metric_rows(ranking, "Completeness")["n_samples_ranked"]) == {2}


def test_fewer_missing_samples_rank_first(summariser, tmp_path, monkeypatch):
    # B has the lowest errors but lacks two samples, A only one
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples(
        {"A": [NAN, .8, .8], "B": [NAN, NAN, .1], "C": [.9, .9, .9]}))
    rows = metric_rows(ranking, "L1 norm error")
    assert rows["rank_position"].to_dict() == {"C": 1, "A": 2, "B": 3}
    assert rows["n_missing"].to_dict() == {"C": 0, "A": 1, "B": 2}
    assert set(rows["n_samples_ranked"]) == {3}
    assert rows.loc[["A", "B"], "mean"].isna().all()


@pytest.mark.parametrize("a_s3, b_s3, positions", [
    (.6, .2, {"C": 1, "B": 2, "A": 3}),
    (.2, .2, {"C": 1, "A": 2, "B": 2}),
    (NAN, .2, {"C": 1, "B": 2, "A": 3}),
])
def test_incomplete_classifiers_are_compared_on_their_common_samples(summariser, tmp_path, monkeypatch,
                                                                     a_s3, b_s3, positions):
    # A lacks s1 and B lacks s2; only s3 can order them. The values outside s3 favour A.
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples(
        {"A": [NAN, .01, a_s3], "B": [.9, NAN, b_s3], "C": [.5, .5, .5]}))
    rows = metric_rows(ranking, "L1 norm error")
    assert rows["rank_position"].to_dict() == positions
    assert rows.loc[["A", "B"], "mean"].isna().all() and rows.loc["C", "mean"] == pytest.approx(.5)


def test_incomplete_classifiers_without_common_sample_tie(summariser, tmp_path, monkeypatch):
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples(
        {"A": [NAN, .1], "B": [.9, NAN], "C": [.5, .5]}))
    assert metric_rows(ranking, "L1 norm error")["rank_position"].to_dict() == {"C": 1, "A": 2, "B": 2}


def test_empty_classifier_does_not_remove_the_tie_break_of_the_others(summariser, tmp_path, monkeypatch):
    # A lacks s1, B lacks s2 and D has no value: A and B are ordered by s3, the sample they share
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples(
        {"A": [NAN, .01, .6], "B": [.9, NAN, .2], "C": [.5, .5, .5], "D": [NAN, NAN, NAN]}))
    assert metric_rows(ranking, "L1 norm error")["rank_position"].to_dict() == {"C": 1, "B": 2, "A": 3, "D": 4}


def test_equal_means_tie_despite_rounding_errors(summariser, tmp_path, monkeypatch):
    # (.1 + .2 + .3) / 3 and (.3 + .2 + .1) / 3 differ in the last bit
    assert (.1 + .2 + .3) / 3 != (.3 + .2 + .1) / 3
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples({"A": [.1, .2, .3], "B": [.3, .2, .1]}))
    assert set(metric_rows(ranking, "L1 norm error")["rank_position"]) == {1}
    assert set(metric_rows(ranking, "Overall (mean rank)")["rank_position"]) == {1}


def test_equal_mean_ranks_tie_despite_rounding_errors(summariser):
    # the stored mean ranks are compared after rounding, as the metric means are
    ranking = pd.DataFrame({"classifier": ["A", "B", "C"] * 2, "metric": ["x"] * 3 + ["y"] * 3, "rank": "species",
                            "mean": 0.0, "n_missing": 0, "n_samples_ranked": 1, "comparable": "yes",
                            "rank_position": [.1 + .2, .3, 3, .1 + .2, .3, 3], "direction": ""})
    overall = summariser.overall_rows(ranking, pd.Series(1, index=["A", "B", "C"]), True).set_index("classifier")
    assert overall["mean"]["A"] != overall["mean"]["B"]
    assert overall["rank_position"].to_dict() == {"A": 1, "B": 1, "C": 3}


def test_metric_without_any_value_is_not_ranked(summariser, tmp_path, monkeypatch):
    def row(f1):
        return {"Completeness": f1, "F1 score": f1, "Purity": NAN}

    ranking = ranking_for(summariser, tmp_path, monkeypatch, {"s1": {"A": row(.9), "B": row(.5)}})
    purity = metric_rows(ranking, "Purity")
    assert purity["rank_position"].isna().all() and purity["mean"].isna().all()
    assert set(purity["comparable"]) == {"no"}
    assert set(purity["n_samples_ranked"]) == {0} and set(purity["n_missing"]) == {0}
    overall = metric_rows(ranking, "Overall (mean rank)")
    assert overall["mean"].to_dict() == {"A": 1, "B": 2}     # Purity does not enter
    assert set(overall["comparable"]) == {"yes"}


def test_one_sample_with_a_missing_value(summariser, tmp_path, monkeypatch):
    ranking = ranking_for(summariser, tmp_path, monkeypatch, l1_samples({"A": [.4], "B": [.2], "C": [NAN]}))
    rows = metric_rows(ranking, "L1 norm error")
    assert rows["rank_position"].to_dict() == {"B": 1, "A": 2, "C": 3}
    assert rows["n_missing"].to_dict() == {"B": 0, "A": 0, "C": 1}


def test_classifier_without_any_metric_value_is_kept(summariser, tmp_path, monkeypatch):
    # D has rows but no value at all; A lacks one sample, so that the others are not all complete
    values = {"A": [NAN, .2], "B": [.3, .3], "D": [NAN, NAN]}
    samples = l1_samples(values)
    for classifiers in samples.values():
        classifiers["D"] = {"Completeness": NAN, "L1 norm error": NAN}
    ranking = ranking_for(summariser, tmp_path, monkeypatch, samples)
    rows = metric_rows(ranking, "L1 norm error")
    assert rows["rank_position"].to_dict() == {"B": 1, "A": 2, "D": 3}
    assert rows.loc["D", "n_missing"] == 2
    assert metric_rows(ranking, "Completeness").loc["D", "n_missing"] == 2


@pytest.mark.parametrize("samples, expected", [
    ({"s1": {"A": .9, "B": .8}}, True),
    ({"s1": {"A": .9}, "s2": {"B": .8}}, False),
])
def test_best_classifier_is_only_logged_when_comparable(summariser, tmp_path, monkeypatch, capsys,
                                                        samples, expected):
    run_main(summariser, tmp_path, monkeypatch, samples)
    assert ("Best overall classifier" in capsys.readouterr().err) is expected
