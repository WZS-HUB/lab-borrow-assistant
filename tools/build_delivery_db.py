"""重建正式交付库：按值班资料播种，再用本软件借出一件 RB-04。

试用记录一律走副本（BORROW_DB 指向别的文件），不要用这个脚本反复跑。
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab import config, db, seed, services  # noqa: E402

BORROWER = "江予安"  # 自选的虚构代称，不在值班资料里
PURPOSE = "交付验收演示"
TEACHER = "陈佑楷"


def main() -> int:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(config.DB_PATH) + suffix)
        if candidate.exists():
            candidate.unlink()

    with db.session() as conn:
        result = seed.seed(conn)
        record = services.lend(
            conn, asset_id="RB-04", borrower=BORROWER, purpose=PURPOSE, teacher=TEACHER
        )
        digest = hashlib.sha256(Path(config.DB_PATH).read_bytes()).hexdigest()[:16]
        print(f"库：{config.DB_PATH}")
        print(f"播种：设备 {result['assets']} 件，登记 {result['records']} 笔")
        print(
            f"交付借出：{record['asset_id']} → {record['borrower']}"
            f"，借出签认 {record['lend_at']}，经手 {record['lend_teacher']}，"
            f"约定归还 {record['due_date'] or '未约定'}"
        )
        print(f"库里登记笔数：{services.stats(conn)['records']}，在外：{services.stats(conn)['out']}")
        print(f"库文件核对码：{digest}")
        print()
        print(services.summary(conn))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
