"""后端发哪个前端目录可以用 NAGAYA_DIST 指到别处。

run-e2e.sh 靠它把前端打到自己的 dist/e2e：原来写死成 dist/pwa，跑一次 E2E 就把
没改完的前端（打包时还先清空一遍）发给了 8000 上的人。
"""

from __future__ import annotations

import importlib

from app import spa


def test_dist_follows_env(monkeypatch, tmp_path) -> None:
    try:
        monkeypatch.setenv("NAGAYA_DIST", str(tmp_path))
        importlib.reload(spa)
        assert spa.DIST == tmp_path
    finally:
        # 还原成默认目录：test_static / test_security 读的是模块上的 DIST
        monkeypatch.undo()
        importlib.reload(spa)
    assert spa.DIST != tmp_path
