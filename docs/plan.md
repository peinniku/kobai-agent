# 開発計画と決定事項

## 決定事項（2026-09-27）

| 項目 | 決定 |
|---|---|
| 業務設定 | 新しく書いた架空の設定を使う（docs/domain/）。元の配布資料は使わない |
| UI 言語 | 日本語のみ（i18n の仕組みは入れておき、翻訳は後回し） |
| 画面のデザイン | 2026-09-27 に作り直し。伝統的な企業システム・稟議書の見た目はやめ、「規程の検査が通ったら決裁へ」を軸にした現代的な UI（PRODUCT.md、.impeccable/surfaces/） |
| 公開 | GitHub で公開。オンラインデモも安く置く |
| LLM | プロバイダを差し替えられる設計。既定は安価なモデル、評価で比べて決める（下記） |
| 進め方 | 各マイルストーンの設計文書を先に出し、レビューを受けてから実装する |

## LLM の方針

- アプリの中では `LLMProvider` という共通の窓口だけを使う。実装は次の 3 つ。
  - `gemini`：Google Gemini API（`google-genai` SDK）。**既定**
  - `anthropic`：Claude API（`anthropic` SDK）。比較用。後から Bedrock にも切り替えられる
  - `replay`：記録済みの応答を返す。API キーがなくても全機能をデモできる。CI でも使う
- 用途ごとにモデルを設定で選ぶ。

| 用途 | 最初の候補 | 理由 |
|---|---|---|
| 見積の抽出（PDF・画像・Excel 由来のテキスト） | Gemini Flash-Lite 系 | 最安クラスで画像と PDF を直接読める |
| 申請書の起草・修正（ストリーミング） | Gemini Flash 系 | 日本語の文章品質と速度 |
| 照会メールの下書き、メール分類 | Gemini Flash-Lite 系 | 短い定型文 |
| 評価での比較対象 | Claude Haiku 4.5 / Sonnet 5 | 品質の上限を確かめる |

- 同じ文書・同じプロンプトの応答は、内容ハッシュでキャッシュする。同じ見積を何度取り込んでも費用は 1 回分で、デモの結果も安定する。
- 公開デモは、ログインしただけの閲覧者には `replay` を使う。実際の API 呼び出しは 1 日あたりの上限額と回数制限の中でだけ許す。
- 最終的な既定モデルは M7 の評価（精度・時間・費用）で決め、比較表を README に載せる。

## 技術スタック

| 層 | 採用 |
|---|---|
| バックエンド | Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2、Alembic |
| DB | PostgreSQL 16 |
| 実時間通知 | Server-Sent Events（ポーリングをなくす） |
| 取り込み | pdfplumber、openpyxl、python-docx、striprtf、pillow-heif、LibreOffice（任意：旧 .doc/.xls） |
| メール | Mailpit（SMTP と Webhook）、仕入先シミュレータ（別プロセス） |
| フロントエンド | React、TypeScript、Vite、TanStack Query / Router、Tailwind CSS、Radix UI |
| API の型 | FastAPI の OpenAPI から TypeScript のクライアントを自動生成する |
| テスト | pytest（ルールは Hypothesis も使う）、Vitest、Playwright（E2E） |
| 実行・配備 | Docker Compose、Caddy（自動 HTTPS）、GitHub Actions |

## デプロイの方針（安さ優先）

- 1 台の小さな VPS で Docker Compose を動かす。構成：Caddy、API、PostgreSQL、Mailpit、仕入先シミュレータ。フロントエンドはビルド済みの静的ファイルを Caddy が配信する。
- 第一候補は **AWS Lightsail 東京リージョン**。1GB プランが月 7 ドル、2GB プランが月 12 ドル（2026-09 時点の公式価格）。1GB でスワップを付けて始め、足りなければ 2GB にする。旧版と同じ AWS なので、比較して説明しやすい。
- Mailpit の画面と SMTP は外部に公開しない。デモの利用者は仕入先シミュレータの画面から操作する。
- デモデータは毎日決まった時刻にリセットする。

## マイルストーン

| # | 内容 | 状態 |
|---|---|---|
| M0 | 業務ドメインの設定（docs/domain/） | 済（2026-09-27 承認） |
| M1 | リポジトリの骨組み、Compose、DB スキーマとシード、認証とロール、設計トークン、CI | 済 |
| M2 | 判定エンジン（R-A*・R-B*・R-C1）、総調達コスト、基準案件のゴールデンテスト | 済（判定 API と比較画面の表示まで） |
| M3 | 取り込み（多形式）、LLM 層（抽出・出所・キャッシュ・replay）→ 設計：[m3_ingest.md](m3_ingest.md)、評価：[eval/m3-extraction.md](eval/m3-extraction.md) | 済（2026-09-28、レビュー待ち） |
| M4 | 案件の状態遷移、比較画面、申請書の起草と検証（R-D1）、多段決裁、占有ロック → 設計：[m4_application.md](m4_application.md)、評価：[eval/m4-drafting.md](eval/m4-drafting.md) | 済（2026-09-28） |
| M4b | 案件ワークスペース（比較と申請書を 1 画面に、下の操作バー）、発注先の選択、申請書の質（論点メモ・書き方・日本語の検証・取り違えの検出）、モデル比較（Gemini・DeepSeek） → 設計：[m4b_workspace.md](m4b_workspace.md) | 済（2026-09-29） |
| M5 | メール：見積依頼、自動取り込み、**照会ループ**、仕入先シミュレータ → 設計：[m5_mail.md](m5_mail.md) | 済（評価：[eval/m5-mail.md](eval/m5-mail.md)） |
| M6 | ダッシュボード、通知（SSE）、監査、システム状態、マスタ画面、スマホ対応 → 設計：[m6_operations.md](m6_operations.md) | 済（2026-10-12） |
| M7 | 評価（基準・過去事例・異常系・生成）、モデル比較、作業時間の実測、README とデモ台本 | 実測（7-5）とデモ動画を除き済（2026-10-12） |
| M8 | 本番デプロイ | |
