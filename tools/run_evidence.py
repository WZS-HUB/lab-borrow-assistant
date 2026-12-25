"""生成可判读的原始证据：真实启动一次服务，按顺序办理并把返回原样记下来。

用法：python tools/run_evidence.py
输出：验证证据/接口实测原始输出.txt
说明：全程在 data/证据试用.db 这份副本上操作，不动交付库。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
TRIAL = BASE / "data" / "证据试用.db"
OUT_DIR = BASE / "验证证据"
OUT_FILE = OUT_DIR / "接口实测原始输出.txt"
PORT = 8011


def prepare_trial_db() -> None:
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    delivered = BASE / "data" / "borrow.db"
    if delivered.exists():
        if TRIAL.exists():
            TRIAL.unlink()
        shutil.copyfile(delivered, TRIAL)
    elif TRIAL.exists():
        TRIAL.unlink()


def call(method: str, path: str, payload: dict | None = None):
    url = f"http://127.0.0.1:{PORT}{path}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def wait_ready(proc: subprocess.Popen) -> None:
    for _ in range(60):
        if proc.poll() is not None:
            raise SystemExit("服务启动失败，进程已退出。")
        try:
            status, _body = call("GET", "/api/state")
            if status == 200:
                return
        except OSError:
            pass
        time.sleep(0.25)
    raise SystemExit("服务在 15 秒内没有就绪。")


def main() -> int:
    prepare_trial_db()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["BORROW_DB"] = str(TRIAL)
    env["PORT"] = str(PORT)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=str(BASE),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    lines: list[str] = [
        "实训室设备借用与归还助手　接口实测原始输出",
        f"记录时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"服务：python app.py　端口 {PORT}",
        f"试用库：{TRIAL.name}（交付库的副本，交付数据未被改动）",
        "",
    ]
    step = 0

    def record(title: str, method: str, path: str, payload: dict | None = None) -> None:
        nonlocal step
        step += 1
        status, body = call(method, path, payload)
        lines.append(f"───── 第 {step} 步：{title} ─────")
        lines.append(f"{method} {path}")
        if payload is not None:
            lines.append("请求体：" + json.dumps(payload, ensure_ascii=False))
        lines.append(f"HTTP {status}")
        try:
            lines.append(json.dumps(json.loads(body), ensure_ascii=False, indent=2))
        except json.JSONDecodeError:
            lines.append(body)
        lines.append("")

    try:
        wait_ready(proc)

        record("接班看到的状态与账目统计", "GET", "/api/state")
        record("在借与逾期清单", "GET", "/api/out")
        record("按设备查历史：DK-01（改口后的那件）", "GET", "/api/history/DK-01")
        record("线索核对：群里说 MT-01 放在门边（连发两条）", "GET", "/api/leads?q=MT-01")
        record("线索核对：群里说 MT-03 放到门口蓝筐", "GET", "/api/leads?q=MT-03")
        record(
            "整理一条口述：能直接办理的（设备在柜、借用人对得上）",
            "POST",
            "/api/draft",
            {"text": "周乐恒 来借 TH-01，12 月 22 日还"},
        )
        record(
            "整理一条消息：门口那台被说成 MT-01",
            "POST",
            "/api/draft",
            {"text": "周乐恒 来借门口那台 MT-01，说到下周三还"},
        )
        record(
            "整理一条改口消息：先 DK-07 后 DK-01",
            "POST",
            "/api/draft",
            {"text": "刚说错了，是 DK-07……不对，是 DK-01，借给梁希研"},
        )
        record(
            "未点收就想再借同一件：拦截",
            "POST",
            "/api/lend",
            {"asset_id": "DK-01", "borrower": "沈亦舟", "purpose": "补测", "teacher": "陈佑楷"},
        )
        record("先点收 DK-01", "POST", "/api/receive", {"asset_id": "DK-01", "teacher": "陈佑楷"})
        record(
            "点收之后再借给另一人：允许",
            "POST",
            "/api/lend",
            {"asset_id": "DK-01", "borrower": "沈亦舟", "purpose": "补测", "teacher": "陈佑楷"},
        )
        record("同一件设备的历史仍然查得到全部记录", "GET", "/api/history/DK-01")
        record("对在柜设备点收：应当报错", "POST", "/api/receive", {"asset_id": "TH-01", "teacher": "陈佑楷"})
        record(
            "把班次时钟拨回交接时点之前：应当拒绝",
            "POST",
            "/api/clock",
            {"now": "2026-12-18 16:30"},
        )
        record("收尾：确认班次时钟没有漂移", "GET", "/api/state")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        OUT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if TRIAL.exists():
            TRIAL.unlink()
        for leftover in (TRIAL.with_name(TRIAL.name + "-wal"), TRIAL.with_name(TRIAL.name + "-shm")):
            if leftover.exists():
                leftover.unlink()

    print(f"已生成：{OUT_FILE}（共 {step} 步）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
