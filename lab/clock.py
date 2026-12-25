"""业务时钟与时间格式。

软件不用机器的"现在"，而是用一本班次时钟：接班时停在交接时点，
换班或需要记录具体签认时间时再推进。这样历史记录不会因为
跑测试、隔天打开而漂移，逾期也永远是对着同一个基准算。
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

from . import config
from .db import get_meta, set_meta
from .errors import BusinessError

DT_FMT = "%Y-%m-%d %H:%M"
DATE_FMT = "%Y-%m-%d"


def parse_dt(value: object, label: str = "时间") -> datetime:
    try:
        return datetime.strptime(str(value).strip(), DT_FMT)
    except (TypeError, ValueError):
        raise BusinessError("BAD_TIME", f"{label}应写成 2026-12-18 17:00 这样的格式。")


def parse_date(value: object, label: str = "约定归还日") -> date:
    try:
        return datetime.strptime(str(value).strip(), DATE_FMT).date()
    except (TypeError, ValueError):
        raise BusinessError("BAD_DATE", f"{label}应写成 2026-12-18 这样的格式。")


def fmt(moment: datetime) -> str:
    return moment.strftime(DT_FMT)


def business_now(conn: sqlite3.Connection) -> str:
    return get_meta(conn, "business_now", config.HANDOVER_AT) or config.HANDOVER_AT


def business_now_dt(conn: sqlite3.Connection) -> datetime:
    return parse_dt(business_now(conn), "班次时钟")


def set_business_now(conn: sqlite3.Connection, value: str) -> str:
    moment = parse_dt(value, "班次时钟")
    if moment < parse_dt(config.HANDOVER_AT, "交接时点"):
        raise BusinessError(
            "CLOCK_BEFORE_HANDOVER",
            f"班次时钟不能早于交接时点 {config.HANDOVER_AT}。",
        )
    set_meta(conn, "business_now", fmt(moment))
    return fmt(moment)
