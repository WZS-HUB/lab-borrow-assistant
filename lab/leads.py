"""群聊与便笺的只读检索。

这两份材料只提供线索：能帮老师想起"上次那块是哪块"，但不改任何账目。
"""
from __future__ import annotations

import re

from . import config

MODEL_TOKEN = re.compile(r"[A-Za-z0-9]{3,}")


def search(keyword: str, limit: int = 40) -> list[dict]:
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    needle = keyword.lower()
    hits: list[dict] = []
    sources = (("实训室群聊", config.CHAT_TXT), ("交班便笺", config.NOTE_TXT))
    for label, path in sources:
        if not path.exists():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if needle in line.lower():
                hits.append({"source": label, "line": number, "text": line.strip()})
                if len(hits) >= limit:
                    return hits
    return hits


def search_asset_detail(conn, asset_id: str) -> dict:
    """给设备历史页用：编号 + 型号一起搜，顺带带上台账里的名称。"""
    row = conn.execute(
        "SELECT asset_id, name, model FROM assets WHERE asset_id = ?", (asset_id.strip().upper(),)
    ).fetchone()
    if row is None:
        return {"asset_id": asset_id, "name": None, "model": None, "hits": []}
    hits = search(row["asset_id"])
    model_hits: list[dict] = []
    needles = {row["model"], *MODEL_TOKEN.findall(row["model"])}
    for needle in sorted(needles):
        for item in search(needle):
            if item not in hits and item not in model_hits:
                model_hits.append(item)
    return {
        "asset_id": row["asset_id"],
        "name": row["name"],
        "model": row["model"],
        "hits": hits + model_hits,
    }
