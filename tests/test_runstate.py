"""runstate.py 离线单测：run 目录、消息哈希校验、断点续跑去重。直接 python 运行。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from runstate import Run, message_hash, now_iso  # noqa: E402


class TestRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run = Run.create(self.root)
        self.msg = "测试消息"
        self.run.save_plan({
            "group_id": 123,
            "message": self.msg,
            "message_sha256": message_hash(self.msg),
            "created_at": now_iso(),
            "targets": [
                {"name": "张三", "user_id": 1, "card": "张三"},
                {"name": "李四", "user_id": 2, "card": "李四"},
            ],
        })

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_and_latest(self):
        self.assertEqual(Run.latest(self.root).dir, self.run.dir)
        self.assertIn("run_id", self.run.load_state())
        second = Run.create(self.root)
        self.assertNotEqual(second.dir, self.run.dir)
        self.assertEqual(Run.latest(self.root).dir, second.dir)

    def test_latest_without_runs(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                Run.latest(Path(d) / "empty")

    def test_verify_message_ok_and_mismatch(self):
        self.assertEqual(self.run.verify_message(self.msg)["group_id"], 123)
        with self.assertRaises(SystemExit):
            self.run.verify_message("另一条消息")

    def test_require_plan_empty(self):
        empty = Run.create(self.root)
        with self.assertRaises(SystemExit):
            empty.require_plan()

    def test_pending_and_sent_ok(self):
        self.assertEqual(len(self.run.pending_targets()), 2)
        self.run.save_results([{"name": "张三", "user_id": 1, "ok": True, "mid": 11}])
        self.assertEqual(self.run.sent_ok_uids(), {1})
        self.assertEqual([t["user_id"] for t in self.run.pending_targets()], [2])

    def test_failed_items_stay_pending(self):
        self.run.save_results([{"name": "张三", "user_id": 1, "ok": False, "err": "x"}])
        self.assertEqual(self.run.sent_ok_uids(), set())
        self.assertEqual(len(self.run.pending_targets()), 2)

    def test_mark_stage(self):
        self.run.mark_stage("test", mid=42)
        st = self.run.load_state()
        self.assertEqual(st["stages"]["test"]["mid"], 42)
        self.assertIn("at", st["stages"]["test"])


if __name__ == "__main__":
    unittest.main()
