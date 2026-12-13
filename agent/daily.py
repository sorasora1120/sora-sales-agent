"""毎日の自動化（Windows のタスクスケジューラから1日1回）：バックアップ → 今日のレポート → エラーの記録。
返事が来ているお店には返信案も作る（Claude Code の上限を使いすぎないように、1日 DAILY_DRAFTS 店まで）。
送信はしない。レポートは data/reports/YYYY-MM-DD.md。

  python -m agent.daily
"""
import os
import traceback
from datetime import date

from . import backup, db, drafts, server

DAILY_DRAFTS = int(os.environ.get("SALES_AGENT_DAILY_DRAFTS", "5"))


def run():
    con = db.connect(); out = [f"# Sora Sales Agent レポート {date.today()}", ""]
    try:
        out.append(f"- バックアップ：{os.path.basename(backup.make())}")
        a = server.analytics(con)
        out.append("- 数字：" + " / ".join(f"{k} {v}" for k, v in a.items() if isinstance(v, (int, float))))
        w = server.dashboard(con)["waiting_reply"]
        out += ["", f"## 返事を待たせているお店 {len(w)}"] + [f"- {x['name']}：「{x['body'][:80]}」" for x in w]
        made = 0
        for x in w[:DAILY_DRAFTS]:
            if con.execute("SELECT 1 FROM drafts WHERE contact_id=? AND status='draft' AND created_at >= ?", (x["id"], str(date.today()))).fetchone():
                continue
            r = drafts.generate(con, x["id"])
            made += 1
            out.append(f"  - 返信案（{r.get('model')}）：{(r.get('drafts') or [{}])[0].get('text', r.get('error', ''))}")
        out.append(f"\n返信案を作ったお店：{made}")
        db.log(con, "daily", f"waiting {len(w)}, drafts {made}", actor="system")
    except Exception:  # noqa: BLE001
        err = traceback.format_exc(); out += ["", "## エラー", "```", err, "```"]
        db.log(con, "daily_error", err[-500:], actor="system")
    con.commit(); con.close()
    d = os.path.join(db.DATA_DIR, "reports"); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{date.today()}.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return p


if __name__ == "__main__":
    print(run())
