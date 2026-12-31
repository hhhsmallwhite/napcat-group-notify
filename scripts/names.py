"""名单解析与群名片匹配 —— 纯逻辑模块，不访问网络，可离线单测。

规则（安全相关，改动需谨慎）：
  * 只认「名单 ∩ 群名片」精确匹配；模糊/撞名/疑似错字只提示，不进发送清单
  * 同一群名片对应多个 QQ（撞名）→ 不进清单，交人工裁决
  * 别名（同名不同字）仅当别名名出现在名单内才启用，防止误发名单外的人
  * 测试号（如用户主号）永远从发送清单排除，只作测试接收人
"""

from __future__ import annotations

from pathlib import Path


def read_names(path) -> list[str]:
    """一行一个姓名；忽略空行与 # 开头的注释行；容忍 UTF-8 BOM。"""
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"[!] 名单文件不存在: {p}")
    return [l.strip() for l in p.read_text(encoding="utf-8-sig").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def lev1(a: str, b: str) -> bool:
    """编辑距离是否 <= 1（提示疑似 OCR 错字用，只提示不自动发）。"""
    if abs(len(a) - len(b)) > 1:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= 1


def index_by_card(members: list[dict]) -> dict[str, list[dict]]:
    """群名片 → 成员列表（一名片可对应多人，撞名检测的依据）。"""
    by_card: dict[str, list[dict]] = {}
    for m in members:
        c = (m.get("card") or "").strip()
        if c:
            by_card.setdefault(c, []).append(m)
    return by_card


def match_names(names: list[str], members: list[dict],
                friends: set[int] | frozenset[int] = frozenset()) -> dict:
    """四档诊断：精确命中 / 名单未命中 / 群内多出 / 疑似 OCR 错字。"""
    by_card = index_by_card(members)
    ns = set(names)

    hit, seen = [], set()
    for n in names:
        for m in by_card.get(n, []):
            if m["user_id"] in seen:
                continue
            seen.add(m["user_id"])
            hit.append({"name": n, "user_id": m["user_id"], "card": m.get("card"),
                        "is_friend": m["user_id"] in friends})

    unmatched = [n for n in names if n not in by_card]
    extra = sorted(set(by_card) - ns)

    ocr_suspects = []
    for n in unmatched:
        for c in by_card:
            if c not in ns and c != n and lev1(n, c) and not (len(n) == 2 and len(c) == 2):
                ocr_suspects.append({"list_name": n, "group_card": c})

    return {
        "list_count": len(names),
        "group_member_count": len(members),
        "matched": hit,
        "unmatched": unmatched,
        "in_group_but_not_in_list": extra,
        "ocr_suspects": ocr_suspects,
    }


def build_targets(names: list[str], members: list[dict],
                  aliases=(), exclude_uids=()) -> list[dict]:
    """生成发送清单：精确命中（撞名跳过）+ 名单内别名，按 QQ 去重并排除测试号。"""
    by_card = index_by_card(members)
    exclude = {int(u) for u in exclude_uids}
    ns = set(names)

    out: list[dict] = []
    for n in names:
        ms = by_card.get(n) or []
        if len(ms) != 1:  # 0 = 未命中；>1 = 撞名，交人工裁决
            continue
        m = ms[0]
        if int(m["user_id"]) not in exclude:
            out.append({"name": n, "user_id": m["user_id"], "card": m.get("card")})

    have = {t["user_id"] for t in out}
    for item in aliases:
        # 别名名必须真的出现在名单里，否则可能是别的任务的残留别名
        if item.get("name") not in ns:
            continue
        uid = int(item["user_id"])
        if uid in have or uid in exclude:
            continue
        m = next((x for x in members if int(x["user_id"]) == uid), None)
        if m:
            out.append({"name": item["name"], "user_id": uid, "card": m.get("card")})

    seen: set[int] = set()
    uniq = []
    for t in out:
        if t["user_id"] in seen:
            continue
        seen.add(t["user_id"])
        uniq.append(t)
    uniq.sort(key=lambda x: x["user_id"])
    return uniq
