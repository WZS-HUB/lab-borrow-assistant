"""导出业务数据快照：只有设备与登记，不含代码、密钥和环境。

用于初版/终版提交时与提交号对应地留一份可判读的数据。
"""
from __future__ import annotations

import csv
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab import config, db  # noqa: E402

ASSET_HEADER = ["资产编号", "设备名称", "型号或套件标识", "归位位置"]
RECORD_HEADER = [
    "记录序号",
    "登记页码行号",
    "资产编号",
    "借用人（化名）",
    "用途",
    "借出签认时间",
    "经手老师",
    "约定归还日",
    "点收签认时间",
    "点收老师",
    "来源",
    "资料性质",
]


def git_commit() -> str:
    """取当前版本号，让快照能和提交号对上。"""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=config.BASE_DIR,
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "（本地无 git 仓库）"


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else config.BASE_DIR / "snapshots" / stamp
    target.mkdir(parents=True, exist_ok=True)

    with db.session() as conn:
        assets = conn.execute("SELECT * FROM assets ORDER BY asset_id").fetchall()
        records = conn.execute("SELECT * FROM records ORDER BY id").fetchall()

        with (target / "设备台账快照.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(ASSET_HEADER)
            for row in assets:
                writer.writerow(
                    [row["asset_id"], row["name"], row["model"], row["home_location"], "虚构教学数据"]
                )

        with (target / "借用登记快照.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(RECORD_HEADER)
            for row in records:
                writer.writerow(
                    [
                        row["id"],
                        row["book_ref"] or "",
                        row["asset_id"],
                        row["borrower"],
                        row["purpose"],
                        row["lend_at"],
                        row["lend_teacher"],
                        row["due_date"] or "",
                        row["return_at"] or "",
                        row["return_teacher"] or "",
                        row["origin"],
                        "虚构教学数据",
                    ]
                )

        open_count = conn.execute(
            "SELECT COUNT(*) FROM records WHERE return_at IS NULL"
        ).fetchone()[0]

        meta_lines = [
            f"快照时间：{datetime.now():%Y-%m-%d %H:%M}",
            f"对应版本（提交号）：{git_commit()}",
            f"交接时点：{db.get_meta(conn, 'handover_at')}",
            f"班次时钟：{db.get_meta(conn, 'business_now')}",
            f"设备台账核对码：{db.get_meta(conn, 'source_assets_sha')}",
            f"借用登记簿核对码：{db.get_meta(conn, 'source_records_sha')}",
            f"设备 {len(assets)} 件，登记 {len(records)} 笔，其中未点收 {open_count} 笔",
            "本快照只含业务数据，不含密钥、代码和运行环境。",
        ]
        (target / "快照说明.txt").write_text("\n".join(meta_lines) + "\n", encoding="utf-8")

    print(f"已导出：{target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
