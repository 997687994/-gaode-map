# -*- coding: utf-8 -*-
"""v1.6 计算并写入综合排名分（school.rank_score / rank_reason）

用法：
  py -3 scripts\\build_rank_score.py            # 写库并打印分布
  py -3 scripts\\build_rank_score.py --dry-run  # 只算不写
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services import ranking  # noqa: E402


def main() -> int:
    dry = "--dry-run" in sys.argv
    res = ranking.compute("郑州") if dry else ranking.persist("郑州")
    items = res["items"]
    print(f"郑州小学 {len(items)} 所，2km 覆盖最大值 {res['max_cover']}｜"
          f"{'试算' if dry else '已写库'} {res.get('updated', len(items))} 所")
    print("\n前 12 名：")
    for e in items[:12]:
        print(f"  {e['rank']:>3}. {e['score']:>6.1f}  {e['level'] or '待核':<2} "
              f"{e['district']:<5} {e['short_name'][:22]}")
    print("\n后 5 名：")
    for e in items[-5:]:
        print(f"  {e['rank']:>3}. {e['score']:>6.1f}  {e['level'] or '待核':<2} "
              f"{e['district']:<5} {e['short_name'][:22]}")
    dist = {}
    for e in items:
        dist[e["level"] or "none"] = dist.get(e["level"] or "none", 0) + 1
    print("\n等级分布：", dist)
    if items:
        print("示例分数构成：", items[0]["name"])
        for p in items[0]["parts"]:
            print(f"  {p['label']}：{p['score']}/{p['max']}  {p['basis']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
