# 購買稟議アシスタント

間接材の購買で、**見積の比較から購買申請・決裁まで**を支援する Web アプリケーションです。

- **AI** が見積を読み取り、申請書の下書きを書く
- **プログラム** が総調達コストを計算し、購買管理規程に照らして推薦する
- **人** が根拠を確かめ、発注先を決めて承認する

> **English summary.** A procurement-approval assistant for indirect materials. An LLM reads supplier quotes in nine formats (Excel, PDF, scans, e-mail, Word, CSV, web) and attaches a verbatim citation to every value. Deterministic code then computes the total cost of acquisition, checks 14 rules from the purchasing regulation and recommends a supplier. An agent drafts the approval request from a numbered list of facts only, and code checks every number in it before it can be submitted. On 100 generated quotes, the default pipeline read every key field correctly with **zero silent errors**. It also caught **9 of 9** past incidents before the order was placed, including hidden shipping fees, a missing warranty, split orders and a shipping date misread as the arrival date. The company, the regulation and the suppliers are fictional, and the UI is in Japanese.

**デモ：https://54-252-8-95.sslip.io** （ログイン画面で役割を選ぶだけ。データは毎朝 4 時に作り直します）

> 業務の設定（企業・規程・取引先・案件）はすべて架空です。実在の組織とは関係ありません。

![案件の比較画面：見かけの最安ではなく、総調達コストと優先条件でアオバを推薦](docs/images/compare.png)

## 何が良くなるか

架空の企業「朝凪精密工業」調達部（購買担当 5 人、年間 1,320 件の申請）の課題 4 つに、1 つずつ答えます（[課題の設定](docs/domain/01_company.md)）。

| 課題 | いま | このアプリで | 結果 |
|---|---|---|---|
| ① 読む | 形式のばらばらな見積を探して転記（1 件 12 分） | AI が値ごとに原本の引用を付けて読み、引用が原本にあるか・計算が合うかをコードが確かめる。怪しい値は「要確認」で人へ | 生成した見積 100 通で主要項目 **100/100**、**黙った誤り 0**。1 通 約 3 秒・約 0.5 円 |
| ② 判定・選定 | 見積金額だけで比べ、送料・保証の計上漏れや規程の除外を見落とす（差し戻しの 81% がここと③） | 総調達コストと規程 14 ルールを**プログラム**で計算し、推薦も決定論で出す | 生成データ 43 案件で判定・推薦まで **43/43**。基準案件のゴールデンテストは全件一致 |
| ③ 書く | 選定理由・非選定理由の文章（1 件 20 分） | エージェントが**事実の一覧**だけを使って書き、本文の数字・日付・社名をすべてコードが照らす | 事実にない記述のすり抜け **0**。「それでもよい理由」は事実にないので書かずに人へ（設計どおり） |
| ④ 防ぐ | 過去の失敗 9 件は、どれも発注後まで気づけなかった | 同じ状況を再現し、発注の前に止める | **9/9**（判定だけ・原本から読み取っても） |

作業時間は画面で実測しています（As-Is は担当者の主観で 1 件 80 分）。結果は測り終えてからここに載せます。

評価のまとめは [docs/eval/summary.md](docs/eval/summary.md)、使ったモデルの比較は [docs/eval/m7-models.md](docs/eval/m7-models.md) にあります。

## 画面

| 見積の確認 | 決裁者（スマホ・ダーク） |
|---|---|
| ![原本と読み取った値を並べる。値ごとに原本の引用](docs/images/review.png) | ![決裁者のホーム](docs/images/mobile-approver.png) |

- **案件のワークスペース**：比較表と「選定と申請書」のパネルを 1 画面に並べ、下の操作バーがいまやることを 1 文で示します。
- **見積の確認**：原本（Excel・PDF・画像・メール）と読み取った値を並べ、値ごとの引用を原本の中で示します。確定は人です。
- **申請書**：本文の文ごとに根拠の番号が付き、押すと事実が開きます。「簡潔に」「納期の根拠を先に」などの指示や差し戻しコメントで直し、差分で採否を選べます。
- **メール**：見積依頼・照会を仕入先に送り、返信の添付を自動で取り込みます。照会の回答は AI が読み、値を引用と照らしてから補います。
- **通知・ホーム・監査**：ロールごとのホーム、リアルタイムの通知、誰がいつ何をしたかの記録、マスタを直す前の影響の確認。決裁者はスマホで承認できます。

デモの流れは [docs/demo.md](docs/demo.md)（5 分版と 15 分版の台本）にあります。

## すぐに動かす

Docker があれば、次の 1 行で全体が起動します。

```bash
docker compose up -d --build
```

http://localhost:8080 を開き、ログイン画面の「デモ用アカウント」から選んでください（共通パスワード `kobai-demo`）。
購買担当・決裁者・依頼者・システム管理者の 4 つのロールがあり、タブごとに別のアカウントで開けます。

- **API キーなし**でも動きます。デモの案件は、記録済みの読み取り・下書き（`domain/replays/`）で最後まで流れます。新しい原本だけが人の入力になります。
- 新しい原本を実際に読ませるには、`backend/.env` に `GEMINI_API_KEY` を入れます。1 日の上限額（推定、既定 100 円）の中でだけ API を呼び、同じ原本は二度と呼びません。
- 仕入先とのメールはすべて手元の Mailpit（http://localhost:8025）に届き、外には一通も出ません（宛先はすべて `*.example.jp`）。仕入先の返信は「デモ ＞ 仕入先シミュレータ」が代わりに書きます。

