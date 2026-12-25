"""路径与常量。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "值班资料"

ASSET_CSV = DATA_DIR / "设备台账.csv"
RECORD_CSV = DATA_DIR / "借用登记簿.csv"
NOTE_TXT = DATA_DIR / "交班便笺.txt"
CHAT_TXT = DATA_DIR / "实训室群聊.txt"

# 交接时点：2026 年 12 月 18 日 17:00（TASK.md 规定）
HANDOVER_AT = "2026-12-18 17:00"

# 正式库默认位置；设置环境变量 BORROW_DB 可以让试用跑在副本上
DB_PATH = Path(os.getenv("BORROW_DB") or (BASE_DIR / "data" / "borrow.db"))
