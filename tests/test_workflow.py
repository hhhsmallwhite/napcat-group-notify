"""workflow.py 离线单测：发送前置校验、断点续跑、连续失败熔断（mock OneBot）。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import workflow  # noqa: E402
from runstate import Run, message_hash, now_iso  # noqa: E402


class FakeBot:
    """替换 workflow.OneBot 的假客户端：记录发送顺序，可设定失败 uid。"""

    def __init__(self, *args, **kwargs):
        self.sent: list[int] = []
        self.fail_uids: set[int] = set()

    def send_private(self, user_id, group_id, text):
        self.sent.append(user_id)
        if user_id in self.fail_uids:
            raise RuntimeError("模拟发送失败")
        return {"message_id": 1000 + user_id}


class TestSend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Run.create(Path(self.tmp.name))
        self.msg = "hello"
        self.run.save_plan({
            "group_id": 1, "message": self.msg,
            "message_sha256": message_hash(self.msg), "created_at": now_iso(),
            "targets": [{"name": n, "user_id": u, "card": n}
                        for n, u in [("A", 1), ("B", 2), ("C", 3)]],
        })
        self.cfg = {"ob11_http": "http://x", "group_id": 1, "test_user_id": 99,
                    "min_gap_sec": 0, "max_gap_sec": 0, "max_consecutive_fail": 2}
        self.bot = FakeBot()
        self._orig = workflow.OneBot
        workflow.OneBot = lambda *a, **k: self.bot

    def tearDown(self):
        workflow.OneBot = self._orig
        self.tmp.cleanup()

    def send(self, **kw):
        kw.setdefault("sleep_func", lambda s: None)
        kw.setdefault("randint", lambda a, b: 0)
        return workflow.send(self.cfg, self.run, self.msg, **kw)

    def test_send_requires_test_stage(self):
        with self.assertRaises(SystemExit):
            self.send()  # 无 test 记录、非 auto、非 skip_test
        self.assertEqual(self.bot.sent, [])

    def test_send_allowed_with_test_stage(self):
        self.run.mark_stage("test", mid=1)
        code = self.send()
        self.assertEqual(code, 0)
        self.assertEqual(self.bot.sent, [1, 2, 3])

    def test_send_all_then_resume_skips_ok(self):
        self.assertEqual(self.send(auto=True), 0)
        self.assertEqual(self.bot.sent, [1, 2, 3])
        # 再次发送：全部已成功，一个都不重发
        self.assertEqual(self.send(auto=True), 0)
        self.assertEqual(self.bot.sent, [1, 2, 3])

    def test_circuit_breaker(self):
        self.bot.fail_uids = {1, 2}
        code = self.send(auto=True)
        self.assertEqual(code, 1)
        self.assertEqual(self.bot.sent, [1, 2])       # 连续 2 失败熔断，C 未尝试
        self.assertEqual(len(self.run.load_results()), 2)
        self.assertEqual(len(self.run.pending_targets()), 3)  # 失败项允许续跑重试

    def test_resume_after_partial_success(self):
        self.bot.fail_uids = {2, 3}
        self.assertEqual(self.send(auto=True), 1)     # A 成功，B/C 失败熔断
        self.bot.fail_uids = set()
        self.assertEqual(self.send(auto=True), 0)     # 续跑只发 B/C
        self.assertEqual(self.bot.sent, [1, 2, 3, 2, 3])
        self.assertEqual(self.run.sent_ok_uids(), {1, 2, 3})

    def test_message_mismatch_rejected(self):
        with self.assertRaises(SystemExit):
            workflow.send(self.cfg, self.run, "被换掉的消息", auto=True)
        self.assertEqual(self.bot.sent, [])


class TestResolveMessage(unittest.TestCase):
    def test_priority(self):
        cfg = {"message": "来自配置"}
        self.assertEqual(workflow.resolve_message(cfg, "来自参数"), "来自参数")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "m.txt"
            f.write_text("来自文件", encoding="utf-8")
            self.assertEqual(workflow.resolve_message(cfg, None, str(f)), "来自文件")
        self.assertEqual(workflow.resolve_message(cfg), "来自配置")


if __name__ == "__main__":
    unittest.main()
