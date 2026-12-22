# -*- coding: utf-8 -*-
"""执行一个 .sql 文件（UTF-8 安全，幂等友好：已存在的对象跳过并提示）

用法：py -3 scripts/apply_sql.py db/migrate_v11_blocks.sql
"""
import sys
import pymysql

DSN = dict(host="127.0.0.1", user="root", password="123456", database="smap_v1", charset="utf8mb4")


def main(path):
    sql = open(path, encoding="utf-8").read()
    # 去掉整行注释后再按 ; 切分
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    body = "\n".join(lines)
    stmts = [s.strip() for s in body.split(";") if s.strip()]

    cn = pymysql.connect(**DSN, autocommit=True)
    cur = cn.cursor()
    for st in stmts:
        head = " ".join(st.split())[:70]
        try:
            cur.execute(st)
            print("OK  ", head)
        except Exception as exc:
            print("SKIP", head, "->", type(exc).__name__, exc)
    cn.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else r"db\migrate_v11_blocks.sql")
