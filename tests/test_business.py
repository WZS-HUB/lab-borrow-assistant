"""围绕接班规则的验证：每一条对应 TASK.md 里的一句话。"""
import sqlite3

import pytest

from lab import clock, db, seed, services
from lab.errors import BusinessError


def test_播种数量与资料一致(conn):
    assert conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"] == 36
    assert conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()["n"] == 72
    assert clock.business_now(conn) == "2026-12-18 17:00"


def test_接班在外清单一共七件(conn, handover_open):
    assert sorted(item["asset_id"] for item in services.list_out(conn)) == handover_open


def test_点收两栏为空才算在借(conn):
    for asset_id in ("RB-03", "US-04", "DK-01", "MT-01", "UG-02", "TH-04", "DK-06"):
        record = services.open_record(conn, asset_id)
        assert record is not None
        assert record["return_at"] is None
        assert record["return_teacher"] is None


def test_同型号不同编号互不影响(conn):
    """DK-01 在外，不能因此把 DK-02 也当成在外。"""
    assert services.open_record(conn, "DK-01") is not None
    assert services.open_record(conn, "DK-02") is None
    services.lend(conn, asset_id="DK-02", borrower="测试代称", teacher="陈佑楷")
    assert services.open_record(conn, "DK-02")["borrower"] == "测试代称"


