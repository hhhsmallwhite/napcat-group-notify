"""由 run 目录的 plan/results/state 自动生成发送报告（替代手写报告）。"""

from __future__ import annotations

from pathlib import Path

from runstate import Run, now_iso


def generate_report(run: Run) -> Path:
    plan = run.require_plan()
    results = run.load_results()
    state = run.load_state()
    stages = state.get("stages", {})
    send_info = stages.get("send", {})

    final = run.final_results()
    ok = [r for r in final if r.get("ok")]
    fail = [r for r in final if not r.get("ok")]
    attempted = {r["user_id"] for r in final}
    pending = [t for t in plan.get("targets", []) if t["user_id"] not in attempted]

    L = [
        f"# 通知发送报告 · run {state.get('run_id', run.dir.name)}",
        "",
        f"- 生成时间：{now_iso()}",
        f"- 目标群：`{plan.get('group_id')}`",
        f"- 消息内容：`{plan.get('message', '')}`",
        f"- 计划发送：{len(plan.get('targets', []))} 人",
        f"- 创建时间：{state.get('created_at', '-')}",
        f"- 执行方式：{'auto（跳过人工确认）' if send_info.get('auto') else '人工确认'}；"
        f"{'跳过主号测试' if send_info.get('skip_test') else '经主号测试'}",
    ]

    test_info = stages.get("test")
    if test_info:
        L.append(f"- 主号测试：{test_info.get('at', '-')}，message_id={test_info.get('mid')}")

    L += [
        "",
        f"**结果：成功 {len(ok)} / 失败 {len(fail)} / 未发送 {len(pending)}**",
        "",
        f"- 发送尝试：{len(results)} 条记录（含续跑重试；下表为每人最终状态）",
        "",
        "## 逐条记录（按每人最终状态）",
        "",
        "| # | 姓名 | QQ号 | 结果 |",
        "|---|---|---|---|",
    ]
    for i, r in enumerate(final, 1):
        mark = f"成功（message_id {r.get('mid')}）" if r.get("ok") else f"失败：{r.get('err', '')[:80]}"
        L.append(f"| {i} | {r.get('name')} | {r.get('user_id')} | {mark} |")

    if pending:
        L += ["", "## 未发送（熔断剩余或尚未轮到）", ""]
        for t in pending:
            L.append(f"- {t['name']}（{t['user_id']}）")

    L += [
        "",
        "## 说明",
        "",
        "- 方式：群临时会话（send_msg + message_type=private + group_id），纯文字",
        "- 断点续跑：本 run 内已成功人员自动跳过，重复执行 send 不会重发",
        f"- 运行目录：`{run.dir}`",
        "",
    ]

    run.report_path.write_text("\n".join(L), encoding="utf-8")
    run.mark_stage("report", path=str(run.report_path))
    return run.report_path
