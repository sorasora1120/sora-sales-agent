"""管理画面のサーバー（Python の標準ライブラリだけ。追加のインストールなし）。

  python -m agent.server                 → http://127.0.0.1:8765 （この PC だけ）
  python -m agent.server --host 0.0.0.0  → Tailscale などで iPhone から開く時（環境変数 SALES_AGENT_PIN で暗証番号を必ず付ける）

送信・公開・契約・支払いの機能はない（AI は下書きまで。送るのは Sora）。
"""
import argparse
import hmac
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import backup, db, drafts, importers

WEB = os.path.join(db.ROOT, "web")
PIN = os.environ.get("SALES_AGENT_PIN", "")


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def dashboard(con):
    q = lambda sql, *a: con.execute(sql, a).fetchone()[0]
    by = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM contacts GROUP BY status")}
    return {
        "contacts": q("SELECT COUNT(*) FROM contacts"),
        "by_status": by,
        "status_ja": db.STATUS_JA,
        "analytics": analytics(con),
        "waiting_reply": rows(con.execute("""SELECT c.id, c.name, c.category, i.body, i.occurred_at FROM contacts c
             JOIN interactions i ON i.id = (SELECT id FROM interactions WHERE contact_id=c.id AND direction IN ('in','out') ORDER BY occurred_at DESC, id DESC LIMIT 1)
             WHERE i.direction='in' AND i.is_auto=0 AND c.do_not_contact=0 ORDER BY i.occurred_at DESC LIMIT 30""")),
        "tasks": rows(con.execute("SELECT t.*, c.name FROM tasks t LEFT JOIN contacts c ON c.id=t.contact_id WHERE t.status='open' ORDER BY t.due LIMIT 30")),
    }


def analytics(con):
    q = lambda sql: con.execute(sql).fetchone()[0]
    touched = q("SELECT COUNT(DISTINCT contact_id) FROM interactions WHERE direction='out'")
    replied = q("SELECT COUNT(DISTINCT contact_id) FROM interactions WHERE direction='in' AND is_auto=0")
    conv = q("""SELECT COUNT(*) FROM (SELECT contact_id FROM interactions WHERE direction='in' AND is_auto=0
               GROUP BY contact_id HAVING COUNT(*) >= 2)""")
    st = lambda *s: q(f"SELECT COUNT(*) FROM contacts WHERE status IN ({','.join(repr(x) for x in s)})")
    return {
        "接触数": touched, "返信数": replied, "返信率": round(replied * 100 / touched) if touched else 0,
        "継続会話数": conv,
        "課題発見数": st("interested", "info_wait", "sample", "negotiating", "won"),
        "見本制作数": st("sample", "negotiating", "won"),
        "商談数": st("negotiating", "won"), "受注数": st("won"),
        "売上": "実際の入金を入れる機能はまだ（架空の数字は出さない）",
    }


