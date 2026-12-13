"""今あるデータを SQLite に取り込む（元のファイルは読むだけで、変えない）。何回やっても重複しない。

  python -m agent.importers shops  <dispatch-viewer/fb.html>          お店（fb.html に入っている587店）
  python -m agent.importers fbapp  <fb-backup-YYYY-MM-DD.json>         fb.html の「バックアップを書き出す」で出したファイル
  python -m agent.importers fbexport <facebook-....zip か展開したフォルダ>  Facebook の「個人情報をダウンロード」（メッセージ）
"""
import glob
import json
import os
import re
import sys
import tempfile
import unicodedata
import zipfile
from datetime import datetime

from . import db

# ---------- お店 ----------

def shop_key(x):
    # fb.html の keyOf と同じ（名前@緯度4桁,経度4桁）
    return f'{x["n"]}@{x["lat"]:.4f},{x["lon"]:.4f}'


def read_embedded(path, start="/*DATA*/", end="/*END*/"):
    with open(path, encoding="utf-8") as fh:
        s = fh.read()
    a = s.index(start) + len(start)
    return json.loads(s[a:s.index(end, a)])


def import_shops(con, fb_html_path):
    shops = read_embedded(fb_html_path)
    t = db.now()
    for x in shops:
        con.execute(
            """INSERT INTO contacts(key,name,category,group_name,address,town,country,lat,lon,phone,facebook,instagram,
                 source,source_checked_at,created_at,updated_at)
               VALUES (?,?,?,?,?,?,'CA',?,?,?,?,?,?,?,?,?)
               ON CONFLICT(key) DO UPDATE SET phone=COALESCE(NULLIF(excluded.phone,''),contacts.phone),
                 facebook=COALESCE(NULLIF(excluded.facebook,''),contacts.facebook),
                 instagram=COALESCE(NULLIF(excluded.instagram,''),contacts.instagram)""",
            (shop_key(x), x["n"], x.get("c"), x.get("g"), x.get("a"), x.get("t"), x["lat"], x["lon"], x.get("p") or "",
             x.get("fb") or "", x.get("ig") or "", "Overture Maps + Yellow Pages（dispatch-viewer/fb.html）", "2026-11-22", t, t))
    db.log(con, "import_shops", f"{len(shops)} shops from {os.path.basename(fb_html_path)}", actor="import")
    con.commit()
    return len(shops)


# ---------- fb.html のバックアップ ----------

LOG_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?: (\d{2}:\d{2}))? (.*)$")


def status_from_fbapp(x):
    if x.get("stop"):
        return "paused"
    if x.get("job"):
        return "won"
    if x.get("sample"):
        return "sample"
    if x.get("web"):
        return "interested"
    if x.get("rep") and (x.get("q") or 0) >= 1:
        return "conversing"
    if x.get("rep"):
        return "replied"
    if (x.get("step") or 0) >= 1:
        return "contacted"
    return "new"


RANK = {s: i for i, s in enumerate(db.STATUSES)}


def import_fbapp(con, backup_path):
    with open(backup_path, encoding="utf-8") as fh:
        j = json.load(fh)
    st = j.get("state") or {}
    keys = {r["key"]: r["id"] for r in con.execute("SELECT id, key FROM contacts")}
    done = missing = logs = 0
    for k, x in st.items():
        if k.startswith("__") or not isinstance(x, dict):
            continue
        cid = keys.get(k)
        if not cid:
            missing += 1; continue
        stt = status_from_fbapp(x)
        row = con.execute("SELECT status FROM contacts WHERE id=?", (cid,)).fetchone()
        # 進んだ方を残す（DB で先に進めていたら戻さない。連絡停止は絶対に戻さない）
        if row["status"] != "do_not_contact" and RANK.get(stt, 0) > RANK.get(row["status"], 0):
            con.execute("UPDATE contacts SET status=?, updated_at=? WHERE id=?", (stt, db.now(), cid))
        flags = {f: x[f] for f in ("v", "sentV", "via", "q", "fail", "okSent", "cSent", "ask", "web", "sample", "job", "rep", "next", "start") if f in x}
        con.execute("UPDATE contacts SET flags=?, notes=CASE WHEN notes='' THEN ? ELSE notes END WHERE id=?",
                    (json.dumps(flags, ensure_ascii=False), x.get("note") or "", cid))
        for line in x.get("log") or []:
            m = LOG_RE.match(line)
            if not m:
                continue
            d, hm, what = m.groups()
            direction = "in" if "返事きた" in what else ("out" if re.search(r"DM|送った|あいさつ|紹介|質問", what) else "note")
            ch = "instagram" if "Instagram" in what else "sms" if "SMS" in what else "facebook"
            cur = con.execute("""INSERT OR IGNORE INTO interactions(contact_id,channel,direction,body,occurred_at,source,created_at)
                                 VALUES (?,?,?,?,?,'fb_app',?)""", (cid, ch, direction, what, f"{d}T{hm or '00:00'}", db.now()))
            logs += cur.rowcount
        done += 1
    db.log(con, "import_fbapp", f"{done} shops, {logs} log lines, {missing} unknown keys", actor="import")
    con.commit()
    return {"shops": done, "logs": logs, "unknown": missing}


