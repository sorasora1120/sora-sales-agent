"""SQLite のデータベース（PC の中のファイル1つ。再起動しても消えない）。

場所は環境変数 SALES_AGENT_DATA（なければ リポジトリ/data）。
表：contacts（お店）・interactions（やり取り）・drafts（AIの下書き）・tasks・sources（出典）・activity_log（操作ログ、追記のみ）。
"""
import os
import sqlite3
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("SALES_AGENT_DATA") or os.path.join(ROOT, "data")

# 段階（Follow-up Manager の7つ＋最初）。断られた・連絡停止は do_not_contact
STATUSES = ["new", "contacted", "replied", "conversing", "interested", "info_wait",
            "sample", "negotiating", "won", "lost", "paused", "do_not_contact"]
STATUS_JA = {"new": "まだ", "contacted": "返信待ち", "replied": "返事あり", "conversing": "会話中",
             "interested": "Web興味", "info_wait": "情報待ち", "sample": "見本確認待ち",
             "negotiating": "商談中", "won": "受注", "lost": "失注", "paused": "やめた",
             "do_not_contact": "連絡停止"}
CHANNELS = ["facebook", "instagram", "email", "sms", "in_person", "phone", "other"]

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,             -- fb.html と同じ「名前@緯度,経度」。重複チェックに使う
  name TEXT NOT NULL,
  category TEXT, group_name TEXT,
  address TEXT, town TEXT, country TEXT DEFAULT 'CA',
  lat REAL, lon REAL,
  phone TEXT, facebook TEXT, instagram TEXT, website TEXT, email TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  priority INTEGER DEFAULT 0,
  do_not_contact INTEGER NOT NULL DEFAULT 0,
  flags TEXT DEFAULT '',                -- fb.html のフラグ（A/B など）を JSON で
  notes TEXT DEFAULT '',
  source TEXT, source_checked_at TEXT,  -- どこから来たデータか・いつ確かめたか
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS interactions (
  id INTEGER PRIMARY KEY,
  contact_id INTEGER NOT NULL REFERENCES contacts(id),
  channel TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('out','in','note')),
  body TEXT NOT NULL DEFAULT '',
  is_auto INTEGER NOT NULL DEFAULT 0,   -- 相手の自動返信
  occurred_at TEXT NOT NULL,
  source TEXT NOT NULL,                 -- fb_app / fb_export / manual / gmail
  created_at TEXT NOT NULL,
  UNIQUE (contact_id, channel, direction, occurred_at, body)
);
CREATE TABLE IF NOT EXISTS drafts (
  id INTEGER PRIMARY KEY,
  contact_id INTEGER NOT NULL REFERENCES contacts(id),
  kind TEXT NOT NULL,                   -- first / reply
  variant INTEGER NOT NULL,
  body TEXT NOT NULL,
  why TEXT DEFAULT '',
  model TEXT NOT NULL,                  -- claude / template
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','copied','used','discarded')),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY,
  contact_id INTEGER REFERENCES contacts(id),
  title TEXT NOT NULL, due TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY,
  contact_id INTEGER REFERENCES contacts(id),
  url TEXT, note TEXT, checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity_log (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT DEFAULT ''
);
CREATE TRIGGER IF NOT EXISTS activity_log_no_update BEFORE UPDATE ON activity_log
BEGIN SELECT RAISE(ABORT, 'activity_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS activity_log_no_delete BEFORE DELETE ON activity_log
BEGIN SELECT RAISE(ABORT, 'activity_log is append-only'); END;
CREATE INDEX IF NOT EXISTS idx_inter_contact ON interactions(contact_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_contacts_status ON contacts(status);
"""


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def db_path():
    return os.path.join(DATA_DIR, "sales.db")


def connect(path=None):
    path = path or db_path()
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL" if path != ":memory:" else "PRAGMA journal_mode = MEMORY")
    con.executescript(SCHEMA)
    return con


def log(con, action, detail="", actor="sora"):
    con.execute("INSERT INTO activity_log(at, actor, action, detail) VALUES (?,?,?,?)", (now(), actor, action, detail))