class H(BaseHTTPRequestHandler):
    server_version = "SoraSalesAgent/0.1"

    def log_message(self, fmt, *a):  # 静かに
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authed(self):
        if not PIN:
            return True
        got = self.headers.get("X-PIN", "")
        m = re.search(r"(?:^|; )pin=([^;]+)", self.headers.get("Cookie", ""))
        return hmac.compare_digest(got or (m.group(1) if m else ""), PIN)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20_000_000:
            raise ValueError("too large")
        raw = self.rfile.read(n) if n else b""
        return json.loads(raw or b"{}")

    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            f = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            p = os.path.realpath(os.path.join(WEB, f))
            if not p.startswith(os.path.realpath(WEB)) or not os.path.isfile(p):
                return self._send(404, {"error": "not found"})
            ctype = "text/html; charset=utf-8" if p.endswith(".html") else "application/javascript" if p.endswith(".js") else "text/plain"
            with open(p, "rb") as fh:
                return self._send(200, fh.read(), ctype)
        if not self._authed():
            return self._send(401, {"error": "pin"})
        qs = {k: v[0] for k, v in parse_qs(u.query).items()}
        con = db.connect(self.server.db_path)
        try:
            if u.path == "/api/dashboard":
                return self._send(200, dashboard(con))
            if u.path == "/api/analytics":
                return self._send(200, analytics(con))
            if u.path == "/api/contacts":
                where, args = ["1=1"], []
                if qs.get("q"):
                    where.append("(name LIKE ? OR address LIKE ? OR category LIKE ?)"); args += [f"%{qs['q']}%"] * 3
                if qs.get("status"):
                    where.append("status=?"); args.append(qs["status"])
                lim = min(int(qs.get("limit", 50)), 500)
                sql = f"""SELECT id,name,category,town,status,do_not_contact,facebook,instagram,phone,
                          (SELECT MAX(occurred_at) FROM interactions WHERE contact_id=contacts.id) last_at
                          FROM contacts WHERE {' AND '.join(where)}
                          ORDER BY CASE status WHEN 'new' THEN 1 ELSE 0 END, last_at DESC, name LIMIT {lim}"""
                return self._send(200, rows(con.execute(sql, args)))
            m = re.fullmatch(r"/api/contacts/(\d+)", u.path)
            if m:
                cid = int(m.group(1))
                c = con.execute("SELECT * FROM contacts WHERE id=?", (cid,)).fetchone()
                if not c:
                    return self._send(404, {"error": "not found"})
                return self._send(200, {"contact": dict(c),
                    "interactions": rows(con.execute("SELECT * FROM interactions WHERE contact_id=? ORDER BY occurred_at, id", (cid,))),
                    "drafts": rows(con.execute("SELECT * FROM drafts WHERE contact_id=? AND status IN ('draft','copied') ORDER BY id", (cid,))),
                    "tasks": rows(con.execute("SELECT * FROM tasks WHERE contact_id=? AND status='open'", (cid,)))})
            if u.path == "/api/log":
                return self._send(200, rows(con.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT 200")))
            return self._send(404, {"error": "not found"})
        finally:
            con.close()

    def do_POST(self):
        if not self._authed():
            return self._send(401, {"error": "pin"})
        u = urlparse(self.path)
        try:
            b = self._body()
        except ValueError:
            return self._send(400, {"error": "bad json"})
        con = db.connect(self.server.db_path)
        try:
            m = re.fullmatch(r"/api/contacts/(\d+)/(\w+)", u.path)
            if m:
                cid, act = int(m.group(1)), m.group(2)
                if not con.execute("SELECT 1 FROM contacts WHERE id=?", (cid,)).fetchone():
                    return self._send(404, {"error": "not found"})
                if act == "interactions":
                    ch = b.get("channel") if b.get("channel") in db.CHANNELS else "other"
                    d = b.get("direction") if b.get("direction") in ("in", "out", "note") else "note"
                    body = (b.get("body") or "").strip()
                    if not body:
                        return self._send(400, {"error": "empty"})
                    con.execute("""INSERT OR IGNORE INTO interactions(contact_id,channel,direction,body,is_auto,occurred_at,source,created_at)
                                   VALUES (?,?,?,?,?,?,'manual',?)""", (cid, ch, d, body, 1 if b.get("is_auto") else 0, b.get("at") or db.now()[:16], db.now()))
                    if d == "in" and not b.get("is_auto"):
                        con.execute("UPDATE contacts SET status=CASE WHEN status IN ('new','contacted') THEN 'replied' ELSE status END, updated_at=? WHERE id=?", (db.now(), cid))
                    elif d == "out":
                        con.execute("UPDATE contacts SET status=CASE WHEN status='new' THEN 'contacted' ELSE status END, updated_at=? WHERE id=?", (db.now(), cid))
                    db.log(con, "add_interaction", f"contact {cid} {ch} {d}"); con.commit()
                    return self._send(200, {"ok": True})
                if act == "status":
                    s = b.get("status")
                    if s not in db.STATUSES:
                        return self._send(400, {"error": "bad status"})
                    dnc = 1 if s == "do_not_contact" else 0
                    con.execute("UPDATE contacts SET status=?, do_not_contact=MAX(do_not_contact, ?), updated_at=? WHERE id=?", (s, dnc, db.now(), cid))
                    if dnc:  # 断られたら追いかけない：開いているタスクを止める
                        con.execute("UPDATE tasks SET status='cancelled' WHERE contact_id=? AND status='open'", (cid,))
                        con.execute("UPDATE drafts SET status='discarded' WHERE contact_id=? AND status='draft'", (cid,))
                    db.log(con, "status", f"contact {cid} -> {s}"); con.commit()
                    return self._send(200, {"ok": True})
                if act == "drafts":
                    return self._send(200, drafts.generate(con, cid, b.get("note", ""), use_ai=self.server.use_ai))
                if act == "note":
                    con.execute("UPDATE contacts SET notes=?, updated_at=? WHERE id=?", (b.get("notes", ""), db.now(), cid))
                    db.log(con, "note", f"contact {cid}"); con.commit()
                    return self._send(200, {"ok": True})
            m = re.fullmatch(r"/api/drafts/(\d+)/(copied|used|discarded)", u.path)
            if m:
                con.execute("UPDATE drafts SET status=? WHERE id=?", (m.group(2), int(m.group(1))))
                db.log(con, "draft_" + m.group(2), m.group(1)); con.commit()
                return self._send(200, {"ok": True})
            if u.path == "/api/import/fbapp":
                path = os.path.join(os.path.dirname(self.server.db_path), "imports", f"fbapp-{db.now()[:19].replace(':', '')}.json")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(b, fh, ensure_ascii=False)
                backup.make(self.server.db_path, "-before-import")
                return self._send(200, importers.import_fbapp(con, path))
            if u.path == "/api/backup":
                return self._send(200, {"file": os.path.basename(backup.make(self.server.db_path))})
            return self._send(404, {"error": "not found"})
        finally:
            con.close()


def serve(host="127.0.0.1", port=8765, path=None, use_ai=True):
    srv = ThreadingHTTPServer((host, port), H)
    srv.db_path = path or db.db_path()
    srv.use_ai = use_ai
    db.connect(srv.db_path).close()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if a.host != "127.0.0.1" and not PIN:
        raise SystemExit("外から開くときは SALES_AGENT_PIN（暗証番号）を必ず設定してね")
    print(f"Sora Sales Agent: http://{a.host}:{a.port}")
    serve(a.host, a.port).serve_forever()
