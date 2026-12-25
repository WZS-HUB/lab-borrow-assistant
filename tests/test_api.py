"""界面接口层的验证：同一套规则从 HTTP 进来也一样执行。"""
import pytest

from app import create_app


@pytest.fixture()
def client(tmp_path):
    application = create_app(tmp_path / "api.db")
    application.config.update(TESTING=True)
    with application.test_client() as test_client:
        yield test_client


def test_首页能打开(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "设备借用与归还" in response.get_data(as_text=True)


def test_状态接口回到交接时点(client):
    payload = client.get("/api/state").get_json()
    assert payload["business_now"] == "2026-12-18 17:00"
    assert payload["stats"]["records"] == 72
    assert payload["stats"]["out"] == 7


def test_在借接口有七件(client):
    payload = client.get("/api/out").get_json()
    assert len(payload["items"]) == 7
    assert payload["items"][0]["status"] in {"逾期 1 天", "今日到期", "在借"}
    assert payload["items"][0]["name"]
    assert payload["items"][0]["model"]


def test_接口借出再点收(client):
    lend = client.post(
        "/api/lend",
        json={"asset_id": "RB-04", "borrower": "验收代称", "purpose": "验收", "teacher": "陈佑楷"},
    )
    assert lend.status_code == 200
    record = lend.get_json()["record"]
    assert record["is_open"] is True
    assert record["origin"] == "软件"

    again = client.post(
        "/api/lend", json={"asset_id": "RB-04", "borrower": "插队", "teacher": "陈佑楷"}
    )
    assert again.status_code == 400
    assert again.get_json()["error"]["code"] == "ASSET_OUT"

    receive = client.post("/api/receive", json={"asset_id": "RB-04", "teacher": "陈佑楷"})
    assert receive.status_code == 200
    assert receive.get_json()["record"]["is_open"] is False

    assert len(client.get("/api/out").get_json()["items"]) == 7


def test_接口拒绝空借用人(client):
    response = client.post(
        "/api/lend", json={"asset_id": "RB-04", "borrower": "", "teacher": "陈佑楷"}
    )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "NO_BORROWER"


def test_接口整理失败返回422(client):
    response = client.post("/api/draft", json={"text": ""})
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "EMPTY_TEXT"


def test_接口整理草稿不改账(client):
    before = client.get("/api/state").get_json()["stats"]["records"]
    response = client.post("/api/draft", json={"text": "想借 DK-04 调蓝牙，周一还。"})
    assert response.status_code == 200
    check = response.get_json()["check"]
    assert check["resolved"]["asset_id"] == "DK-04"
    after = client.get("/api/state").get_json()["stats"]["records"]
    assert before == after


def test_历史接口返回登记页行(client):
    payload = client.get("/api/history/RB-04").get_json()["data"]
    assert payload["records"][0]["book_ref"] == "04-08"
    assert payload["borrowers"] == ["马彦彬", "黄博远"]


def test_未知编号返回400(client):
    response = client.get("/api/history/DK-99")
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "UNKNOWN_ASSET"


def test_线索接口只读(client):
    payload = client.get("/api/leads?q=DK-07").get_json()
    assert payload["hits"]
    assert any("何睿洋" in hit["text"] for hit in payload["hits"])


def test_班次时钟不能早于交接时点(client):
    response = client.post("/api/clock", json={"now": "2026-12-18 16:00"})
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "CLOCK_BEFORE_HANDOVER"

    ok = client.post("/api/clock", json={"now": "2026-12-18 18:30"})
    assert ok.status_code == 200
    assert client.get("/api/state").get_json()["business_now"] == "2026-12-18 18:30"


def test_交接摘要接口(client):
    text = client.get("/api/summary").get_json()["text"]
    assert "在借 7 件" in text
    assert "RB-03" in text
