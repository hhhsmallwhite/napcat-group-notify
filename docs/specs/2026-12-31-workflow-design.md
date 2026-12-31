# 工作流架构设计（2026-12-31）

## 背景与问题

仓库原有 4 个独立脚本（match_names / send_messages / napcat_webui / qr_server），存在：

1. OneBot API 调用重复 2 份，匹配/清单逻辑重复 2 份且规则不一致（撞名处理、别名启用条件）
2. 清单 → 测试 → 发送 → 报告靠人肉串联，无状态：中断无法续跑，重跑可能重复发送
3. 报告需手写
4. 清单与消息之间没有绑定校验：看过清单后改消息文本，无任何拦截

## 目标

单一入口 `notify.py` + 阶段子命令 + 一键 `run`，每次任务独立 run 目录，
断点续跑、自动报告，人工安全闸门默认保留。

## 模块划分（沿用 scripts/ 平铺风格）

| 模块 | 职责 |
|---|---|
| `scripts/onebot.py` | OneBot 11 HTTP 客户端，唯一的 API 封装（call/login_info/groups/members/friends/send_private） |
| `scripts/names.py` | 纯逻辑：名单解析（# 注释）、lev1、四档匹配、build_targets（交集+别名+去重+排除测试号+撞名跳过） |
| `scripts/runstate.py` | Run 类：output/runs/<时间戳>/ 下 plan.json / results.json / state.json 读写、消息哈希校验、sent_ok_uids 断点去重 |
| `scripts/report.py` | 由 plan+results+state 生成 report.md（含 auto/skip_test 如实记录） |
| `scripts/workflow.py` | 阶段编排 doctor/match/plan/test/send/report/run/resume + 人工闸门 + 旧命令兼容入口 |
| `notify.py`（根目录） | argparse 子命令 CLI；--help 不依赖 config.json |

旧脚本 match_names.py / send_messages.py 收编为兼容薄壳，转发到 workflow，逻辑只留一份。
napcat_webui.py / qr_server.py / bspatch.py / apply_qq_update.py 不动。

## 数据流

```
names.txt + message.txt(--message) + config.json
   │  doctor：WebUI 在线 / 登录 uin 校验 / OneBot 可用 / 目标群可访问
   ▼
  match：四档诊断（模糊/撞名/疑似错字只提示，不进清单）
   ▼
   plan：创建 output/runs/<ts>/，写 plan.json（targets + 消息原文 + SHA256）
   ▼  【人工闸门 1：确认清单与消息原文】
   test：向 test_user_id 发 1 条，state 记录 mid
   ▼  【人工闸门 2：确认测试号已收到】
   send：校验 state.test 与消息哈希 → 逐条发送、逐条落盘 results.json
         已成功 uid 跳过（续跑）；随机间隔；连续失败熔断
   ▼
  report：生成 report.md
```

## 关键安全设计

- 消息来源优先级 `--message` > `--message-file` > `message.txt` > config.json 的 message（向后兼容）
- plan 存消息 SHA256；send/test 前校验，不一致则要求重新 plan（防「看完清单换消息」）
- `--auto` 才允许跳过人工确认；`--skip-test` 允许跳过测试；两者都写入 state 并体现在报告
- 撞名（同一名片多人）一律不进清单；别名仅当别名名出现在名单内才启用（防误发不在名单的人）
- 断点续跑只跳过 ok=true 的 uid；失败项续跑会重试，熔断后剩余项保持未发送
- output/（含 run 目录）整体 gitignore，真实姓名/QQ 号不进仓库

## 子命令

`doctor` / `match [--list-groups]` / `plan` / `test` / `send` / `report` / `run` / `resume`
公共参数 `--config`；消息类参数 `-m/--message`、`--message-file`；
发送类参数 `--auto`、`--skip-test`、`--min-gap`、`--max-gap`；
`--run-dir` 指定既有 run（默认最新）。

## 测试

tests/test_names.py、test_runstate.py、test_report.py：标准库 unittest，离线运行，
覆盖名单解析、四档匹配、撞名/别名/去重规则、run 状态读写、消息哈希校验、续跑去重、报告生成。
CI 增加 notify.py --help 与新测试执行。
