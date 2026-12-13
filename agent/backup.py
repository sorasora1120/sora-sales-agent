"""バックアップ：sales.db を data/backups/ に日付つきでコピーする（30個まで残す）。
環境変数 SALES_AGENT_BACKUP2 にフォルダ（例：Google ドライブのフォルダ）を入れると、そこにもコピーする。

  python -m agent.backup            バックアップを作る
  python -m agent.backup restore <ファイル>   そのバックアップに戻す（今の DB も先にバックアップする）
"""
import glob
import os
import shutil
import sqlite3
import sys
from datetime import datetime

from . import db

KEEP = 30


def make(path=None, tag=""):
    src = path or db.db_path()
    out_dir = os.path.join(os.path.dirname(src), "backups")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f"sales-{datetime.now():%Y%m%d-%H%M%S}{tag}.db")
    a, b = sqlite3.connect(src), sqlite3.connect(dst)
    with b:
        a.backup(b)   # 使っている最中でも安全にコピーできる
    a.close(); b.close()
    extra = os.environ.get("SALES_AGENT_BACKUP2")
    if extra:
        os.makedirs(extra, exist_ok=True)
        shutil.copy2(dst, extra)
    old = sorted(glob.glob(os.path.join(out_dir, "sales-*.db")))[:-KEEP]
    for f in old:
        os.remove(f)
    con = db.connect(src); db.log(con, "backup", os.path.basename(dst), actor="system"); con.commit(); con.close()
    return dst


def restore(file, path=None):
    dst = path or db.db_path()
    make(dst, "-before-restore")
    a, b = sqlite3.connect(file), sqlite3.connect(dst)
    with b:
        a.backup(b)
    a.close(); b.close()
    con = db.connect(dst); db.log(con, "restore", os.path.basename(file), actor="sora"); con.commit(); con.close()


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "restore":
        restore(sys.argv[2]); print("restored")
    else:
        print(make())