# ---------- Facebook のデータ（メッセージ） ----------

AUTO_RE = re.compile(r"thanks? (you )?for (contacting|messaging|reaching)|we've received your message|we'll get back to you|"
                     r"we try to be as responsive|get back to you (soon|within)", re.I)
STOP = {"the", "and", "n", "windsor", "ltd", "inc", "co", "lasalle", "tecumseh"}
# 名前が違って自動では合わないお店（12/13 に確かめた組み合わせ）
MANUAL = {"Windsor Tea Emporium": "Windsor Cake Emporium", "Prince Barber shop": "Prince Rd Barbershop",
          "Win's Nail - May": "Win's Nails", "KIM'S NAIL & SPA": "Kims Nails & Spa", "Laser by ProLaser": "ProLaser",
          "Dari de Lite": "Dari DeLite", "Crystal Nail Windsor": "Crystal Nails",
          "Simmie’s Hair & Beauty Lounge": "Simmie's Beauty Lounge"}
NOT_SAME = {("The Nail Bar", "Spaxs Nail Bar"), ("The Hair Lounge", "Simmie’s Hair & Beauty Lounge")}


def toks(t):
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    t = re.sub(r"['’]s\b", "", t)
    return {w for w in re.sub(r"[^a-z0-9]+", " ", t).split() if w not in STOP}


def fix(t):
    # Facebook のデータは UTF-8 を latin-1 として書いてある
    try:
        return t.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return t


def match_contact(rows, title):
    if title in MANUAL:
        for r in rows:
            if r["name"] == MANUAL[title]:
                return r["id"]
    ct = toks(title); best = None
    for r in rows:
        st = toks(r["name"])
        if not st or not ct or (r["name"], title) in NOT_SAME:
            continue
        j = len(st & ct) / len(st | ct)
        if j >= 0.6 or (len(st & ct) >= 2 and (st <= ct or ct <= st)):
            if not best or j > best[0]:
                best = (j, r["id"])
    return best[1] if best else None


def import_fbexport(con, path):
    tmp = None
    if path.endswith(".zip"):
        tmp = tempfile.TemporaryDirectory()
        with zipfile.ZipFile(path) as z:
            z.extractall(tmp.name, [n for n in z.namelist() if "/messages/" in n and n.endswith(".json")])
        path = tmp.name
    rows = con.execute("SELECT id, name FROM contacts").fetchall()
    files = glob.glob(os.path.join(path, "**", "messages", "*", "*", "message_*.json"), recursive=True)
    stats = {"threads": 0, "matched": 0, "messages": 0, "unmatched": []}
    for f in files:
        with open(f, encoding="utf-8") as fh:
            j = json.load(fh)
        title = fix(j.get("title", "")).strip().strip("‎")
        stats["threads"] += 1
        cid = match_contact(rows, title)
        if not cid:
            stats["unmatched"].append(title); continue
        stats["matched"] += 1
        got_in = False
        for m in j.get("messages", []):
            body = fix(m.get("content", "")) or ("[写真・スタンプなど]" if (m.get("photos") or m.get("sticker")) else "")
            if not body:
                continue
            inbound = fix(m.get("sender_name", "")).strip().strip("‎") == title
            at = datetime.fromtimestamp(m["timestamp_ms"] / 1000).isoformat(timespec="minutes")
            auto = 1 if inbound and AUTO_RE.search(body) else 0
            got_in |= inbound and not auto
            cur = con.execute("""INSERT OR IGNORE INTO interactions(contact_id,channel,direction,body,is_auto,occurred_at,source,created_at)
                                 VALUES (?,'facebook',?,?,?,?,'fb_export',?)""", (cid, "in" if inbound else "out", body, auto, at, db.now()))
            stats["messages"] += cur.rowcount
        r = con.execute("SELECT status FROM contacts WHERE id=?", (cid,)).fetchone()["status"]
        want = "replied" if got_in else "contacted"
        if r != "do_not_contact" and RANK[want] > RANK.get(r, 0):
            con.execute("UPDATE contacts SET status=?, updated_at=? WHERE id=?", (want, db.now(), cid))
    db.log(con, "import_fbexport", json.dumps({k: v if k != "unmatched" else len(v) for k, v in stats.items()}), actor="import")
    con.commit()
    if tmp:
        tmp.cleanup()
    return stats


if __name__ == "__main__":
    kind, p = sys.argv[1], sys.argv[2]
    con = db.connect()
    print({"shops": import_shops, "fbapp": import_fbapp, "fbexport": import_fbexport}[kind](con, p))
