"""AI 整理与核对的验证：整理只是草稿，失败不能当作成功。"""
import pytest

from lab import drafting, llm, services
from lab.errors import BusinessError, DraftError


def codes(check):
    return [issue["code"] for issue in check["blocking"]]


def warns(check):
    return [issue["code"] for issue in check["warnings"]]


def test_改口消息必须留给老师选(conn):
    """周乐恒先说 DK-07 又说 DK-01，整理不许替他挑。"""
    text = "周乐恒：定时采样用的 ESP32 想借 DK-07。下周一还。\n周乐恒：打错了，DK-01，贴纸尾号是 01。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert "MULTI_ASSET" in codes(check)
    assert [item["asset_id"] for item in check["candidates"]] == ["DK-07", "DK-01"]
    assert check["can_submit"] is False


def test_只说型号必须按编号确认实物(conn):
    text = "想借 ESP32，串口联调，周一送回。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert "NEED_ASSET" in codes(check)
    assert len(check["candidates"]) == 8
    assert check["can_submit"] is False


def test_已经点收的设备不能再点收(conn):
    """"MT-03 放到门口蓝筐"：MT-03 已由陈佑楷点收，再点收就是重复。"""
    text = "苏芷琳：MT-03 我放到门口蓝筐了。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert "NOT_OUT" in codes(check)


def test_群里说已还但没点收仍可办点收(conn):
    """MT-01 没点收，所以归还草稿成立；同时提醒这只是线索。"""
    text = "陈俊熙：老师，MT-01 昨天没赶上，刚放在门边了。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert check["blocking"] == []
    assert "LEAD_ONLY" in warns(check)
    assert check["resolved"]["asset_id"] == "MT-01"
    assert check["resolved"]["action"] == "return"


def test_在外的设备不能再借出(conn):
    text = "周乐恒：想借 DK-01 继续采集。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert "ASSET_OUT" in codes(check)


def test_已在柜的设备可以借出(conn):
    text = "苏芷琳：周老师，我来拿 MT-03，明天社团课前送回。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert check["blocking"] == []
    assert check["resolved"]["asset_id"] == "MT-03"
    assert check["resolved"]["action"] == "lend"
    assert check["resolved"]["due_date"] is None
    assert any("相对日期" in item["message"] for item in check["warnings"])


def test_只说型号又已经在外时给出候选(conn):
    text = "迎宾还得用一台 Yanshee，上次那块。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert "NEED_ASSET" in codes(check)
    assert len(check["candidates"]) == 4
    assert "RB-03" in [item["asset_id"] for item in check["candidates"]]


def test_点名编号但看不出借还是还必须问(conn):
    text = "RB-03 那台 Yanshee 还要用。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert check["resolved"]["asset_id"] == "RB-03"
    assert "NEED_ACTION" in codes(check)
    assert check["can_submit"] is False


def test_群里只是问问不等于登记(conn):
    before = conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()["n"]
    text = "马彦彬：我想借 DK-04 调蓝牙，晚点去还是周一去得看排课。"
    check = drafting.check_draft(conn, drafting.build_draft(conn, text))
    assert check["resolved"]["asset_id"] == "DK-04"
    assert check["resolved"]["borrower"] == "马彦彬"
    after = conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()["n"]
    assert before == after, "整理不能直接写账"
    assert services.open_record(conn, "DK-04") is None


def test_空文本不能整理(conn):
    with pytest.raises(BusinessError) as excinfo:
        drafting.build_draft(conn, "   ")
    assert excinfo.value.code == "EMPTY_TEXT"


def test_没有配置接口时使用离线替身(conn, monkeypatch):
    monkeypatch.setattr(llm, "configured", lambda: False)
    draft = drafting.build_draft(conn, "想借 DK-04 调蓝牙。")
    assert "离线替身" in draft.source


def test_模型返回不可解析时整体失败(conn, monkeypatch):
    monkeypatch.setattr(llm, "configured", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda system, user: "抱歉，我不确定。")
    with pytest.raises(DraftError):
        drafting.build_draft(conn, "想借 DK-04。")


def test_模型返回缺字段时整体失败(conn, monkeypatch):
    monkeypatch.setattr(llm, "configured", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda system, user: '{"borrower": "马彦彬"}')
    with pytest.raises(DraftError):
        drafting.build_draft(conn, "想借 DK-04。")


def test_模型返回合法JSON时走同一条核对路径(conn, monkeypatch):
    payload = (
        "```json\n"
        '{"action": "lend", "asset_ids": ["DK-04"], "borrower": "马彦彬",'
        ' "purpose": "蓝牙控制", "due_date": "2026-12-21", "quote": "想借 DK-04 调蓝牙"}\n'
        "```"
    )
    monkeypatch.setattr(llm, "configured", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda system, user: payload)
    check = drafting.check_draft(conn, drafting.build_draft(conn, "想借 DK-04 调蓝牙，周一还。"))
    assert check["draft"]["source"] == "课程接口"
    assert check["blocking"] == []
    assert check["resolved"]["due_date"] == "2026-12-21"
    assert check["can_submit"] is True


def test_模型给了不存在的编号会被拦下(conn, monkeypatch):
    payload = '{"action": "lend", "asset_ids": ["DK-99"], "borrower": "马彦彬", "due_date": null}'
    monkeypatch.setattr(llm, "configured", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda system, user: payload)
    check = drafting.check_draft(conn, drafting.build_draft(conn, "想借 DK-99。"))
    assert "UNKNOWN_ASSET" in codes(check)
    assert check["can_submit"] is False
