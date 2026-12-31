"""兼容入口（薄壳）：名单 ↔ 群成员匹配，逻辑已并入 workflow。

新用法（推荐）：
    python notify.py match
    python notify.py match --list-groups

旧用法仍可用：python scripts/match_names.py [--list-groups] [--config my.json]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from workflow import legacy_match_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(legacy_match_main(sys.argv[1:]))
