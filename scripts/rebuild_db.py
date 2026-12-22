# -*- coding: utf-8 -*-
r"""
一键重建数据层：
    1) 用 db\schema.sql 重建库（11 张表，DROP + CREATE）
    2) 跑 seed\seed_data.py --reset 灌种子
    3) 跑 scripts\verify_db.py 自查

用法：
    py -3 scripts\rebuild_db.py

注意：会清空 smap_v1 全部数据（含已回填坐标）。只想更新种子、保留坐标时，直接跑
    py -3 seed\seed_data.py      （幂等 upsert，不覆盖坐标）
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "db", "schema.sql")
SEED = os.path.join(ROOT, "seed", "seed_data.py")
VERIFY = os.path.join(ROOT, "scripts", "verify_db.py")

MYSQL_CANDIDATES = [
    r"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe",
    r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe",
]
MYSQL_USER = "root"
MYSQL_PWD = "123456"


def find_mysql():
    for p in MYSQL_CANDIDATES:
        if os.path.isfile(p):
            return p
    for d in os.environ.get("PATH", "").split(os.pathsep):
        exe = os.path.join(d.strip(), "mysql.exe")
        if os.path.isfile(exe):
            return exe
    return None


def main():
    exe = find_mysql()
    if not exe:
        print("[FAIL] 找不到 mysql.exe。请确认 MySQL 8.x 客户端已安装，或改本脚本 MYSQL_CANDIDATES。")
        return 2

    with open(SCHEMA, "r", encoding="utf-8") as f:
        sql = f.read()

    print("[1/3] 执行 db\\schema.sql ...")
    proc = subprocess.run(
        [exe, "-u" + MYSQL_USER, "-p" + MYSQL_PWD, "--default-character-set=utf8mb4"],
        input=sql.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    err = proc.stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        print("[FAIL] schema 执行失败：\n" + err)
        return proc.returncode
    for line in err.splitlines():
        if "password on the command line" not in line:
            print("  " + line)

    print("[2/3] 灌种子 seed\\seed_data.py --reset ...")
    rc = subprocess.call([sys.executable, SEED, "--reset"])
    if rc != 0:
        print("[FAIL] seed 执行失败")
        return rc

    print("[3/3] 自查 scripts\\verify_db.py ...")
    rc = subprocess.call([sys.executable, VERIFY])
    return rc


if __name__ == "__main__":
    sys.exit(main())
