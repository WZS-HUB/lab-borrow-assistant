"""课程大模型接口的最小封装。

没有配置 .env 时不算错，只是不能真实调用；整理逻辑会退回离线替身，
并在返回结果里标明来源，界面会显示"真实调用尚未验证"。
"""
from __future__ import annotations

import json
import os
from urllib.error import URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from . import config
from .errors import DraftError

load_dotenv(config.BASE_DIR / ".env")

TIMEOUT = 40


def settings() -> tuple[str, str, str]:
    url, key, model = (
        os.getenv("COURSE_" + name, "").strip() for name in ("BASE_URL", "API_KEY", "MODEL")
    )
    return url, key, model


def configured() -> bool:
    url, key, model = settings()
    return bool(url.startswith("https://") and key and model)


def chat(system: str, user: str) -> str:
    url, key, model = settings()
    if not configured():
        raise DraftError("没有可用的课程接口配置，本次整理没有真实调用模型。")

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0,
    }
    request = Request(
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
    )
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            payload = json.load(response)
        return payload["choices"][0]["message"]["content"]
    except (URLError, OSError, KeyError, ValueError, IndexError, TypeError) as exc:
        raise DraftError("调用未完成，请检查本地配置与网络。") from exc
