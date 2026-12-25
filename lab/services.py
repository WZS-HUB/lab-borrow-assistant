"""业务规则：借出、点收、查询、交接摘要。

规则来源是 TASK.md 的接班要求，逐条落在这里：
1. 按单件办理，凭资产编号认实物。
2. 老师实际交付才算出借，实际点收才算归还，两次都留时间。
3. 没有未点收记录才能借出；点收后可以再借，旧记录仍然可查。
4. 约定日期到了、群里说已还，都不替代点收。
5. 约定归还日可以没有，没有就是未知，不要替老师编一个。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from . import clock, db
from .errors import BusinessError

LENT = "在借"
DUE_TODAY = "今日到期"
OVERDUE = "逾期"
UNKNOWN_DUE = "未约归期"

RECORD_SELECT = """
    SELECT r.*, a.name AS asset_name, a.model AS asset_model,
           a.home_location AS home_location
      FROM records r
      JOIN assets a ON a.asset_id = r.asset_id
"""


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in row.keys()}


def get_asset(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row:
    code = (asset_id or "").strip().upper()
    if not code:
        raise BusinessError("NO_ASSET", "请先写资产编号。")
    row = conn.execute("SELECT * FROM assets WHERE asset_id = ?", (code,)).fetchone()
    if row is None:
        raise BusinessError("UNKNOWN_ASSET", f"设备台账里没有 {code} 这个资产编号。")
    return row


def open_record(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row | None:
    return conn.execute(
        RECORD_SELECT + " WHERE r.asset_id = ? AND r.return_at IS NULL",
        ((asset_id or "").strip().upper(),),
    ).fetchone()


def due_status(due_date: str | None, now: datetime) -> tuple[str, int | None]:
    """返回（状态文字，逾期天数）。约定归还日当天不算逾期。"""
    if not due_date:
        return UNKNOWN_DUE, None
    due = clock.parse_date(due_date)
    days = (now.date() - due).days
    if days > 0:
        return f"{OVERDUE} {days} 天", days
    if days == 0:
        return DUE_TODAY, 0
    return LENT, 0


def decorate(row: sqlite3.Row, now: datetime) -> dict:
    item = _row_to_dict(row)
    item["name"] = row["asset_name"]
    item["model"] = row["asset_model"]
    item["is_open"] = row["return_at"] is None
    if item["is_open"]:
        item["status"], item["overdue_days"] = due_status(row["due_date"], now)
    else:
        item["status"], item["overdue_days"] = "已点收", None
    return item


def list_assets(conn: sqlite3.Connection) -> list[dict]:
    now = clock.business_now_dt(conn)
    rows = conn.execute(RECORD_SELECT + " WHERE r.return_at IS NULL").fetchall()
    open_map = {row["asset_id"]: decorate(row, now) for row in rows}
    result = []
    for asset in conn.execute("SELECT * FROM assets ORDER BY asset_id").fetchall():
        item = _row_to_dict(asset)
        opened = open_map.get(asset["asset_id"])
        item["status"] = opened["status"] if opened else "在柜"
        item["open"] = opened
        result.append(item)
    return result


def list_out(conn: sqlite3.Connection) -> list[dict]:
    """在借清单：谁借的、什么时候借走、约好哪天还、有没有到期。"""
    now = clock.business_now_dt(conn)
    rows = conn.execute(
        RECORD_SELECT
        + " WHERE r.return_at IS NULL"
        + " ORDER BY (r.due_date IS NULL), r.due_date, r.lend_at"
    ).fetchall()
    return [decorate(row, now) for row in rows]


def lend(
    conn: sqlite3.Connection,
    *,
    asset_id: str,
    borrower: str,
    purpose: str = "",
    due_date: str | None = None,
    teacher: str,
    at: str | None = None,
) -> dict:
    """确认设备与借用人后，老师实际交付才算借出。"""
    asset = get_asset(conn, asset_id)
    borrower = (borrower or "").strip()
    teacher = (teacher or "").strip()
    if not borrower:
        raise BusinessError("NO_BORROWER", "请写借用人（可以是虚构代称）。")
    if not teacher:
        raise BusinessError("NO_TEACHER", "借出要有经手老师签认。")

    opened = open_record(conn, asset["asset_id"])
    if opened is not None:
        raise BusinessError(
            "ASSET_OUT",
            f"{asset['asset_id']} 还没收回：{opened['borrower']} 于 {opened['lend_at']}"
            f" 借出，至今没有点收记录，不能再借出。",
        )

    now = clock.business_now_dt(conn)
    moment = clock.parse_dt(at, "借出签认时间") if at else now
    if moment > now:
        raise BusinessError(
            "FUTURE_TIME", f"借出签认时间不能晚于班次时钟 {clock.business_now(conn)}。"
        )

    due: str | None = None
    if due_date:
        parsed_due = clock.parse_date(due_date)
        if parsed_due < moment.date():
            raise BusinessError("DUE_BEFORE_LEND", "约定归还日不能早于借出日期。")
        due = parsed_due.strftime(clock.DATE_FMT)

    cursor = conn.execute(
        "INSERT INTO records(book_ref, asset_id, borrower, purpose, lend_at, lend_teacher,"
        " due_date, return_at, return_teacher, origin, created_at)"
        " VALUES(NULL, ?, ?, ?, ?, ?, ?, NULL, NULL, '软件', ?)",
        (
            asset["asset_id"],
            borrower,
            (purpose or "").strip(),
            clock.fmt(moment),
            teacher,
            due,
            clock.fmt(now),
        ),
    )
    row = conn.execute(RECORD_SELECT + " WHERE r.id = ?", (cursor.lastrowid,)).fetchone()
    return decorate(row, now)


def receive(
    conn: sqlite3.Connection,
    *,
    asset_id: str,
    teacher: str,
    at: str | None = None,
) -> dict:
    """老师实际点收才算归还；群里说"已还"不算。"""
    asset = get_asset(conn, asset_id)
    teacher = (teacher or "").strip()
    if not teacher:
        raise BusinessError("NO_TEACHER", "点收要有经手老师签认。")

    opened = open_record(conn, asset["asset_id"])
    if opened is None:
        raise BusinessError(
            "NOT_OUT",
            f"{asset['asset_id']} 当前没有未点收的借出记录，无法办理点收。",
        )

    now = clock.business_now_dt(conn)
    moment = clock.parse_dt(at, "点收签认时间") if at else now
    if moment > now:
        raise BusinessError(
            "FUTURE_TIME", f"点收签认时间不能晚于班次时钟 {clock.business_now(conn)}。"
        )
    if moment < clock.parse_dt(opened["lend_at"]):
        raise BusinessError(
            "RETURN_BEFORE_LEND",
            f"点收时间不能早于借出时间 {opened['lend_at']}。",
        )

    conn.execute(
        "UPDATE records SET return_at = ?, return_teacher = ? WHERE id = ?",
        (clock.fmt(moment), teacher, opened["id"]),
    )
    row = conn.execute(RECORD_SELECT + " WHERE r.id = ?", (opened["id"],)).fetchone()
    return decorate(row, now)


def history(conn: sqlite3.Connection, asset_id: str) -> dict:
    """按设备查：以前借给过谁、什么时候借走、实际什么时候还的。"""
    asset = get_asset(conn, asset_id)
    now = clock.business_now_dt(conn)
    rows = conn.execute(
        RECORD_SELECT + " WHERE r.asset_id = ? ORDER BY r.lend_at DESC, r.id DESC",
        (asset["asset_id"],),
    ).fetchall()
    records = [decorate(row, now) for row in rows]
    opened = next((item for item in records if item["is_open"]), None)
    return {
        "asset": _row_to_dict(asset),
        "status": opened["status"] if opened else "在柜",
        "open": opened,
        "records": records,
        "borrowers": sorted({item["borrower"] for item in records}),
    }


def by_borrower(conn: sqlite3.Connection, name: str) -> list[dict]:
    now = clock.business_now_dt(conn)
    rows = conn.execute(
        RECORD_SELECT + " WHERE r.borrower = ? ORDER BY r.lend_at DESC, r.id DESC",
        ((name or "").strip(),),
    ).fetchall()
    return [decorate(row, now) for row in rows]


def borrowers(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT DISTINCT borrower FROM records ORDER BY borrower").fetchall()
    return [row["borrower"] for row in rows]


def stats(conn: sqlite3.Connection) -> dict:
    now = clock.business_now_dt(conn)
    out = list_out(conn)
    overdue = [item for item in out if (item["overdue_days"] or 0) > 0]
    unknown = [item for item in out if not item["due_date"]]
    return {
        "assets": conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"],
        "records": conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()["n"],
        "out": len(out),
        "overdue": len(overdue),
        "unknown_due": len(unknown),
        "in_store": conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"] - len(out),
    }


def summary(conn: sqlite3.Connection) -> str:
    """换班用的交接摘要，纯文本，方便直接贴到群里或纸上。"""
    now = clock.business_now_dt(conn)
    out = list_out(conn)
    lines = [
        f"交接摘要　班次时钟 {clock.fmt(now)}　（交接时点 {clock.get_meta(conn, 'handover_at')}）",
        f"在借 {len(out)} 件；逾期 {sum(1 for i in out if (i['overdue_days'] or 0) > 0)} 件；"
        f"未约归期 {sum(1 for i in out if not i['due_date'])} 件。",
        "",
        "编号\t设备\t借用人\t用途\t借出时间\t约定归还\t状态",
    ]
    for item in out:
        lines.append(
            "\t".join(
                [
                    item["asset_id"],
                        item["asset_name"],
                    item["borrower"],
                    item["purpose"] or "-",
                    item["lend_at"],
                    item["due_date"] or "未约定",
                    item["status"],
                ]
            )
        )
    if not out:
        lines.append("（没有在外设备）")
    lines.append("")
    lines.append("约定日期到了或同学说已还，都要点收后才算归还。")
    return "\n".join(lines)


def assert_date_order(lend_at: str, return_at: str | None) -> None:
    """供校验用：点收时间不得早于借出时间。"""
    if not return_at:
        return
    if clock.parse_dt(return_at) < clock.parse_dt(lend_at):
        raise BusinessError("RETURN_BEFORE_LEND", "点收时间不能早于借出时间。")


__all__ = [
    "BusinessError",
    "LENT",
    "OVERDUE",
    "UNKNOWN_DUE",
    "DUE_TODAY",
    "list_assets",
    "list_out",
    "lend",
    "receive",
    "history",
    "by_borrower",
    "borrowers",
    "stats",
    "summary",
    "due_status",
    "open_record",
    "get_asset",
    "assert_date_order",
]
