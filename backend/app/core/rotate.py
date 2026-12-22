"""「逐笔轮转」：除不尽的那 1 円这次轮到谁。

原来的依据是账目序号取模。序号不是只给除不尽的账用的 —— 除得尽的、转账、删掉的都占号，
轮下来近乎随机：真账 115 笔里，三个人平分、只多 1 円的 21 笔，9 次落在同一个人头上，
累计差出近 10 円。现在每笔记账时看**到此刻为止谁被零头多算了多少**，挑能让几个人最平的那一种。

挑出来的是一个轮转种子（core/split 的 rotate_seed），存在账目上：改这一笔时照旧用它，不会改个备注
就换了人。存种子之前记下的账没有这一格，照旧按序号算，一円不动。
"""

from __future__ import annotations

from collections import defaultdict
from fractions import Fraction
from typing import Any, Iterable, Mapping, Sequence

from app.core.split import split


def drift(rows: Iterable[tuple[int, Mapping[str, Any], Mapping[str, int]]]) -> dict[str, Fraction]:
    """每个人到现在被零头多算（正）/ 少算（负）了多少円。rows：(金额, 规则, 每人分摊)，只传按比例分的。"""
    # 先按「总权重」归堆用整数加，最后才变成分数：几千笔逐笔加分数会慢出一个量级
    piles: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for amount, rule, shares in rows:
        weights, adjust = rule.get("weights") or {}, rule.get("adjustments") or {}
        total = sum(weights.values())
        if not total:
            continue
        base = amount - sum(adjust.values())
        for m, w in weights.items():
            piles[m][total] += (shares.get(m, 0) - adjust.get(m, 0)) * total - base * w
    return {m: sum((Fraction(n, total) for total, n in by.items()), Fraction(0)) for m, by in piles.items()}


def pick_seed(
    rule: Mapping[str, Any], amount: int, *, order: Sequence[str], so_far: Mapping[str, Fraction]
) -> int | None:
    """这一笔用哪个种子，分完之后几个人累计最平。怎么轮都一样（除得尽）就是 None。"""
    options = {seed: split(rule, amount, order=order, rotate_seed=seed) for seed in range(len(order))}
    if all(shares == options[0] for shares in options.values()):
        return None

    def spread(seed: int) -> Fraction:
        after = drift([(amount, rule, options[seed])])
        return sum(((so_far.get(m, Fraction(0)) + d) ** 2 for m, d in after.items()), Fraction(0))

    return min(options, key=spread)
