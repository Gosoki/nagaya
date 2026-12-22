"""结算方案 —— SPEC §4.5。

两种算法，对应设置项 `simplify_debts`：

* **最少转账（默认）**：贪心配对最大债权人 ↔ 最大债务人，n 个人最多 n−1 笔。
  副作用是会出现「原本没跟你有账的人要给你转钱」—— Splitwise 也一样，
  只有三四个室友，省笔数比保留债权对应关系更实用。
* **按原始债权**：谁垫的钱就还给谁，绕一圈回到自己的那部分抵掉。笔数多，但每一笔都解释得清。

两个都是纯函数，不碰数据库。
"""

from __future__ import annotations

from typing import Mapping, NamedTuple


class Transfer(NamedTuple):
    """一笔该转的钱：from_id 把 amount 円 交给 to_id。"""

    from_id: int
    to_id: int
    amount: int


class SettleError(ValueError):
    """**故意不注册到 main.py 的错误处理里。**

    它只在 Σ余额 ≠ 0 时抛 —— 那不是「用户输入不对」，是账本本身已经坏了。
    那种情况就该是 500：前端拿一句翻好的文案糊过去，等于把地基塌了这件事
    说成一次普通的操作失败。前端那条守卫测试（error-codes.spec.ts）也是照
    main.py 的注册元组推导要哪些文案的，所以这个类天然、且正确地不在名单里。
    """

    def __init__(self, code: str, message: str, **detail):
        super().__init__(message)
        self.code = code
        self.detail = detail


def plan_simplified(balances: Mapping[int, int]) -> list[Transfer]:
    """最少转账方案。

    balances 正数＝别人欠他，负数＝他欠别人，合计必须为 0。
    排序全部带 member id 兜底，保证同样的输入永远给出同样的方案 ——
    否则每次刷新账单转账对象都在变，没人敢照着转。
    """
    total = sum(balances.values())
    if total != 0:
        raise SettleError("unbalanced", f"余额合计是 {total}，不是 0，账本已经不平了", total=total)

    creditors = sorted(
        ((m, v) for m, v in balances.items() if v > 0), key=lambda x: (-x[1], x[0])
    )
    debtors = sorted(
        ((m, -v) for m, v in balances.items() if v < 0), key=lambda x: (-x[1], x[0])
    )

    transfers: list[Transfer] = []
    i = j = 0
    credit = list(creditors)
    debt = list(debtors)
    while i < len(credit) and j < len(debt):
        cm, cv = credit[i]
        dm, dv = debt[j]
        amount = min(cv, dv)
        if amount > 0:
            transfers.append(Transfer(from_id=dm, to_id=cm, amount=amount))
        credit[i] = (cm, cv - amount)
        debt[j] = (dm, dv - amount)
        if credit[i][1] == 0:
            i += 1
        if debt[j][1] == 0:
            j += 1
    return transfers


def plan_pairwise(pair_debts: Mapping[tuple[int, int], int]) -> list[Transfer]:
    """按原始债权结算：谁垫的钱就还给谁。

    pair_debts[(欠钱的人, 垫钱的人)] = 金额。同一对人双向的债先抵消，
    剩下的净额再消环（_drop_cycles），还剩的才生成一笔转账。
    """
    netted: dict[tuple[int, int], int] = {}
    for (debtor, creditor), amount in pair_debts.items():
        if debtor == creditor or amount == 0:
            continue
        key = (debtor, creditor) if debtor < creditor else (creditor, debtor)
        sign = 1 if (debtor, creditor) == key else -1
        netted[key] = netted.get(key, 0) + sign * amount

    edges: dict[int, dict[int, int]] = {}
    for (a, b), net in netted.items():
        if net > 0:
            edges.setdefault(a, {})[b] = net
        elif net < 0:
            edges.setdefault(b, {})[a] = -net
    _drop_cycles(edges)
    transfers = [Transfer(from_id=a, to_id=b, amount=v) for a, outs in edges.items() for b, v in outs.items()]
    return sorted(transfers, key=lambda t: (-t.amount, t.from_id, t.to_id))


def _drop_cycles(edges: dict[int, dict[int, int]]) -> None:
    """1 欠 2、2 欠 3、3 又欠 1：绕一圈的那部分谁都不用转，每条边减去环里最小的那一额。

    不消的话，三个人的余额全是 0，方案却还叫他们各转一笔、转完又回到原地。
    只减不加：每个人的净额不变，也不会冒出原来没有的债权关系。
    每消一个环至少少一条边，必然停得下来；按 id 升序找，同样的债永远给出同样的方案。
    """
    while (cycle := _find_cycle(edges)) is not None:
        hops = list(zip(cycle, cycle[1:] + cycle[:1]))
        least = min(edges[a][b] for a, b in hops)
        for a, b in hops:
            edges[a][b] -= least
            if edges[a][b] == 0:
                del edges[a][b]


def _find_cycle(edges: Mapping[int, Mapping[int, int]]) -> list[int] | None:
    """从最小的 id 起按升序深搜，碰到这条路上已经走过的人，那一段就是环。没有环返回 None"""
    path: list[int] = []
    done: set[int] = set()

    def walk(m: int) -> list[int] | None:
        if m in path:
            return path[path.index(m):]
        if m in done:
            return None
        path.append(m)
        for to in sorted(edges.get(m, {})):
            if (found := walk(to)) is not None:
                return found
        path.pop()
        done.add(m)
        return None

    for start in sorted(edges):
        if (found := walk(start)) is not None:
            return found
    return None

