"""工作流阶段编排：doctor / match / plan / test / send / report / run / resume。

安全闸门（默认开启，--auto 才跳过）：
  1. run 在 plan 后暂停，人工确认清单与消息原文
  2. test 后暂停，人工确认测试号已收到，才进入正式发送
send 的前置校验：plan 存在、消息哈希一致、非 auto/skip_test 时必须有 test 记录。
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

from config import ROOT, load_config
from names import build_targets, match_names, read_names
from napcat_webui import NapCatWebUI
from onebot import OneBot, OneBotError
from report import generate_report
from runstate import Run, message_hash, now_iso

DEFAULT_MIN_GAP = 20
DEFAULT_MAX_GAP = 40
DEFAULT_MAX_FAIL = 3


# ------------------------------------------------------------------ 工具

def runs_root(cfg: dict) -> Path:
    return ROOT / "output" / "runs"


def resolve_message(cfg: dict, message: str | None = None,
                    message_file: str | None = None) -> str:
    """--message > --message-file > message.txt > config.json 的 message（兼容旧配置）。"""
    if message:
        return message
    if message_file:
        return Path(message_file).read_text(encoding="utf-8").strip()
    mf = ROOT / "message.txt"
    if mf.exists():
        text = mf.read_text(encoding="utf-8").strip()
        if text:
            return text
    if cfg.get("message"):
        return cfg["message"]
    raise SystemExit("[!] 未提供消息文本：用 --message 传入，或在仓库根目录写 message.txt")


def names_path(cfg: dict) -> Path:
    return ROOT / cfg.get("names_file", "names.txt")


def get_run(cfg: dict, run_dir: str | None = None) -> Run:
    return Run(run_dir) if run_dir else Run.latest(runs_root(cfg))


def confirm(prompt: str):
    answer = input(prompt).strip().lower()
    if answer not in ("y", "yes"):
        raise SystemExit("[i] 已取消，未发送任何正式消息。")


def print_plan(targets: list[dict], message: str, cfg: dict):
    print(f"\n===== 待发送清单：{len(targets)} 人 | 群 {cfg['group_id']} =====")
    print(f"消息内容：{message}\n")
    for i, t in enumerate(targets, 1):
        print("%2d  %-10s QQ=%s" % (i, t["name"], t["user_id"]))


# ------------------------------------------------------------------ 阶段

def doctor(cfg: dict) -> int:
    """环境自检：全绿返回 0，否则 1。不发任何消息。"""
    checks: list[tuple[str, bool, str]] = []

    try:
        ui = NapCatWebUI(cfg["napcat_shell"])
        st = ui.check_login_status()
        checks.append(("NapCat WebUI 连接", True, ui.base))
        online = bool(st.get("isLogin") and st.get("coreReady"))
        checks.append(("NapCat 登录状态", online,
                       f"phase={st.get('loginPhase')} isLogin={st.get('isLogin')}"))
        if cfg.get("bot_uin"):
            info = ui.login_info()
            uin = str(info.get("uin") or info.get("user_id") or "")
            checks.append(("登录账号校验", uin == str(cfg["bot_uin"]),
                           f"当前 uin={uin or '(空)'} 期望={cfg['bot_uin']}"))
    except Exception as e:  # noqa: BLE001
        checks.append(("NapCat WebUI 连接", False, str(e)[:120]))

    try:
        bot = OneBot(cfg["ob11_http"])
        login = bot.login_info()
        checks.append(("OneBot HTTP 连接", True, f"user_id={login.get('user_id')}"))
        if cfg.get("bot_uin"):
            checks.append(("OneBot 账号校验",
                           str(login.get("user_id")) == str(cfg["bot_uin"]),
                           f"当前={login.get('user_id')} 期望={cfg['bot_uin']}"))
        groups = bot.groups()
        in_group = any(int(g["group_id"]) == int(cfg["group_id"]) for g in groups)
        checks.append(("目标群可访问", in_group, f"group_id={cfg['group_id']}，共 {len(groups)} 个群"))
    except Exception as e:  # noqa: BLE001
        checks.append(("OneBot HTTP 连接", False, str(e)[:120]))

    print("===== doctor 环境自检 =====")
    for name, ok, detail in checks:
        print(f"  [{'OK' if ok else 'FAIL'}] {name}：{detail}")
    all_ok = all(c[1] for c in checks)
    print(">>> 全部通过" if all_ok else ">>> 存在失败项，请先修复再发送")
    return 0 if all_ok else 1


def match(cfg: dict, list_groups: bool = False) -> int:
    bot = OneBot(cfg["ob11_http"])
    if list_groups:
        groups = bot.groups()
        print(f"账号共在 {len(groups)} 个群：\n")
        for g in sorted(groups, key=lambda x: x["group_id"]):
            print(f"  {g['group_id']:<12} {g['group_name']}")
        return 0

    names = read_names(names_path(cfg))
    if not names:
        print("[!] 名单为空：请在 names.txt 逐行填写姓名（# 开头为注释行）")
        return 2
    members = bot.members(cfg["group_id"])
    try:
        friends = {f["user_id"] for f in bot.friends()}
    except OneBotError:
        friends = set()

    result = match_names(names, members, friends)
    out = ROOT / "output" / "match_result.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    hit = result["matched"]
    print(f"名单 {len(names)} 人 | 群 {len(members)} 人 | 精确命中 {len(hit)} 人\n")
    print("=== 命中（可进发送清单；撞名不会自动进）===")
    for i, h in enumerate(hit, 1):
        print("%2d  %-10s QQ=%-12s 群名片=%s%s"
              % (i, h["name"], h["user_id"], h.get("card"), "  [好友]" if h["is_friend"] else ""))
    if result["unmatched"]:
        print(f"\n=== 名单未命中 {len(result['unmatched'])} 人 ===")
        print("  " + "、".join(result["unmatched"]))
    if result["ocr_suspects"]:
        print("\n=== 疑似 OCR 错字（人工核对后，确认是同一人再写进 config 的 alias）===")
        for s in result["ocr_suspects"]:
            print(f"  名单「{s['list_name']}」 ≈ 群名片「{s['group_card']}」")
    if result["in_group_but_not_in_list"]:
        print(f"\n=== 群内但不在名单 {len(result['in_group_but_not_in_list'])} 人 ===")
        print("  " + "、".join(result["in_group_but_not_in_list"]))
    print(f"\n[i] 结果已写入 {out}")
    print("[i] 未命中/疑似错字/群内多出/撞名 都需人工裁决，不会自动扩大发送范围。")
    return 0


def plan(cfg: dict, message: str) -> Run:
    names = read_names(names_path(cfg))
    if not names:
        raise SystemExit("[!] 名单为空：请在 names.txt 逐行填写姓名（# 开头为注释行）")
    bot = OneBot(cfg["ob11_http"])
    members = bot.members(cfg["group_id"])
    targets = build_targets(names, members, cfg.get("alias", []),
                            exclude_uids={cfg["test_user_id"]})
    if not targets:
        raise SystemExit("[!] 清单为空：名单与群名片没有可发送的交集（撞名/未命中需人工处理）")

    run = Run.create(runs_root(cfg))
    run.save_plan({
        "group_id": cfg["group_id"],
        "message": message,
        "message_sha256": message_hash(message),
        "created_at": now_iso(),
        "targets": targets,
    })
    run.mark_stage("plan", count=len(targets))
    print_plan(targets, message, cfg)
    print(f"\n[i] run 目录：{run.dir}")
    return run


def test(cfg: dict, run: Run, message: str) -> int:
    run.verify_message(message)
    print(f"[test] 向 test_user_id={cfg['test_user_id']} 发送 1 条，验证群临时会话通路…")
    try:
        r = OneBot(cfg["ob11_http"]).send_private(cfg["test_user_id"], cfg["group_id"], message)
    except Exception as e:  # noqa: BLE001
        print(f"[test] 失败：{e}")
        print("       「群临时会话」通路不通（检查账号是否在群内、群是否开放临时会话）。")
        return 1
    run.mark_stage("test", mid=r.get("message_id"))
    print(f"[test] 成功！message_id = {r.get('message_id')}")
    return 0


def send(cfg: dict, run: Run, message: str, auto: bool = False, skip_test: bool = False,
         min_gap: int | None = None, max_gap: int | None = None,
         sleep_func=time.sleep, randint=random.randint) -> int:
    plan_data = run.verify_message(message)
    state = run.load_state()
    if not auto and not skip_test and "test" not in state.get("stages", {}):
        raise SystemExit("[!] 尚未通过主号测试：先 notify.py test 并确认收到，"
                         "或显式 --skip-test（会记入报告）。")

    min_gap = min_gap if min_gap is not None else cfg.get("min_gap_sec", DEFAULT_MIN_GAP)
    max_gap = max_gap if max_gap is not None else cfg.get("max_gap_sec", DEFAULT_MAX_GAP)
    max_fail = cfg.get("max_consecutive_fail", DEFAULT_MAX_FAIL)

    targets = run.pending_targets()
    results = run.load_results()
    if not targets:
        print("[i] 没有待发送对象：清单内人员全部已成功（断点续跑不会重发）。")
    else:
        print(f"\n[i] 开始发送 {len(targets)} 人（已成功 {len(run.sent_ok_uids())} 人自动跳过）")
        print(f"[i] 间隔 {min_gap}~{max_gap} 秒随机；连续失败 {max_fail} 次即停")
        bot = OneBot(cfg["ob11_http"])
        consec = 0
        for i, t in enumerate(targets, 1):
            ts = time.strftime("%H:%M:%S")
            try:
                r = bot.send_private(t["user_id"], cfg["group_id"], message)
                results.append({"name": t["name"], "user_id": t["user_id"], "ok": True,
                                "mid": r.get("message_id"), "ts": ts})
                consec = 0
                print(f"{ts}  [{i}/{len(targets)}] OK   {t['name']} ({t['user_id']})")
            except Exception as e:  # noqa: BLE001
                results.append({"name": t["name"], "user_id": t["user_id"], "ok": False,
                                "err": str(e)[:200], "ts": ts})
                consec += 1
                print(f"{ts}  [{i}/{len(targets)}] FAIL {t['name']} ({t['user_id']}) -> {str(e)[:120]}")
            run.save_results(results)
            if consec >= max_fail:
                print(f"\n[!] 连续 {consec} 条失败，熔断停止。剩余 {len(targets) - i} 人未发送。")
                break
            if i < len(targets):
                gap = randint(min_gap, max_gap)
                print(f"      等 {gap} 秒…")
                sleep_func(gap)

    run.mark_stage("send", auto=auto, skip_test=skip_test)
    final = run.final_results()
    ok = sum(1 for r in final if r.get("ok"))
    fail = len(final) - ok
    print(f"\n[i] 完成：成功 {ok} / 失败 {fail}（按每人最终状态）"
          f" / 计划 {len(plan_data.get('targets', []))} 人"
          f" / 历史尝试 {len(results)} 条记录")
    return 1 if fail else 0


def report(cfg: dict, run: Run) -> int:
    path = generate_report(run)
    print(f"[i] 报告已生成：{path}")
    return 0


def run_all(cfg: dict, message: str, auto: bool = False, skip_test: bool = False,
            min_gap: int | None = None, max_gap: int | None = None) -> int:
    if doctor(cfg) != 0:
        raise SystemExit("[!] doctor 未通过，终止。修复后再试。")
    run = plan(cfg, message)
    if not auto:
        confirm("\n>>> 【闸门 1】清单与消息如上，确认无误并发送主号测试？输入 yes 继续: ")
    if not skip_test:
        if test(cfg, run, message) != 0:
            raise SystemExit("[!] 主号测试失败，终止。")
        if not auto:
            confirm(">>> 【闸门 2】请确认测试号已收到消息，输入 yes 开始正式发送: ")
    code = send(cfg, run, message, auto=auto, skip_test=skip_test,
                min_gap=min_gap, max_gap=max_gap)
    report(cfg, run)
    return code


def resume(cfg: dict, run: Run, message: str, auto: bool = False, skip_test: bool = False,
           min_gap: int | None = None, max_gap: int | None = None) -> int:
    print(f"[i] 续跑 run：{run.dir}")
    run.verify_message(message)
    state = run.load_state()
    tested = "test" in state.get("stages", {})
    if not tested and not skip_test:
        if test(cfg, run, message) != 0:
            raise SystemExit("[!] 主号测试失败，终止。")
        if not auto:
            confirm(">>> 【闸门】请确认测试号已收到消息，输入 yes 继续正式发送: ")
    elif not auto and not skip_test:
        confirm(">>> 【闸门】即将续跑发送（已成功人员自动跳过），输入 yes 继续: ")
    code = send(cfg, run, message, auto=auto, skip_test=skip_test or not tested and skip_test,
                min_gap=min_gap, max_gap=max_gap)
    report(cfg, run)
    return code


# ------------------------------------------------------------------ 旧命令兼容

def legacy_match_main(argv: list[str]) -> int:
    """兼容旧 scripts/match_names.py 用法。新用法：notify.py match。"""
    print("[i] 兼容模式：建议使用根目录 notify.py match", file=sys.stderr)
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-groups", action="store_true")
    ap.add_argument("--config")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return match(cfg, list_groups=args.list_groups)


def legacy_send_main(argv: list[str]) -> int:
    """兼容旧 scripts/send_messages.py 用法（--list/--test/--go）。

    --go 映射为「必要时自动 plan + send(auto=True, skip_test=True)」，
    与旧行为一致（旧 --go 同样没有强制测试），但额外获得断点续跑与落盘能力。
    """
    print("[i] 兼容模式：建议使用根目录 notify.py run（含人工闸门与自动报告）", file=sys.stderr)
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--config")
    ap.add_argument("--min-gap", type=int)
    ap.add_argument("--max-gap", type=int)
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    message = resolve_message(cfg)
    min_gap = args.min_gap if args.min_gap is not None else cfg.get("min_gap_sec", DEFAULT_MIN_GAP)
    max_gap = args.max_gap if args.max_gap is not None else cfg.get("max_gap_sec", DEFAULT_MAX_GAP)

    if args.list:
        names = read_names(names_path(cfg))
        members = OneBot(cfg["ob11_http"]).members(cfg["group_id"])
        targets = build_targets(names, members, cfg.get("alias", []),
                                exclude_uids={cfg["test_user_id"]})
        print_plan(targets, message, cfg)
        print(f"\n间隔：{min_gap}~{max_gap} 秒随机")
        return 0

    if not (args.test or args.go):
        ap.print_help()
        return 2

    try:
        run = Run.latest(runs_root(cfg))
        run.verify_message(message)
    except SystemExit:
        run = plan(cfg, message)  # 没有 run 或消息已变：按旧行为直接生成新清单

    if args.test:
        return test(cfg, run, message)
    return send(cfg, run, message, auto=True, skip_test=True,
                min_gap=min_gap, max_gap=max_gap)
