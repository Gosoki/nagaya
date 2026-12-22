"""看一眼、或者改掉备份目录。

    .venv/bin/python -m tools.backup_dir                  # 现在的目录能不能用
    .venv/bin/python -m tools.backup_dir /mnt/nas/nagaya  # 换成这个（先试写一次，用不了就不改）

Docker 下：`docker compose exec nagaya .venv/bin/python -m tools.backup_dir <容器里的路径>`，
那个路径要先在 docker-compose.yml 里挂出来。服务开着也能跑，改完立即生效。

网页上只能选默认目录（为什么见 routers/settings._backup_path_locked），指到外接盘、NAS 走这里。
deploy.sh 也调它，所以输出是固定的一行：「OK<TAB>绝对路径」或「BAD<TAB>原值<TAB>原因」。
退出码 0 能用 / 2 用不了 —— 不用 1，那是 Python 自己崩了的码。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from sqlmodel import Session

from app.db import DB_PATH, engine
from app.services import backup as backup_svc
from app.services import settings as settings_svc

WEB = (backup_svc.BASE_DIR.parent / "frontend").resolve()


def check(raw: str) -> Path:
    """这个目录能不能放备份：建得出来、写得进去、放在那儿不会丢也不会泄露。用不了就抛 ValueError"""
    in_docker = os.environ.get("NAGAYA_CONTAINER") == "1"   # Dockerfile 里设的：是跑在 nagaya 的镜像里
    target = backup_svc.resolve_backup_path(raw)
    # 备份是整本账的明文：不许落在前端目录下面（那个目录整个对外发）
    if target.is_relative_to(WEB):
        raise ValueError("不能放在 frontend/ 下面（那个目录整个对外发）")
    # 服务是 ProtectSystem=full 跑的：这几处对它是只读的，备份会天天失败
    if not in_docker and any(target.is_relative_to(p) for p in ("/usr", "/etc", "/boot", "/efi")):
        raise ValueError("不能放在 /usr、/etc、/boot 下面（服务对那里没有写权限）")
    # 只建最后一级、真写一次：和做备份走的是同一个函数
    backup_svc._prepare_dir(raw, create=True)
    # 容器里：这个目录得是挂出来的（和容器根目录不在同一个设备上），不然删容器备份就没了
    if in_docker and os.stat(target).st_dev == os.stat("/").st_dev:
        raise ValueError("这个目录没挂到宿主机上（docker-compose.yml 里加一行 volumes），删容器就没了")
    return target


def main(argv: list[str]) -> None:
    if any(a.startswith("-") for a in argv) or len(argv) > 1:
        sys.exit(__doc__)
    if not DB_PATH.exists():       # 连一下就会在那儿建出一个空账本
        sys.exit(f"账本不在：{DB_PATH}")
    with Session(engine) as s:
        raw = argv[0] if argv else str(settings_svc.get(s, "backup_path"))
        try:
            target = check(raw)
        except (ValueError, OSError) as e:         # BackupError 也是 ValueError
            print(f"BAD\t{raw}\t{e}")
            sys.exit(2)
        if argv:
            # 相对路径原样存（./backups）：换台机器、挪了仓库也还指着仓库里的那个目录
            settings_svc.set_(s, "backup_path", str(target) if Path(raw).expanduser().is_absolute() else raw)
        print(f"OK\t{target}")


if __name__ == "__main__":
    main(sys.argv[1:])
