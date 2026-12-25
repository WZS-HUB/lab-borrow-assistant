"""把学生的自然语言整理成可核对的借还草稿。

两点必须守住：
- 整理结果只是草稿，写不写账由老师核对后决定；
- 整理不出结构（模型调不通、返回不可解析、字段对不上）就算失败，
  如实报错让人手动办理，绝不退化成"办成了"。
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from . import clock, config, llm, services
from .errors import BusinessError, DraftError

ACTION_LEND = "lend"
ACTION_RETURN = "return"
ACTION_UNKNOWN = "unknown"

ASSET_CODE = re.compile(r"(DK|MT|RB|WK|UG|TH|US|LS)\s*[-－–]?\s*(\d{1,2})(?!\d)", re.I)
ABS_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
CN_DATE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日")
REL_DATE = re.compile(r"明天|后天|今天|当天|下周[一二三四五六日天]?|周[一二三四五六日天]|下个月|月底")
CHAT_NAME = re.compile(r"^M\d+\s+\d{1,2}:\d{2}\s+(\S+)", re.M)

RETURN_WORDS = ("送回", "归还", "还回", "放回", "放在", "放到", "交回", "交给", "已还", "点收", "收下", "送到")
LEND_WORDS = ("想借", "借", "领", "拿走", "带走", "取走", "拿去", "来拿", "来取")

MODEL_KEYWORDS = ("ESP32", "DevKitC", "UT33D", "Yanshee", "悟空", "uGOT", "DHT22", "HC-SR04", "GL5528")


@dataclass
class Draft:
    action: str
    asset_ids: list[str] = field(default_factory=list)
    borrower: str | None = None
    purpose: str | None = None
    due_date: str | None = None
    quote: str = ""
    source: str = "离线替身"
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "asset_ids": self.asset_ids,
            "borrower": self.borrower,
            "purpose": self.purpose,
            "due_date": self.due_date,
            "quote": self.quote,
            "source": self.source,
            "notes": self.notes,
        }


def _roster(conn: sqlite3.Connection) -> list[str]:
    names = set(services.borrowers(conn))
    if config.CHAT_TXT.exists():
        names.update(CHAT_NAME.findall(config.CHAT_TXT.read_text(encoding="utf-8-sig")))
    return sorted((name for name in names if len(name) >= 2), key=len, reverse=True)


def _asset_codes(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT asset_id FROM assets ORDER BY asset_id").fetchall()
    return [row["asset_id"] for row in rows]


def _pick_action(text: str) -> str:
    """取最早出现的动作词：先说"想借"，后面提"送回"也不算已归还。"""
    best = (len(text) + 1, ACTION_UNKNOWN)
    for word in LEND_WORDS:
        index = text.find(word)
        if index != -1 and index < best[0]:
            best = (index, ACTION_LEND)
    for word in RETURN_WORDS:
        index = text.find(word)
        if index != -1 and index < best[0]:
            best = (index, ACTION_RETURN)
    return best[1]


def _pick_due(text: str, now: datetime) -> tuple[str | None, list[str]]:
    notes: list[str] = []
    match = ABS_DATE.search(text)
    if match:
        year, month, day = (int(part) for part in match.groups())
        try:
            return datetime(year, month, day).strftime(clock.DATE_FMT), notes
        except ValueError:
            notes.append(f"原文的日期 {match.group(0)} 不是合法日期，未采用。")
    match = CN_DATE.search(text)
    if match:
        month, day = (int(part) for part in match.groups())
        try:
            return datetime(now.year, month, day).strftime(clock.DATE_FMT), notes
        except ValueError:
            notes.append(f"原文的日期 {match.group(0)} 不是合法日期，未采用。")
    if REL_DATE.search(text):
        notes.append("原文用的是相对日期，无法自动换算，约定归还日留空待人工填写。")
    return None, notes


def _model_candidates(conn: sqlite3.Connection, text: str) -> list[str]:
    hits: list[str] = []
    upper = text.upper()
    for keyword in MODEL_KEYWORDS:
        if keyword.upper() in upper:
            rows = conn.execute(
                "SELECT asset_id, model FROM assets WHERE UPPER(model) LIKE ?",
                (f"%{keyword.upper()}%",),
            ).fetchall()
            hits.extend(row["asset_id"] for row in rows)
    return sorted(set(hits))


def draft_offline(conn: sqlite3.Connection, text: str) -> Draft:
    now = clock.business_now_dt(conn)
    codes = []
    for prefix, digits in ASSET_CODE.findall(text):
        code = f"{prefix.upper()}-{int(digits):02d}"
        if code not in codes:
            codes.append(code)

    borrower = next((name for name in _roster(conn) if name in text), None)
    due_date, notes = _pick_due(text, now)
    if not codes:
        notes.append("原话没给出资产编号；同型号设备不止一件，必须按编号确认实物。")

    return Draft(
        action=_pick_action(text),
        asset_ids=codes,
        borrower=borrower,
        purpose=None,
        due_date=due_date,
        quote=text.strip(),
        source="离线替身（未调用真实模型）",
        notes=notes,
    )


SYSTEM_PROMPT = """你是实训室值班台的登记整理助手。老师会把学生的一句话转给你，
你要整理成一条待老师核对的借还草稿。

