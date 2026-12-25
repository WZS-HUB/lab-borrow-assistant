"""把两份 CSV 播种成本地库。

播种只认资料本身：设备台账决定资产编号，借用登记簿决定每一笔借还事实。
群聊和便笺不参与播种——它们只是线索，不单独改账。
"""
from __future__ import annotations

import csv
import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path

from . import config, db


class SeedError(Exception):
    """资料本身不自洽，先别急着用。"""


ASSET_LABELS = {
    "asset_id": "资产编号",
    "name": "设备名称",
    "model": "型号或套件标识",
    "home_location": "归位位置",
}

RECORD_LABELS = {
    "book_ref": "登记页码行号",
    "asset_id": "资产编号",
    "borrower": "借用人（化名）",
    "purpose": "用途",
    "lend_at": "借出签认时间",
    "lend_teacher": "经手老师",
    "due_date": "约定归还日",
    "return_at": "点收签认时间",
    "return_teacher": "点收老师",
}


def _map_row(raw: dict[str, str], labels: dict[str, str], source: str) -> dict[str, str | None]:
    """先按列名对齐；列名变了才按原顺序兜底，免得换资料时错位而没人发现。"""
    keys = list(raw.keys())
    mapped: dict[str, str | None] = {}
    for index, key in enumerate(labels):
        label = labels[key]
        if label in raw:
            mapped[key] = _clean(raw[label])
        elif index < len(keys):
            mapped[key] = _clean(raw[keys[index]])
        else:
            raise SeedError(f"{source} 既没有「{label}」列，列数也不够（只有 {len(keys)} 列）。")
    return mapped


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def load_assets() -> list[dict[str, str]]:
    rows = []
    seen: dict[str, int] = {}
    for line_no, raw in enumerate(_read_csv(config.ASSET_CSV), start=2):
        item = _map_row(raw, ASSET_LABELS, "设备台账")
        if not all(item.values()):
            raise SeedError(f"设备台账第 {line_no} 行不完整：{raw}")
        code = item["asset_id"]
        if code in seen:
            raise SeedError(f"设备台账里 {code} 出现两次（第 {seen[code]} 行与第 {line_no} 行）。")
        seen[code] = line_no
        rows.append(item)  # type: ignore[arg-type]
    return rows


def load_records() -> list[dict[str, str | None]]:
    rows: list[dict[str, str | None]] = []
    for raw in _read_csv(config.RECORD_CSV):
        cleaned = _map_row(raw, RECORD_LABELS, "借用登记簿")
        for required in ("book_ref", "asset_id", "borrower", "lend_at", "lend_teacher"):
            if not cleaned.get(required):
                raise SeedError(f"借用登记簿 {cleaned.get('book_ref') or '?'} 缺 {required}")
        cleaned["purpose"] = cleaned.get("purpose") or ""
        if bool(cleaned.get("return_at")) != bool(cleaned.get("return_teacher")):
            raise SeedError(
                f"借用登记簿 {cleaned['book_ref']} 的点收两栏只填了一栏"
                f"（点收时间={cleaned.get('return_at') or '空'}，"
                f"点收老师={cleaned.get('return_teacher') or '空'}）。"
                "规则是两栏都空才算没收回，这种行不能猜，先核对原簿。"
            )
        rows.append(cleaned)
    return rows


def seed(conn: sqlite3.Connection, *, reset: bool = False) -> dict[str, int]:
    """建库并写入接班账目；reset=True 时先清空。"""
    db.init_schema(conn)
    if reset:
        conn.execute("DELETE FROM records")
        conn.execute("DELETE FROM assets")

    existing = conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()["n"]
    if existing and not reset:
        raise SeedError("库里已有登记，未覆盖。需要重建请显式 reset。")

    assets = load_assets()
    records = load_records()
    known = {item["asset_id"] for item in assets}

    for item in records:
        if item["asset_id"] not in known:
            raise SeedError(f"{item['book_ref']} 的资产编号 {item['asset_id']} 不在设备台账里。")

    for item in assets:
        conn.execute(
            "INSERT INTO assets(asset_id, name, model, home_location) VALUES(?, ?, ?, ?)",
            (item["asset_id"], item["name"], item["model"], item["home_location"]),
        )

    seeded_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    for item in records:
        is_open = not item["return_at"]
        if is_open:
            clash = conn.execute(
                "SELECT book_ref FROM records WHERE asset_id = ? AND return_at IS NULL",
                (item["asset_id"],),
            ).fetchone()
            if clash:
                raise SeedError(
                    f"{item['asset_id']} 同时有两条未点收记录："
                    f"{clash['book_ref']} 与 {item['book_ref']}"
                )
        try:
            conn.execute(
                "INSERT INTO records(book_ref, asset_id, borrower, purpose, lend_at,"
                " lend_teacher, due_date, return_at, return_teacher, origin, created_at)"
                " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, '登记簿', ?)",
                (
                    item["book_ref"],
                    item["asset_id"],
                    item["borrower"],
                    item["purpose"],
                    item["lend_at"],
                    item["lend_teacher"],
                    item["due_date"],
                    item["return_at"],
                    item["return_teacher"],
                    seeded_at,
                ),
            )
        except sqlite3.IntegrityError as exc:  # 兜底：唯一索引挡住第二条未点收
            raise SeedError(f"{item['book_ref']} 写入失败：{exc}") from exc

    db.set_meta(conn, "handover_at", config.HANDOVER_AT)
    db.set_meta(conn, "business_now", config.HANDOVER_AT)
    db.set_meta(conn, "seeded_at", seeded_at)
    db.set_meta(conn, "source_assets_sha", _digest(config.ASSET_CSV))
    db.set_meta(conn, "source_records_sha", _digest(config.RECORD_CSV))
    db.set_meta(conn, "source_assets_rows", str(len(assets)))
    db.set_meta(conn, "source_records_rows", str(len(records)))
    conn.commit()
    return {"assets": len(assets), "records": len(records)}


def ensure_seeded(conn: sqlite3.Connection) -> None:
    """库是空的就自动播种，老师打开软件即可接着这一班办理。"""
    db.init_schema(conn)
    count = conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"]
    if count == 0:
        seed(conn)


if __name__ == "__main__":
    import sys

    with db.session() as connection:
        result = seed(connection, reset="--reset" in sys.argv)
    print(f"已播种：设备 {result['assets']} 件，登记 {result['records']} 笔。")
