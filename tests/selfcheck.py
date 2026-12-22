#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sci-stats-interpret 自检：只依赖 numpy/scipy 与本包 inference.py。
运行：python3 tests/selfcheck.py
覆盖主检验选择、效应量区间、配对、相关和 OLS；不是平台正式测试。
"""
import os
import sys
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources"))
import inference as I
import stat_analysis as S


def main():
    rng = np.random.default_rng(123)
    x, y = rng.normal(0, 1, 40), rng.normal(0.7, 1, 45)
    r = I.two_independent(x, y, ("A", "B"))
    assert r["primary_test"]["p"] is not None
    assert r["effect_size"]["lower"] < r["effect_size"]["estimate"] < r["effect_size"]["upper"]
    assert r["mean_difference"]["lower"] < r["mean_difference"]["estimate"] < r["mean_difference"]["upper"]

    x, y = rng.exponential(1, 12), rng.exponential(2, 12) + 1
    r = I.two_independent(x, y)
    assert r["primary_test"]["method"] == "Mann-Whitney U"
    assert -1 <= r["effect_size"]["estimate"] <= 1

    groups = [rng.normal(m, 1, 35) for m in (0, 1, 2)]
    r = I.multi_independent(groups, ["A", "B", "C"])
    assert r["primary_test"]["method"] == "one-way ANOVA"
    assert len(r["posthoc"]["comparisons"]) == 3
    assert r["effect_size"]["lower"] <= r["effect_size"]["estimate"] <= r["effect_size"]["upper"]

    # 固定强偏态样本，确保 Shapiro 前提稳定，而不是依赖随机抽样“碰巧”非正态。
    groups = [
        np.array([1, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2, 50]),
        np.array([2, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3, 60]),
        np.array([3, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 4, 70]),
    ]
    r = I.multi_independent(groups, ["A", "B", "C"])
    assert r["primary_test"]["method"] == "Kruskal-Wallis"
    assert r["effect_size"]["bootstrap_seed"] == 20261222
    assert all("p_holm" in c for c in r["posthoc"]["comparisons"])

    groups = [rng.normal(0, .5, 50), rng.normal(1, 2, 45), rng.normal(2, 4, 40)]
    r = I.multi_independent(groups, ["A", "B", "C"])
    assert r["primary_test"]["method"] == "Welch ANOVA"
    assert all(c["p"] is not None for c in r["posthoc"]["comparisons"])

    before = rng.normal(10, 2, 25)
    after = before + rng.normal(1, .5, 25)
    r = I.paired_test(before, after)
    assert r["design"] == "paired" and r["mean_difference"]["lower"] is not None

    x = rng.normal(size=200)
    y = .8 * x + rng.normal(scale=.4, size=200)
    r = I.correlation(x, y)
    assert r["pearson"]["ci95"]["lower"] < r["pearson"]["r"] < r["pearson"]["ci95"]["upper"]

    X = rng.normal(size=(100, 3))
    beta = np.array([2., -1., .5])
    y = 4 + X @ beta + rng.normal(scale=.8, size=100)
    r = I.multivariate_ols(X, y, ["x1", "x2", "x3"])
    assert len(r["coefficients"]) == 4
    assert all(c["ci95"]["lower"] < c["estimate"] < c["ci95"]["upper"] for c in r["coefficients"])
    assert S.parse_number("1,234.5") == 1234.5
    assert S.parse_number("１２.５") == 12.5
    assert S.parse_number("12abc") is None and S.parse_number("1,2,3") is None
    assert S.classify(0) == "true_zero" and S.norm_text(0) == "0"
    rows = [{"class": str(i % 3), "x": str(i + 0.5)} for i in range(30)]
    table = S.analyze_table("synthetic", rows, {"class", "x"}, {}, {}, [])
    assert set(table["descriptive"]) == {"x"} and table["group_field"] == "class"
    adjusted = I.holm([0.01, 0.04, 0.03, None])
    assert np.allclose(adjusted[:3], [0.03, 0.06, 0.06]) and adjusted[3] is None
    # 零方差/全同值退化路径：不得把不可计算写成普通“未显著”。
    r = I.paired_test(np.array([1., 2., 3.]), np.array([1., 2., 3.]))
    assert r["primary_test"]["p"] == 1.0 and r["effect_size"]["estimate"] == 0.0
    r = I.two_independent(np.ones(4), np.ones(4))
    assert r["status"] == "partial" and r["primary_test"]["p"] is None
    r = I.two_independent(np.ones(4), np.zeros(4))
    assert r["status"] == "partial" and r["effect_size"]["estimate"] is None
    r = I.multi_independent([np.ones(4), np.ones(5)], ["A", "B"])
    assert r["status"] == "partial" and "identical" in r["primary_test"]["method"]
    print("selfcheck: PASS (all assertions)")


if __name__ == "__main__":
    main()
