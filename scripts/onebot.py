"""OneBot 11 HTTP 客户端 —— 全项目唯一的一份 API 封装。

NapCat 的 OneBot 11 实现：POST + JSON body，响应统一为
{"status":"ok","retcode":0,"data":...}。

关键语义：给群内非好友发私聊必须走「群临时会话」——
send_msg + message_type=private + group_id（缺 group_id 对非好友必失败）。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class OneBotError(RuntimeError):
    """OneBot 调用失败（连接错误 / HTTP 错误 / status != ok）。"""


class OneBot:
    def __init__(self, base: str, token: str = "", timeout: int = 40):
        self.base = base.rstrip("/")
        self.token = token
        self.timeout = timeout

    def call(self, action: str, **params):
        req = urllib.request.Request(
            f"{self.base}/{action}",
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.token}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise OneBotError(f"{action} HTTP {e.code}: {e.read()[:200]!r}") from e
        except urllib.error.URLError as e:
            raise OneBotError(f"{action} 连不上 {self.base}：{e.reason}") from e
        if d.get("status") != "ok":
            raise OneBotError(f"{action} 失败: {d.get('message')} | wording={d.get('wording')}")
        return d.get("data")

    # ------------------------------------------------------------- 常用接口

    def login_info(self) -> dict:
        return self.call("get_login_info") or {}

    def groups(self) -> list[dict]:
        return self.call("get_group_list") or []

    def members(self, group_id: int, no_cache: bool = True) -> list[dict]:
        return self.call("get_group_member_list", group_id=group_id, no_cache=no_cache) or []

    def friends(self) -> list[dict]:
        return self.call("get_friend_list") or []

    def send_private(self, user_id: int, group_id: int, text: str) -> dict:
        """群临时会话：message_type=private 且带 group_id。仅纯文字。"""
        return self.call("send_msg", message_type="private",
                         user_id=user_id, group_id=group_id, message=text)
