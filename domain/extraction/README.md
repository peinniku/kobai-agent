# 抽出だけを確かめる原本（異常系）

`docs/m3_ingest.md` §2.3。案件とは切り離し、「この原本からはこの事実が読めるべき」という正解だけを持つ。

```yaml
id: X-01
title: 税込表示のみ
case: REQ-2026-0536        # 宛先・単位・必須条件を借りる案件（判定はしない）
quote: {...}               # 案件 YAML の見積と同じ形。値は正解（税抜・円）
expect:
  review: [tax_basis]      # 「要確認」になるべき項目
  tax_basis: included      # 正解の上書き（書かれ方そのものについての正解）
```

見せ方の指示（`quote.document`）：

| キー | 値 | 意味 |
|---|---|---|
| `tax_display` | `included` | 金額を税込でだけ書く（正解の税抜に 1.1 を掛けた値） |
| `date_style` | `wareki` | 日付を和暦（令和）で書く |
| `fullwidth` | `true` | 数字を全角で書く |
| `currency` | `USD` | 米ドル建てで書く（金額はドル） |
| `unit` | 文字 | 依頼書と違う単位で書く |
| `conditions_sheet` | `true` | Excel：納期・有効期限・備考を別シートに置く |
| `scan_quality` | `poor` | スキャン：傾き・にじみ・点を強く |
