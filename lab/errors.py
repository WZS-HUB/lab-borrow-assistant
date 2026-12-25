"""业务异常。"""
from __future__ import annotations


class BusinessError(Exception):
    """不满足业务规则，调用方应把 code 与 message 一并显示出来。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class DraftError(Exception):
    """自然语言没能整理出可用结构，不能当作办理成功。"""