硬性要求：
1. 只能使用下面给出的资产编号，不得编造编号。
2. 学生只说型号（如 ESP32、Yanshee、uGOT）而没给编号时，asset_ids 必须为空数组，不要猜。
3. 一句话里出现多个编号时，asset_ids 全部列出，不要替老师选。
4. 保留原意：说"想借"就是借出；说"已经放回/送回"才是归还。学生自己说已还，也只当归还草稿，仍需老师点收。
5. 没提到约定归还日就给 null，不要编日期。
6. 只输出一个 JSON 对象，不要代码围栏、不要解释。

JSON 结构：
{"action": "lend" 或 "return" 或 "unknown",
 "asset_ids": ["DK-01"],
 "borrower": "姓名或 null",
 "purpose": "用途或 null",
 "due_date": "YYYY-MM-DD 或 null",
 "quote": "原文中最能支撑判断的一句"}
"""


def _parse_model_json(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise DraftError("模型没有返回 JSON，本次整理失败。")
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise DraftError(f"模型返回的内容无法解析（{exc.msg}），本次整理失败。") from exc
    if not isinstance(payload, dict):
        raise DraftError("模型返回的不是一个对象，本次整理失败。")
    for key in ("action", "asset_ids"):
        if key not in payload:
            raise DraftError(f"模型返回缺少 {key} 字段，本次整理失败。")
    return payload


def draft_with_model(conn: sqlite3.Connection, text: str) -> Draft:
    known = "、".join(_asset_codes(conn))
    roster = "、".join(_roster(conn))
    user = (
        f"可用资产编号：{known}\n"
        f"已知借用人（化名）：{roster}\n"
        f"当前班次时钟：{clock.business_now(conn)}\n"
        f"学生原话：{text}"
    )
    payload = _parse_model_json(llm.chat(SYSTEM_PROMPT, user))

    action = str(payload.get("action") or ACTION_UNKNOWN).strip().lower()
    if action not in (ACTION_LEND, ACTION_RETURN):
        action = ACTION_UNKNOWN
    codes = payload.get("asset_ids") or []
    if not isinstance(codes, list):
        raise DraftError("模型返回的 asset_ids 不是数组，本次整理失败。")
    normalised = []
    for code in codes:
        match = ASSET_CODE.search(str(code))
        if match:
            item = f"{match.group(1).upper()}-{int(match.group(2)):02d}"
            if item not in normalised:
                normalised.append(item)

    due = payload.get("due_date")
    due_text = str(due).strip() if due else None
    notes: list[str] = []
    if due_text:
        try:
            due_text = clock.parse_date(due_text).strftime(clock.DATE_FMT)
        except BusinessError:
            notes.append(f"模型给的约定归还日 {due!r} 不是合法日期，未采用。")
            due_text = None

    return Draft(
        action=action,
        asset_ids=normalised,
        borrower=(str(payload.get("borrower")).strip() if payload.get("borrower") else None),
        purpose=(str(payload.get("purpose")).strip() if payload.get("purpose") else None),
        due_date=due_text,
        quote=str(payload.get("quote") or text).strip(),
        source="课程接口",
        notes=notes,
    )


def build_draft(conn: sqlite3.Connection, text: str) -> Draft:
    text = (text or "").strip()
    if not text:
        raise BusinessError("EMPTY_TEXT", "先粘贴学生的原话，再来整理。")
    if llm.configured():
        return draft_with_model(conn, text)
    return draft_offline(conn, text)


def _candidate_details(conn: sqlite3.Connection, codes: list[str]) -> list[dict]:
    result = []
    for code in codes:
        row = conn.execute(
            "SELECT asset_id, name, model, home_location FROM assets WHERE asset_id = ?", (code,)
        ).fetchone()
        if row is None:
            continue
        opened = services.open_record(conn, code)
        result.append(
            {
                "asset_id": row["asset_id"],
                "name": row["name"],
                "model": row["model"],
                "home_location": row["home_location"],
                "status": "在借" if opened else "在柜",
                "holder": opened["borrower"] if opened else None,
            }
        )
    return result


def check_draft(conn: sqlite3.Connection, draft: Draft) -> dict:
    """对着台账和未点收记录核一遍，把能不能办的理由摆清楚。"""
    blocking: list[dict] = []
    warnings: list[dict] = []

    valid = [
        code
        for code in draft.asset_ids
        if conn.execute("SELECT 1 FROM assets WHERE asset_id = ?", (code,)).fetchone()
    ]
    for code in draft.asset_ids:
        if code not in valid:
            blocking.append({"code": "UNKNOWN_ASSET", "message": f"设备台账里没有 {code}。"})

    target = valid[0] if len(valid) == 1 else None
    candidates: list[dict] = []

    if len(valid) > 1:
        candidates = _candidate_details(conn, valid)
        blocking.append(
            {
                "code": "MULTI_ASSET",
                "message": "原话提到不止一个资产编号，请确认到底办哪一件。",
            }
        )
    elif not valid:
        hints = _model_candidates(conn, draft.quote)
        if hints:
            candidates = _candidate_details(conn, hints)
            blocking.append(
                {
                    "code": "NEED_ASSET",
                    "message": f"原话只说型号，同型号有 {len(candidates)} 件，必须凭编号认实物。",
                }
            )
        else:
            blocking.append({"code": "NO_ASSET", "message": "原话里找不到资产编号。"})

    if draft.action == ACTION_UNKNOWN:
        blocking.append(
            {"code": "NEED_ACTION", "message": "看不出是借出还是归还，请人工确认。"}
        )

    if target:
        opened = services.open_record(conn, target)
        if draft.action == ACTION_LEND and opened is not None:
            blocking.append(
                {
                    "code": "ASSET_OUT",
                    "message": f"{target} 还没收回（{opened['borrower']} 于 {opened['lend_at']} 借出），"
                    "不能再次借出。",
                }
            )
        if draft.action == ACTION_RETURN and opened is None:
            blocking.append(
                {
                    "code": "NOT_OUT",
                    "message": f"{target} 当前没有未点收的借出记录，不能办点收。",
                }
            )
        if draft.action == ACTION_RETURN and opened is not None:
            warnings.append(
                {
                    "code": "RECEIVE_NEEDS_CHECK",
                    "message": f"点收后将落在 {opened['borrower']} 于 {opened['lend_at']} 借出的那笔记录上，"
                    "请确认实物编号与借出记录里的编号一致。",
                }
            )

    if draft.action == ACTION_LEND:
        if not draft.borrower:
            blocking.append({"code": "NEED_BORROWER", "message": "还没识别出借用人。"})
        elif len(draft.borrower) < 2:
            blocking.append({"code": "BAD_BORROWER", "message": "借用人太短，请填写完整的化名。"})

    now = clock.business_now_dt(conn)
    if draft.due_date:
        try:
            due = clock.parse_date(draft.due_date)
            if draft.action == ACTION_LEND and due < now.date():
                blocking.append(
                    {"code": "DUE_BEFORE_LEND", "message": "约定归还日早于当前班次日期。"}
                )
        except BusinessError:
            blocking.append({"code": "BAD_DUE", "message": "约定归还日不是合法日期。"})

    for note in draft.notes:
        warnings.append({"code": "NOTE", "message": note})

    if draft.action == ACTION_RETURN:
        warnings.append(
            {
                "code": "LEAD_ONLY",
                "message": "群里说已还只是线索，仍以老师实际点收为准。",
            }
        )

    return {
        "draft": draft.as_dict(),
        "resolved": {
            "asset_id": target,
            "action": draft.action,
            "borrower": draft.borrower,
            "purpose": draft.purpose,
            "due_date": draft.due_date,
        },
        "candidates": candidates,
        "blocking": blocking,
        "warnings": warnings,
        "can_submit": not blocking and bool(target),
        "model_configured": llm.configured(),
    }
