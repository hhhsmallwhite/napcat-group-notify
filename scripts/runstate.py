"""运行目录与状态管理 —— 断点续跑与防重发的核心。

每次任务一个独立目录 output/runs/<YYYYMMDD_HHMMSS>/：
  plan.json     待发送清单 + 消息原文 + 消息 SHA256（plan 时冻结）
  results.json  逐条发送结果（每发一条落盘一次）
  state.json    阶段状态机 {"stages": {doctor/match/plan/test/send/report: {...}}}
  report.md     由 report.py 生成

安全不变量：
  * send/test 前必须校验消息哈希与 plan 一致，防止「看过清单又换消息」
  * 续跑只跳过 ok=true 的 uid；失败项允许重试；未尝试项保持未发送
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path


def message_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Run:
    def __init__(self, run_dir):
        self.dir = Path(run_dir)
        self.plan_path = self.dir / "plan.json"
        self.results_path = self.dir / "results.json"
        self.state_path = self.dir / "state.json"
        self.report_path = self.dir / "report.md"

    # ------------------------------------------------------------ 创建/定位

    @classmethod
    def create(cls, runs_root) -> "Run":
        root = Path(runs_root)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        d = root / ts
        n = 1
        while d.exists():  # 同一秒内多次创建时加后缀，避免 exist_ok 冲突
            n += 1
            d = root / f"{ts}_{n}"
        d.mkdir(parents=True)
        run = cls(d)
        run.save_state({"run_id": d.name, "created_at": now_iso(), "stages": {}})
        return run

    @classmethod
    def latest(cls, runs_root) -> "Run":
        root = Path(runs_root)
        dirs = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
        if not dirs:
            raise SystemExit("[!] 还没有任何运行记录，请先执行 notify.py plan 或 notify.py run")
        return cls(dirs[-1])

    # ------------------------------------------------------------ JSON 读写

    @staticmethod
    def _read(path: Path, default):
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write(path: Path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_plan(self) -> dict:
        return self._read(self.plan_path, {})

    def save_plan(self, plan: dict):
        self._write(self.plan_path, plan)

    def load_results(self) -> list[dict]:
        return self._read(self.results_path, [])

    def save_results(self, results: list[dict]):
        self._write(self.results_path, results)

    def load_state(self) -> dict:
        return self._read(self.state_path, {"stages": {}})

    def save_state(self, state: dict):
        self._write(self.state_path, state)

    def mark_stage(self, name: str, **info):
        st = self.load_state()
        st.setdefault("stages", {})[name] = {"at": now_iso(), **info}
        self.save_state(st)

    # ------------------------------------------------------------ 业务规则

    def require_plan(self) -> dict:
        plan = self.load_plan()
        if not plan.get("targets"):
            raise SystemExit(f"[!] {self.dir} 还没有有效 plan，请先执行 notify.py plan")
        return plan

    def verify_message(self, message: str) -> dict:
        """返回 plan；消息与 plan 冻结时不一致则拒绝继续。"""
        plan = self.require_plan()
        if plan.get("message_sha256") != message_hash(message):
            raise SystemExit(
                "[!] 当前消息与 plan 时冻结的消息不一致（message.txt 可能被改过）。\n"
                "    为防止「看过清单又换消息」，请重新执行 notify.py plan 生成新 run。"
            )
        return plan

    def sent_ok_uids(self) -> set[int]:
        return {r["user_id"] for r in self.load_results() if r.get("ok")}

    def final_results(self) -> list[dict]:
        """每个 uid 只取最新一条结果（续跑会留下 旧失败+新成功 多条记录）。

        统计成功/失败必须用这个最终状态视图，而不是按记录条数。
        返回顺序按首次出现排序。
        """
        latest: dict[int, dict] = {}
        for r in self.load_results():
            latest[r["user_id"]] = r
        return list(latest.values())

    def pending_targets(self) -> list[dict]:
        done = self.sent_ok_uids()
        return [t for t in self.require_plan().get("targets", []) if t["user_id"] not in done]