def test_没收回来不能再借(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.lend(conn, asset_id="DK-01", borrower="别人", teacher="陈佑楷")
    assert excinfo.value.code == "ASSET_OUT"
    assert "周乐恒" in excinfo.value.message


def test_数据库自己也挡住第二条未点收(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO records(asset_id, borrower, lend_at, lend_teacher, origin, created_at)"
            " VALUES('DK-01','硬塞','2026-12-18 17:00','陈佑楷','测试','2026-12-18 17:00')"
        )


def test_点收后才能再借且旧记录仍可查(conn):
    first = services.receive(conn, asset_id="DK-01", teacher="陈佑楷")
    assert first["return_at"] == "2026-12-18 17:00"
    assert first["is_open"] is False

    second = services.lend(conn, asset_id="DK-01", borrower="新借用人", teacher="陈佑楷")
    assert second["is_open"] is True

    history = services.history(conn, "DK-01")
    assert len(history["records"]) == 4
    assert history["records"][0]["id"] == second["id"]
    assert history["open"]["id"] == second["id"]
    assert history["borrowers"] == ["周乐恒", "新借用人", "李瑾萱", "蔡梓谦"]


def test_没有在借记录不能点收(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.receive(conn, asset_id="DK-02", teacher="陈佑楷")
    assert excinfo.value.code == "NOT_OUT"


def test_约定日期到了不等于已还(conn):
    """RB-03 约定 12-18，当天 17:00 仍在外面，只算今日到期。"""
    item = next(i for i in services.list_out(conn) if i["asset_id"] == "RB-03")
    assert item["status"] == "今日到期"
    assert item["overdue_days"] == 0
    assert item["return_at"] is None


def test_逾期按约定日期算天数(conn):
    item = next(i for i in services.list_out(conn) if i["asset_id"] == "MT-01")
    assert item["overdue_days"] == 1
    assert item["status"] == "逾期 1 天"


def test_没有约定归还日就是未知(conn):
    for asset_id in ("US-04", "TH-04"):
        item = next(i for i in services.list_out(conn) if i["asset_id"] == asset_id)
        assert item["due_date"] is None
        assert item["status"] == "未约归期"


def test_群里说已还不改账(conn):
    """陈俊熙在群里说 MT-01 放在门边，登记簿上仍没有点收，所以还在外。"""
    from lab import leads

    hits = leads.search("MT-01")
    assert any("门边" in hit["text"] for hit in hits)
    record = services.open_record(conn, "MT-01")
    assert record is not None and record["return_at"] is None


def test_借出与点收都要留时间(conn):
    record = services.lend(conn, asset_id="RB-04", borrower="验收代称", teacher="陈佑楷")
    assert record["lend_at"] == "2026-12-18 17:00"
    received = services.receive(conn, asset_id="RB-04", teacher="陈佑楷")
    assert received["return_at"] == "2026-12-18 17:00"
    assert received["lend_teacher"] == "陈佑楷"
    assert received["return_teacher"] == "陈佑楷"


def test_借用人必填(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.lend(conn, asset_id="RB-04", borrower="  ", teacher="陈佑楷")
    assert excinfo.value.code == "NO_BORROWER"


def test_签认老师必填(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.lend(conn, asset_id="RB-04", borrower="某同学", teacher="")
    assert excinfo.value.code == "NO_TEACHER"


def test_约定归还日不能早于借出日(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.lend(
            conn,
            asset_id="RB-04",
            borrower="某同学",
            teacher="陈佑楷",
            due_date="2026-12-17",
        )
    assert excinfo.value.code == "DUE_BEFORE_LEND"


def test_签认时间不能穿越到班次时钟之后(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.lend(
            conn,
            asset_id="RB-04",
            borrower="某同学",
            teacher="陈佑楷",
            at="2026-12-19 09:00",
        )
    assert excinfo.value.code == "FUTURE_TIME"


def test_点收时间不能早于借出时间(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.receive(conn, asset_id="RB-03", teacher="陈佑楷", at="2026-12-09 14:00")
    assert excinfo.value.code == "RETURN_BEFORE_LEND"


def test_不存在的编号被拒绝(conn):
    with pytest.raises(BusinessError) as excinfo:
        services.lend(conn, asset_id="DK-99", borrower="某同学", teacher="陈佑楷")
    assert excinfo.value.code == "UNKNOWN_ASSET"


def test_按设备查历史能回答上次借给谁(conn):
    """"就上次那块"：RB-04 的历史里有马彦彬与黄博远两笔，实际归还时间都在。"""
    data = services.history(conn, "RB-04")
    assert [item["borrower"] for item in data["records"]] == ["黄博远", "马彦彬"]
    assert data["records"][0]["return_at"] == "2026-12-07 15:04"
    assert data["records"][1]["return_at"] == "2026-11-20 14:19"
    assert data["status"] == "在柜"


def test_归位位置不用于判断在柜(conn):
    """DK-01 的归位位置是嵌入式区 A1，但它在外。"""
    data = services.history(conn, "DK-01")
    assert data["asset"]["home_location"] == "嵌入式区 A1"
    assert data["status"] == "在借"


def test_交接摘要含在外设备与提示(conn):
    text = services.summary(conn)
    assert "在借 7 件" in text
    assert "逾期 1 件" in text
    assert "MT-01" in text
    assert "未约定" in text


def test_重复播种会报错而不是叠加(conn):
    with pytest.raises(seed.SeedError):
        seed.seed(conn)


def test_列序变化时仍按列名对齐(tmp_path, monkeypatch):
    """换一套资料时列顺序可能不同，按列名对齐才不会把型号当成编号。"""
    fake = tmp_path / "借用登记簿.csv"
    fake.write_text(
        "点收老师,点收签认时间,约定归还日,经手老师,借出签认时间,用途,借用人（化名）,资产编号,登记页码行号\n"
        ",,2026-12-20,陈佑楷,2026-12-10 09:00,补测,测试代称,DK-02,09-01\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(seed.config, "RECORD_CSV", fake)
    row = seed.load_records()[0]
    assert row["asset_id"] == "DK-02"
    assert row["book_ref"] == "09-01"
    assert row["borrower"] == "测试代称"
    assert row["due_date"] == "2026-12-20"


def test_台账编号重复会被拒绝(tmp_path, monkeypatch):
    fake = tmp_path / "设备台账.csv"
    fake.write_text(
        "资产编号,设备名称,型号或套件标识,归位位置,资料性质\n"
        "DK-02,开发板,ESP32-DevKitC,嵌入式区 A1,虚构教学数据\n"
        "DK-02,开发板,ESP32-DevKitC,嵌入式区 A1,虚构教学数据\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(seed.config, "ASSET_CSV", fake)
    with pytest.raises(seed.SeedError) as info:
        seed.load_assets()
    assert "DK-02" in str(info.value)


def test_点收只填一栏的资料会被拒绝(tmp_path, monkeypatch):
    """规则是"点收两栏都空"才算没收回；只填一栏是资料不自洽，不能替老师猜。"""
    fake = tmp_path / "借用登记簿.csv"
    fake.write_text(
        "登记页码行号,资产编号,借用人（化名）,用途,借出签认时间,经手老师,约定归还日,点收签认时间,点收老师\n"
        "09-01,DK-02,测试代称,补测,2026-12-10 09:00,陈佑楷,,2026-12-11 10:00,\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(seed.config, "RECORD_CSV", fake)
    with pytest.raises(seed.SeedError) as info:
        seed.load_records()
    assert "09-01" in str(info.value)


def test_重置后回到接班状态(conn):
    services.lend(conn, asset_id="RB-04", borrower="临时", teacher="陈佑楷")
    seed.seed(conn, reset=True)
    assert conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()["n"] == 72
    assert services.open_record(conn, "RB-04") is None


def test_台账与登记簿的核对码写进库里(conn):
    assert db.get_meta(conn, "source_records_rows") == "72"
    assert len(db.get_meta(conn, "source_records_sha")) == 16
