"""兼容入口（薄壳）：按名单发送群临时会话，逻辑已并入 workflow。

新用法（推荐，含人工闸门、断点续跑、自动报告）：
    python notify.py run -m "通知文本"

旧用法仍可用：
    python scripts/send_messages.py --list     # 只显示清单（等价 notify.py plan 的打印）
    python scripts/send_messages.py --test     # 向 test_user_id 发 1 条
    python scripts/send_messages.py --go       # 直接发送（auto + skip_test，与旧行为一致）
    可选参数：--config my.json --min-gap 25 --max-gap 45

安全语义：对非好友私聊必须 send_msg + message_type=private + group_id；
纯文字、随机间隔、连续失败熔断、逐条落盘，均保留在 workflow.send 中。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from workflow import legacy_send_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(legacy_send_main(sys.argv[1:]))
