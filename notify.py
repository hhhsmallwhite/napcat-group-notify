#!/usr/bin/env python3
"""QQ 群成员定向私聊通知 —— 工作流统一入口。

一键全流程（含人工安全闸门）：
    python notify.py run                 # 消息取自 message.txt
    python notify.py run -m "通知文本"    # 或直接命令行传入

分阶段执行：
    python notify.py doctor              # 环境自检（不发消息）
    python notify.py match               # 名单匹配诊断（--list-groups 列群）
    python notify.py plan                # 生成发送清单，创建 run 目录
    python notify.py test                # 向测试号发 1 条
    python notify.py send                # 正式发送（断点续跑，已成功自动跳过）
    python notify.py report              # 生成当次报告
    python notify.py resume              # 从最近 run 继续（--run-dir 指定其他）

安全说明：
  * run 默认两处人工确认；--auto 跳过全部确认并记入报告
  * --skip-test 跳过主号测试，同样记入报告
  * plan 冻结消息哈希，之后改消息必须重新 plan
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))

from config import load_config  # noqa: E402
import workflow  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="notify", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="配置文件路径（默认仓库根目录 config.json）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="环境自检（不发消息）")

    p = sub.add_parser("match", help="名单匹配诊断")
    p.add_argument("--list-groups", action="store_true", help="列出账号所在全部群")

    def add_message(p):
        p.add_argument("-m", "--message", help="消息文本（纯文字）")
        p.add_argument("--message-file", help="消息文本文件路径")

    def add_send_opts(p):
        p.add_argument("--auto", action="store_true", help="跳过人工确认（记入报告）")
        p.add_argument("--skip-test", action="store_true", help="跳过主号测试（记入报告）")
        p.add_argument("--min-gap", type=int, help="最小发送间隔秒数")
        p.add_argument("--max-gap", type=int, help="最大发送间隔秒数")

    def add_run_dir(p):
        p.add_argument("--run-dir", help="指定既有 run 目录（默认最新）")

    p = sub.add_parser("plan", help="生成发送清单并创建 run 目录")
    add_message(p)

    p = sub.add_parser("test", help="向测试号发送 1 条验证通路")
    add_message(p)
    add_run_dir(p)

    p = sub.add_parser("send", help="正式发送（断点续跑）")
    add_message(p)
    add_send_opts(p)
    add_run_dir(p)

    p = sub.add_parser("run", help="一键全流程：doctor→plan→test→send→report")
    add_message(p)
    add_send_opts(p)

    p = sub.add_parser("resume", help="从既有 run 继续剩余阶段")
    add_message(p)
    add_send_opts(p)
    add_run_dir(p)

    p = sub.add_parser("report", help="生成当次报告")
    add_run_dir(p)

    return ap


def main() -> int:
    args = build_parser().parse_args()
    cfg = load_config(args.config)

    if args.cmd == "doctor":
        return workflow.doctor(cfg)
    if args.cmd == "match":
        return workflow.match(cfg, list_groups=args.list_groups)
    if args.cmd == "report":
        return workflow.report(cfg, workflow.get_run(cfg, args.run_dir))

    message = workflow.resolve_message(cfg, args.message, args.message_file)

    if args.cmd == "plan":
        workflow.plan(cfg, message)
        return 0
    if args.cmd == "test":
        return workflow.test(cfg, workflow.get_run(cfg, args.run_dir), message)
    if args.cmd == "send":
        return workflow.send(cfg, workflow.get_run(cfg, args.run_dir), message,
                             auto=args.auto, skip_test=args.skip_test,
                             min_gap=args.min_gap, max_gap=args.max_gap)
    if args.cmd == "run":
        return workflow.run_all(cfg, message, auto=args.auto, skip_test=args.skip_test,
                                min_gap=args.min_gap, max_gap=args.max_gap)
    if args.cmd == "resume":
        return workflow.resume(cfg, workflow.get_run(cfg, args.run_dir), message,
                               auto=args.auto, skip_test=args.skip_test,
                               min_gap=args.min_gap, max_gap=args.max_gap)
    return 2


if __name__ == "__main__":
    sys.exit(main())
