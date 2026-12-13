"""AI 返信アシスタント：会話の流れに合わせた文を3つ作る（送るのは Sora。ここには送信の機能はない）。

AI は PC の Claude Code をコマンドで呼ぶ（`claude -p`、今のサブスクの範囲で追加料金なし）。
Claude Code が見つからない・失敗した時は、決まった型（テンプレート）で3つ出して、その旨を表示する。
"""
import json
import re
import shutil
import subprocess

from . import db

RULES = """You write short Facebook/Instagram DMs for Sora, a Japanese high-school exchange student in Windsor, Ontario
who is learning web design. Goal: build a real relationship with small local shop owners first.
Rules:
- Short, natural, casual English (1-3 sentences). Sound like a friendly teen, not a salesperson or an AI.
- React to what the owner actually said, then ask ONE easy question.
- Do NOT pitch websites unless the owner themselves mentioned a problem with getting customers, bookings, their website or online stuff.
  If they did, you may offer to help for free "just for practice", with no pressure.
- Never invent facts about the shop, prices, or Sora. Never promise to visit unless Sora said so.
- If the owner says no / not interested / stop, write a polite short goodbye only.
- Emojis: at most one, only if natural.
Return ONLY a JSON array of 3 objects: [{"text": "...", "why": "日本語で一言（どういう狙いの文か）"}]"""

FIRST = [
    ("Hey! I'm Sora, a Japanese exchange student living in Windsor. I came across {name} and it looks really cool! How long have you been open?", "あいさつ＋答えやすい質問"),
    ("Hi! I'm Sora, a Japanese exchange student in Windsor. I just found {name} and got curious, what do people love most there?", "お店のことを聞く"),
    ("Hey there! I'm Sora, a Japanese student living in Windsor for a bit. {name} caught my eye. How did you get started?", "始めたきっかけを聞く"),
]
REPLY = [
    ("That's awesome! How did you get started with it?", "話を広げる"),
    ("That's really cool. How do most new customers find you these days? Word of mouth, Facebook, Google?", "お客さんの来かた（ニーズ）"),
    ("What's the hardest part of running the place right now?", "困りごと（課題）"),
]
BYE = [("No worries at all, thanks for chatting with me! Have a great holiday season 😊", "感じよく終わる")]


def history(con, cid, limit=15):
    rows = con.execute("""SELECT direction, body, is_auto, occurred_at, channel FROM interactions
                          WHERE contact_id=? AND direction IN ('in','out') ORDER BY occurred_at DESC, id DESC LIMIT ?""", (cid, limit)).fetchall()
    return list(reversed(rows))


def build_prompt(c, hist, extra=""):
    lines = [f"Shop: {c['name']} ({c['category'] or ''}, {c['town'] or ''})"]
    if not hist:
        lines.append("No conversation yet. Write 3 different FIRST messages (A: natural hello + easy question, B: question about the shop, C: another angle).")
    else:
        lines.append("Conversation so far (oldest first):")
        for h in hist:
            who = "Owner" + (" (auto-reply)" if h["is_auto"] else "") if h["direction"] == "in" else "Sora"
            lines.append(f"- {who}: {h['body']}")
        lines.append("Write 3 different replies Sora could send next.")
    if extra:
        lines.append(f"Sora's note: {extra}")
    return RULES + "\n\n" + "\n".join(lines)


def ask_claude(prompt, timeout=180):
    exe = shutil.which("claude")
    if not exe:
        return None, "Claude Code が見つからない（PC で `claude` が使えるようにする）"
    try:
        r = subprocess.run([exe, "-p", prompt], capture_output=True, text=True, timeout=timeout, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return None, f"Claude Code の実行に失敗：{e}"
    m = re.search(r"\[.*\]", r.stdout or "", re.S)
    if r.returncode != 0 or not m:
        return None, f"Claude Code の答えが読めなかった（終了コード {r.returncode}）"
    try:
        arr = json.loads(m.group(0))
        out = [(str(a["text"]).strip(), str(a.get("why", ""))) for a in arr if a.get("text")][:3]
        return (out or None), ("" if out else "空の答えだった")
    except (ValueError, KeyError, TypeError):
        return None, "Claude Code の答えが JSON じゃなかった"


def template(c, hist):
    if not hist:
        return [(t.format(name=c["name"]), w) for t, w in FIRST]
    last_in = next((h for h in reversed(hist) if h["direction"] == "in" and not h["is_auto"]), None)
    if last_in and re.search(r"\b(not interested|no thanks|stop|don't message|working with someone)\b", last_in["body"], re.I):
        return BYE
    return REPLY


def generate(con, cid, extra="", use_ai=True):
    c = con.execute("SELECT * FROM contacts WHERE id=?", (cid,)).fetchone()
    if not c:
        raise KeyError(cid)
    if c["do_not_contact"] or c["status"] == "do_not_contact":
        return {"error": "連絡停止のお店なので、文は作らない"}
    hist = history(con, cid)
    out, note, model = None, "", "template"
    if use_ai:
        out, note = ask_claude(build_prompt(c, hist, extra))
        model = "claude" if out else "template"
    if not out:
        out = template(c, hist)
    kind = "reply" if hist else "first"
    con.execute("UPDATE drafts SET status='discarded' WHERE contact_id=? AND status='draft'", (cid,))
    for i, (t, w) in enumerate(out, 1):
        con.execute("INSERT INTO drafts(contact_id,kind,variant,body,why,model,created_at) VALUES (?,?,?,?,?,?,?)",
                    (cid, kind, i, t, w, model, db.now()))
    db.log(con, "drafts", f"contact {cid}: {len(out)} drafts by {model}", actor="ai")
    con.commit()
    return {"model": model, "note": note, "drafts": [{"text": t, "why": w} for t, w in out]}
