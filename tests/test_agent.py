import json, os, sqlite3, tempfile, threading, unittest, urllib.request, zipfile
from agent import db, importers, drafts, backup, server

FB_HTML = os.environ.get("FB_HTML", os.path.join(os.path.dirname(__file__), "..", "..", "dispatch-viewer", "fb.html"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.path = os.path.join(self.tmp.name, "sales.db")
        self.con = db.connect(self.path)
        self.n = importers.import_shops(self.con, FB_HTML)

    def tearDown(self):
        self.con.close(); self.tmp.cleanup()

    def cid(self, name):
        return self.con.execute("SELECT id FROM contacts WHERE name=?", (name,)).fetchone()[0]


class TestImport(Base):
    def test_shops_count_and_no_duplicates(self):
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0], self.n)
        importers.import_shops(self.con, FB_HTML)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0], self.n)

    def test_fbapp_backup(self):
        k = self.con.execute("SELECT key FROM contacts WHERE name='Glow Salon'").fetchone()[0]
        bk = {"state": {"__day": "x", k: {"step": 2, "rep": "2026-12-08", "q": 1, "v": "A", "note": "hair",
              "log": ["2026-12-08 18:47 ① あいさつDM", "2026-12-09 09:00 返事きた", "bad line"]}, "nope@1,2": {"step": 1}}}
        p = os.path.join(self.tmp.name, "b.json"); json.dump(bk, open(p, "w"))
        r = importers.import_fbapp(self.con, p)
        self.assertEqual(r, {"shops": 1, "logs": 2, "unknown": 1})
        self.assertEqual(self.con.execute("SELECT status FROM contacts WHERE key=?", (k,)).fetchone()[0], "conversing")
        self.assertEqual(importers.import_fbapp(self.con, p)["logs"], 0)  # 2回目は重複しない

    def test_fbexport_zip(self):
        msgs = {"title": "Glow Salon", "participants": [{"name": "Glow Salon"}, {"name": "Sora"}], "messages": [
            {"sender_name": "Glow Salon", "timestamp_ms": 1765300000000, "content": "Hi, thanks for contacting us. We've received your message"},
            {"sender_name": "Glow Salon", "timestamp_ms": 1765300100000, "content": "They love me the most lol"},
            {"sender_name": "Sora", "timestamp_ms": 1765200000000, "content": "Hey! What do people love most?"}]}
        z = os.path.join(self.tmp.name, "fb.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("your_facebook_activity/messages/inbox/glow_1/message_1.json", json.dumps(msgs))
            f.writestr("your_facebook_activity/messages/inbox/x_2/message_1.json", json.dumps({**msgs, "title": "Nobody Here Co"}))
        st = importers.import_fbexport(self.con, z)
        self.assertEqual((st["matched"], st["messages"]), (1, 3))
        auto = self.con.execute("SELECT is_auto FROM interactions WHERE body LIKE 'Hi, thanks%'").fetchone()[0]
        self.assertEqual(auto, 1)
        self.assertEqual(self.con.execute("SELECT status FROM contacts WHERE name='Glow Salon'").fetchone()[0], "replied")


class TestSafety(Base):
    def test_activity_log_append_only(self):
        db.log(self.con, "x"); self.con.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("DELETE FROM activity_log")
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("UPDATE activity_log SET action='y'")

    def test_no_drafts_for_do_not_contact(self):
        c = self.cid("Glow Salon")
        self.con.execute("UPDATE contacts SET do_not_contact=1 WHERE id=?", (c,))
        self.assertIn("error", drafts.generate(self.con, c, use_ai=False))

    def test_template_drafts(self):
        c = self.cid("Glow Salon")
        r = drafts.generate(self.con, c, use_ai=False)
        self.assertEqual((r["model"], len(r["drafts"])), ("template", 3))
        self.assertIn("Glow Salon", r["drafts"][0]["text"])
        self.con.execute("INSERT INTO interactions(contact_id,channel,direction,body,occurred_at,source,created_at) VALUES (?,?,?,?,?,?,?)",
                         (c, "facebook", "in", "Thanks but I'm working with someone else", "2026-12-10T10:00", "manual", db.now()))
        self.assertEqual(len(drafts.generate(self.con, c, use_ai=False)["drafts"]), 1)  # 断られたらお別れの文だけ

    def test_backup_and_restore(self):
        f = backup.make(self.path)
        self.assertTrue(os.path.exists(f))
        self.con.execute("DELETE FROM interactions"); self.con.execute("UPDATE contacts SET notes='changed'"); self.con.commit()
        self.con.close(); backup.restore(f, self.path); self.con = db.connect(self.path)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM contacts WHERE notes='changed'").fetchone()[0], 0)


class TestServer(Base):
    def setUp(self):
        super().setUp(); self.con.commit()
        self.srv = server.serve("127.0.0.1", 0, self.path, use_ai=False)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); super().tearDown()

    def call(self, path, body=None):
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())

    def test_flow(self):
        self.assertEqual(self.call("/api/dashboard")["contacts"], self.n)
        c = self.call("/api/contacts?q=Glow%20Salon")[0]["id"]
        self.call(f"/api/contacts/{c}/interactions", {"channel": "facebook", "direction": "out", "body": "Hey!"})
        self.call(f"/api/contacts/{c}/interactions", {"channel": "facebook", "direction": "in", "body": "15 years"})
        d = self.call("/api/dashboard")
        self.assertEqual(d["analytics"]["返信数"], 1); self.assertEqual(d["waiting_reply"][0]["id"], c)
        self.assertEqual(len(self.call(f"/api/contacts/{c}/drafts", {})["drafts"]), 3)
        self.call(f"/api/contacts/{c}/status", {"status": "do_not_contact"})
        self.assertIn("error", self.call(f"/api/contacts/{c}/drafts", {}))
        self.assertEqual(self.call(f"/api/contacts/{c}")["contact"]["do_not_contact"], 1)
        html = urllib.request.urlopen(self.base + "/").read().decode()
        self.assertIn("Sora Sales Agent", html)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.base + "/../agent/db.py")


if __name__ == "__main__":
    unittest.main()
