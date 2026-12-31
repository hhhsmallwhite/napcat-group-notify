"""report.py 离线单测：报告内容、auto/skip_test 如实记录。直接 python 运行。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from report import generate_report  # noqa: E402
from runstate import Run, message_hash, now_iso  # noqa: E402


class TestGenerateReport(unittest.TestCase):
    def test_report_content(self):
        with tempfile.TemporaryDirectory() as d:
            run = Run.create(Path(d))
            msg = "请提交材料"
            run.save_plan({
                "group_id": 123, "message": msg,
                "message_sha256": message_hash(msg), "created_at": now_iso(),
                "targets": [
                    {"name": "张三", "user_id": 1, "card": "张三"},
                    {"name": "李四", "user_id": 2, "card": "李四"},
                    {"name": "王五", "user_id": 3, "card": "王五"},
                ],
            })
            run.save_results([
                {"name": "张三", "user_id": 1, "ok": True, "mid": 11, "ts": "10:00:00"},
                {"name": "李四", "user_id": 2, "ok": False, "err": "风控限制", "ts": "10:00:30"},
            ])
            run.mark_stage("test", mid=99)
            run.mark_stage("send", auto=True, skip_test=False)

            path = generate_report(run)
            text = path.read_text(encoding="utf-8")

            self.assertIn("成功 1 / 失败 1 / 未发送 1", text)
            self.assertIn("请提交材料", text)
            self.assertIn("auto（跳过人工确认）", text)
            self.assertIn("message_id=99", text)
            self.assertIn("message_id 11", text)
            self.assertIn("风控限制", text)
            self.assertIn("王五", text)  # 未发送名单
            self.assertIn("stages", run.load_state())
            self.assertIn("report", run.load_state()["stages"])

    def test_manual_mode_wording(self):
        with tempfile.TemporaryDirectory() as d:
            run = Run.create(Path(d))
            msg = "m"
            run.save_plan({
                "group_id": 1, "message": msg,
                "message_sha256": message_hash(msg), "created_at": now_iso(),
                "targets": [{"name": "张三", "user_id": 1, "card": "张三"}],
            })
            run.mark_stage("send", auto=False, skip_test=True)
            text = generate_report(run).read_text(encoding="utf-8")
            self.assertIn("人工确认", text)
            self.assertIn("跳过主号测试", text)


if __name__ == "__main__":
    unittest.main()
