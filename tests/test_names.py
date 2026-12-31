"""names.py 离线单测：名单解析、四档匹配、发送清单规则。直接 python 运行。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from names import build_targets, lev1, match_names, read_names  # noqa: E402


def member(uid, card):
    return {"user_id": uid, "card": card}


class TestReadNames(unittest.TestCase):
    def test_comments_blank_and_bom(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "names.txt"
            p.write_text("\ufeff# 注释\n\n张三\n  李四  \n# 王五\n赵六\n", encoding="utf-8")
            self.assertEqual(read_names(p), ["张三", "李四", "赵六"])

    def test_missing_file(self):
        with self.assertRaises(SystemExit):
            read_names("不存在的名单文件.txt")


class TestLev1(unittest.TestCase):
    def test_basic(self):
        self.assertTrue(lev1("张浩锋", "张浩帅"))
        self.assertTrue(lev1("张三", "张三"))
        self.assertTrue(lev1("张三", "张三丰"))
        self.assertFalse(lev1("张三", "张四五六"))
        self.assertFalse(lev1("张三", "王五"))


class TestMatchNames(unittest.TestCase):
    def setUp(self):
        self.members = [
            member(1, "张三"), member(2, "李四"),
            member(3, "王鑫"), member(4, "王鑫"),  # 撞名
            member(5, "张浩帅"), member(6, ""),
        ]
        self.names = ["张三", "李四", "王鑫", "张浩锋", "不存在的"]

    def test_four_buckets(self):
        r = match_names(self.names, self.members, friends={1})
        self.assertEqual({h["name"] for h in r["matched"]}, {"张三", "李四", "王鑫"})
        self.assertEqual(r["list_count"], 5)
        self.assertEqual(r["group_member_count"], 6)
        self.assertIn("张浩锋", r["unmatched"])
        self.assertIn("不存在的", r["unmatched"])
        self.assertIn("张浩帅", r["in_group_but_not_in_list"])
        suspects = {(s["list_name"], s["group_card"]) for s in r["ocr_suspects"]}
        self.assertIn(("张浩锋", "张浩帅"), suspects)

    def test_friend_flag(self):
        r = match_names(["张三"], self.members, friends={1})
        self.assertTrue(r["matched"][0]["is_friend"])


class TestBuildTargets(unittest.TestCase):
    def setUp(self):
        self.members = [
            member(1, "张三"), member(2, "李四"),
            member(3, "王鑫"), member(4, "王鑫"),      # 撞名 → 跳过
            member(5, "张浩帅"),                        # 别名候选
            member(100, "主号"),                        # 测试号 → 排除
            member(7, "外人"),                          # 别名名不在名单 → 不启用
        ]
        self.names = ["张三", "李四", "王鑫", "张浩锋", "主号"]

    def test_exact_and_collision_and_exclude(self):
        targets = build_targets(self.names, self.members, exclude_uids={100})
        self.assertEqual([t["user_id"] for t in targets], [1, 2])

    def test_alias_only_when_name_in_list(self):
        aliases = [{"name": "张浩锋", "user_id": 5}, {"name": "外人", "user_id": 7}]
        targets = build_targets(self.names, self.members, aliases, exclude_uids={100})
        uids = [t["user_id"] for t in targets]
        self.assertIn(5, uids)       # 名单内别名生效
        self.assertNotIn(7, uids)    # 名单外别名忽略
        self.assertNotIn(100, uids)  # 测试号永不进清单

    def test_dedup_and_sorted(self):
        names = ["张三", "张三", "李四"]
        targets = build_targets(names, self.members)
        self.assertEqual([t["user_id"] for t in targets], [1, 2])

    def test_alias_dedup_with_exact_hit(self):
        # 别名指向已被精确命中的 uid 时不重复
        aliases = [{"name": "张三", "user_id": 1}]
        targets = build_targets(["张三"], self.members, aliases)
        self.assertEqual([t["user_id"] for t in targets], [1])


if __name__ == "__main__":
    unittest.main()
