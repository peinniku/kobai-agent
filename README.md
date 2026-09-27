# 購買稟議アシスタント

間接材の購買で、**見積の比較から購買申請・決裁まで**を支援する Web アプリケーションです。

- **AI** が見積を読み取り、申請書の下書きを書く
- **プログラム** が総調達コストを計算し、購買管理規程に照らす
- **人** が根拠を確かめ、発注先を決めて承認する

役割を仕事の性質で分け、AI の出力はすべて原文と条文までたどれるようにしています。

> 業務の設定（企業・規程・取引先・案件）はすべて架空です。実在の組織とは関係ありません。

## 状態

開発中です。進め方と決定事項は [docs/plan.md](docs/plan.md) にあります。

| | 内容 | 状態 |
|---|---|---|
| M0 | 業務ドメインの設定（企業・規程・台帳・基準案件・過去事例） | 済 |
| M1 | 骨組み：DB・シード・認証とロール・画面の基盤・CI | 済 |
| M2 | 判定エンジン（規程 14 ルール・総調達コスト・推薦）とゴールデンテスト、比較画面 | 済 |
| M3 | 見積の取り込み（9 形式）・LLM 層・確認画面・抽出の評価 | 済（レビュー待ち） |
| M4 | 案件の状態遷移・比較画面・申請書・多段決裁 | |
| M5 | メール：見積依頼・自動取り込み・仕入先への照会ループ | |
| M6 | ダッシュボード・通知・監査・スマホ対応の仕上げ | |
| M7 | 評価（精度・時間・費用）とモデル比較 | |
| M8 | 公開デモ | |

## すぐに動かす

Docker があれば、次の 1 行で全体が起動します。

```bash
docker compose up -d --build
```

http://localhost:8080 を開き、ログイン画面の「デモ用アカウント」から選んでください（共通パスワード `kobai-demo`）。
購買担当・決裁者・依頼者・システム管理者の 4 つのロールがあり、タブごとに別のアカウントで開けます。

## 見積の読み取り（LLM）

見積の原本（Excel・PDF・スキャン画像・メール・Word・CSV・Web 見積）を案件に入れると、Gemini が判定に必要な事実を読み取り、値ごとに原文の引用を付けます。引用が原本に実在するか、単価×数量が合うかなどはコードが確かめ、怪しい値は「要確認」として人に回します。判定と推薦は常にプログラムが出します。

- **API キーなし**でも動きます。デモの見積は記録済みの読み取り結果（`domain/replays/`）を使います。
- 新しい原本を実際に読ませるには、`backend/.env`（または `.env`）に `GEMINI_API_KEY` を入れます。1 日の上限額（推定、既定 100 円）の中でだけ API を呼び、同じ原本は二度と呼びません。

```bash
cp backend/.env.example backend/.env   # GEMINI_API_KEY を書く
```

読み取りの精度・時間・費用は [docs/eval/m3-extraction.md](docs/eval/m3-extraction.md) にあります。

```bash
cd backend
uv run python -m app.eval.extraction --record   # 原本 24 通を読み、正解と照合（記録も更新）
uv run python -m app.eval.report                # 比較の表を作る
```

## 構成

```
frontend/   React + TypeScript + Vite、TanStack Router / Query、Tailwind CSS
backend/    FastAPI + SQLAlchemy 2（非同期）+ Alembic、PostgreSQL 16
domain/     業務設定の唯一のデータ源（YAML）。シード・判定・評価はここから作る
docs/       設計文書（docs/domain/ が業務設定の説明）
deploy/     Caddy（HTTPS・配信）、PostgreSQL の初期化
```

- API の型は FastAPI の OpenAPI から画面側へ自動生成します。CI で生成物のずれを検出します。
- デモデータは基準日（2026-10-01）の世界で作り、投入時に**営業日の数を保ったまま**当日へ写します。祝日に当たらず、判定結果も変わりません（`backend/app/seed/dates.py`）。
- 仕入先の納期遵守率と科目別の執行額は、2 年分の発注履歴（約 2,500 件）から計算した値が、業務設定の数字とちょうど一致するように生成しています。

## 開発

必要なもの：Docker、[uv](https://docs.astral.sh/uv/)、Node.js 24

```bash
make db     # PostgreSQL を起動
make api    # API（:8000）。マイグレーションとシードも行う
make web    # 画面（:5173）
make test   # テスト
make lint   # 静的検査
```

API の仕様は http://localhost:8000/api/docs で見られます。

## ドキュメント

- [業務ドメインの設定](docs/domain/README.md)：企業、購買管理規程、マスタ、ルールカタログ、基準案件、過去の失敗事例
- [開発計画と決定事項](docs/plan.md)
- [M3 設計：見積の取り込みと LLM 層](docs/m3_ingest.md)