## 仕組み

```
見積の原本 ─▶ 前処理（9 形式 → テキスト・表・画像）─▶ AI：値と引用 ─▶ コード：引用の照合・計算の整合 ─▶ 人：確定
                                                                                   │
案件・マスタ・規程 ──────────────────────────────────────────▶ 判定エンジン（14 ルール・総調達コスト・推薦）
                                                                                   │
                                          事実の一覧（F1, F2, …）─▶ AI：申請書 ─▶ コード：全数照合 ─▶ 提出 ─▶ 決裁
```

- **AI は読む・書くだけ**。推薦も決裁ルートもプログラムが出し、AI の出力はすべて原文と条文までたどれます。
- **AI に自己評価させない**。読み取りは引用が原本に実在するか・単価×数量が合うかを、申請書は数字・日付・社名が事実の一覧にあるかを、コードが確かめます。
- **止まるべきところで止まる**。「見積 1 社でもよい理由」など事実にない判断は、AI は書かずに記入欄を残します。
- 使うモデルは用途ごとに、同じ評価データで比べて決めています（[比較の詳細](docs/eval/m7-models.md)）。

| 用途 | Gemini Flash-Lite（既定） | Gemini Flash | DeepSeek Flash |
|---|---|---|---|
| 見積の読み取り（生成 100 通 × 2 回・基準 24 通） | 全問正答、黙った誤り 0、3.1 秒・0.51 円/通 | 黙った誤り 1、17.8 秒・1.77 円/通 | 全問正答、黙った誤り 0、3.5 秒・0.35 円/通 |
| 申請書（指示での直し 31 回：従った・範囲の外を変えなかった） | 30/31・30/31、5.4 秒 | 28/31・31/31、15.8 秒 | 27/31・31/31、2.0 秒 |
| 照会の回答（12 件） | 12/12 | 12/12 | 12/12 |

## 構成

```
frontend/   React 19 + TypeScript + Vite、TanStack Router / Query、Tailwind CSS v4
backend/    FastAPI + SQLAlchemy 2（非同期）+ Alembic、PostgreSQL 16
domain/     業務設定の唯一のデータ源（YAML）。シード・判定・評価はここから作る
docs/       設計文書と評価
deploy/     Caddy（HTTPS・配信）、PostgreSQL の初期化
```

- API の型は FastAPI の OpenAPI から画面側へ自動生成し、CI で生成物のずれを検出します。
- 通知は PostgreSQL の `LISTEN/NOTIFY` から Server-Sent Events で画面へ流します。
- デモデータは基準日（2026-10-01）の世界で作り、投入時に**営業日の数を保ったまま**当日へ写します。祝日に当たらず、判定結果も変わりません。
- 仕入先の納期遵守率と科目別の執行額は、2 年分の発注履歴（約 2,500 件）から計算した値が業務設定の数字と一致するように生成しています。

## 開発

必要なもの：Docker、[uv](https://docs.astral.sh/uv/)、Node.js 24

```bash
make db     # PostgreSQL と Mailpit（手元だけのメールサーバ）を起動
make api    # API（:8000）。マイグレーションとシードも行う
make web    # 画面（:5173）
make sim    # 仕入先シミュレータ（:8100、画面は /simulator）
make demo-mail-reset  # メールのデモ（見積依頼・照会）を最初からやり直す
make test   # テスト
make lint   # 静的検査
(cd frontend && npm run e2e)  # スマホで決裁を最後まで通す（承認待ちが 1 件あるとき）
```

API の仕様は http://localhost:8000/api/docs で見られます。

### 評価を走らせる

記録済みの応答で走らせれば費用は 0 円です（CI でも毎回走ります）。`--mode live` で実際に API を呼びます。

```bash
cd backend
uv run python -m app.eval.extraction --mode replay  # 基準案件・異常系の原本 24 通
uv run python -m app.eval.generated --oracle        # 生成した見積 100 通（理想の読み取り手で、生成器と採点を確かめる）
uv run python -m app.eval.incidents                 # 過去事例 9 件
uv run python -m app.eval.drafting --mode replay    # 申請書の下書きと修正
uv run python -m app.eval.inquiry                   # 照会の回答 12 件
uv run python -m app.eval.models_report             # モデル比較の表
uv run python -m app.seed.measure                   # 作業時間の実測に使う案件を作る
```

## ドキュメント

- [業務ドメインの設定](docs/domain/README.md)：企業、購買管理規程、マスタ、ルールカタログ、基準案件、過去の失敗事例
- [開発計画と決定事項](docs/plan.md)
- 設計：[M3 見積の取り込みと LLM 層](docs/m3_ingest.md) · [M4 申請書エージェントと決裁](docs/m4_application.md) · [M4b 案件のワークスペース](docs/m4b_workspace.md) · [M5 メール](docs/m5_mail.md) · [M6 運用](docs/m6_operations.md) · [M7 評価](docs/m7_evaluation.md)
- 評価：[まとめ](docs/eval/summary.md) · [読み取り](docs/eval/m3-extraction.md) · [申請書](docs/eval/m4-drafting.md) · [メール](docs/eval/m5-mail.md) · [過去事例と異常系](docs/eval/m7-incidents.md) · [モデル比較](docs/eval/m7-models.md)
- [デモ台本](docs/demo.md)
