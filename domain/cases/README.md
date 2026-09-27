# 基準案件データの書式

1 ファイル = 1 案件。`docs/domain/05_cases.md` の内容を、判定エンジンのゴールデンテストと見積原本の生成器が読める形にしたもの。

## 主なフィールド

```yaml
case_no: REQ-2026-0512
status: collecting            # 基準日時点の状態（下の一覧）
request:                      # 購買依頼書
  requirements:               # 必須条件（id はこの案件の中で一意）
    - {id: warranty, text: 3 年オンサイト保証（翌営業日対応）}
quotes:
  - id: Q-0512-02
    lines: [...]              # 明細（単価・数量・記載金額）
    stated_subtotal: 2040000  # 見積書に書かれた小計（誤記もそのまま）
    shipping: {mode: separate, amount: 15000}
    delivery: {kind: shipment, date: 2026-10-14}
    requirements: {warranty: "option:ext-warranty"}
    options: [...]
    document: {...}           # 原本の生成器への指示（わな・営業文言など）
expected: {...}               # 正解
```

### 値の一覧

| フィールド | 値 |
|---|---|
| `status` | `received` 受付 / `collecting` 見積回収中 / `comparing` 確認・比較中 / `approved` 承認済み |
| `shipping.mode` | `included` 込み / `separate` 別途（`amount`）/ `free_over` 一定額以上無料（`threshold`）/ `unspecified` 記載なし |
| `delivery.kind` | `arrival` 着荷日 / `shipment` 出荷日 / `unspecified` 記載なし・「別途相談」 |
| `requirements.<id>` | `base` 本体で充足 / `option:<option id>` オプションで充足 / `unsatisfiable` 充足不可 / `unknown` 不明 |
| 判定結果 | `pass` / `warn` / `fail` / `missing` / `out_of_scope` / `na`（対象外のルール） |

`expected.quotes.<id>.findings` には、見積レベルの全ルール（R-A5、R-B1〜B9）の結果を書く。
