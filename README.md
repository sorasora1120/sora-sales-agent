# Sora Sales Agent

fb.html を進化させた営業管理システム。PC の中で動く（Python ＋ SQLite）、iPhone から開ける。
**AI がやるのは準備と下書きまで。送る・公開・契約・支払いは Sora が押す。** 送信の機能はコードの中にない。

## いまできること（段階1〜4）
| タブ | 中身 |
|---|---|
| 📊 Dashboard | 接触数・返信数・返信率・継続会話・課題発見・見本・商談・受注、**返事を待たせているお店** |
| 🏪 Leads | 587店（fb.html のお店）を検索・段階で絞る |
| 💬 Conversations | やり取りがあるお店を新しい順に |
| ✍️ AI Drafts | 返事が来ているお店 → 開いて「返信案を作る」→ 会話に合わせた文が3つ（タップでコピー） |
| 📈 Analytics | 数字（全部 DB から。架空の数字は出さない） |
| ⚙️ Settings | fb.html の記録の取り込み、バックアップ、操作ログ |
| 🔎 Research / 🏗️ Website | 次の段階（5 と 8）で作る |

お店を開くと：情報・段階・次にやること・AI の返信案・会話の履歴・相手の返事を貼る欄・段階の変更（連絡停止を含む）が1画面に出る。

## 安全のしくみ
- 送信・公開・契約・支払いの機能はない
- 連絡停止にしたお店には、AI も型も文を作らない。開いているタスクと下書きも止める
- 相手が断ったら（「not interested」「working with someone」など）、お別れの文しか出さない
- 操作ログは追記だけ（DB が更新・削除を拒否する）
- 取り込みの前に自動でバックアップ。毎日のバックアップは30個まで残る
- データ（`data/`）は Git に入れない。API キーはコードに書かない
- AI に「お店のことを推測で書かない」と指示している

## Windows PC でのはじめかた
1. **Python** を入れる（https://www.python.org の Windows 版。インストールの時「Add python.exe to PATH」にチェック）
2. **Claude Code** のコマンド（`claude`）が使えるようにする（Claude の公式の手順で入れて、一度 `claude` を起動してログイン）。
   なくても動く（その時は返信案が「型」の文になる）
3. このフォルダを PC に置く（`git clone`）
4. `start.bat` をダブルクリック → ブラウザで http://127.0.0.1:8765 が開く
5. **お店を入れる**：コマンドプロンプトでこのフォルダに移って
   `py -m agent.importers shops <dispatch-viewer の fb.html の場所>`
6. **fb.html の記録を入れる**：iPhone の fb.html →「⚙️ 設定・進め方」→「💾 バックアップを書き出す」→ ファイルを PC へ →
   Settings の「fb.html の記録を取り込む」で選ぶ
7. **Facebook のデータ（メッセージ）を入れる**：`py -m agent.importers fbexport <ダウンロードした zip>`

## iPhone から開く（Tailscale・無料）
1. PC と iPhone の両方に Tailscale を入れて、同じアカウントでログイン
2. PC で暗証番号を決めて起動：`set SALES_AGENT_PIN=好きな番号` → `py -m agent.server --host 0.0.0.0`
3. iPhone の Safari で `http://<PC の Tailscale の名前か 100.x.x.x>:8765` → Settings で暗証番号を保存
   （Tailscale の中だけで開けて、インターネットには公開されない。PC がスリープしていると開けない）

## 毎日の自動化（タスクスケジューラ）
タスクスケジューラ →「基本タスクの作成」→ 毎日 → 「プログラムの開始」で `daily.bat` を選ぶ。
毎日：バックアップ → 返事を待たせているお店に返信案（1日5店まで。`SALES_AGENT_DAILY_DRAFTS` で変えられる）→ レポート（`data/reports/日付.md`）→ エラーの記録。
Google ドライブにもバックアップを置くなら、環境変数 `SALES_AGENT_BACKUP2` に Google ドライブのフォルダを入れる。

## コマンド
| コマンド | 中身 |
|---|---|
| `py -m agent.server` | 管理画面 |
| `py -m agent.importers shops / fbapp / fbexport <ファイル>` | 取り込み（何回やっても重複しない） |
| `py -m agent.backup` / `py -m agent.backup restore <ファイル>` | バックアップ・戻す |
| `py -m agent.daily` | 毎日の処理を今すぐ |
| `py -m unittest discover -s tests -v` | テスト（`FB_HTML` に fb.html の場所） |

## これから（段階5〜8）
5. Store Research：地域・業種で探す、公式サイト・英語対応の確認、出典と確認日、重複チェック（Overture Maps など無料のデータ）
6. 会話管理：Gmail（公式の連携）を読む。Facebook・Instagram は公式 API で Sora の個人アカウントの会話が取れないので、データのダウンロードの取り込み＋手で登録
7. 自動レポートの強化（作業時間など）
8. Website Factory：飲食・宿・お店のテンプレート、スマホ表示とリンクの確認、公開は承認してから
