# 過去事例の再現案件（docs/domain/06_incidents.md、docs/m7_evaluation.md §3.2）

I-01〜I-09 と同じ型の案件。評価専用で、デモのデータには入れない。
書式は基準案件（domain/cases）と同じで、次を足す。

```yaml
incident: I-01                 # 06_incidents.md の事例
related: []                    # 分割発注（R-A4）の合算相手（決裁済みの同種案件）
detect:                        # 「発注前に止まった」とみなす条件（すべて満たすこと）
  checks:                      # 判定の結果
    - {quote: Q-9101-01, rule: R-B8, result: [fail]}   # quote を省くと案件の判定
  trap: Q-9101-01              # 見積金額だけで比べると選ばれていた見積。推薦されないこと
  recommended: Q-9101-02       # 推薦されるべき見積（省略可）
  tier: T2                     # 決裁区分（省略可）
  totals: {Q-9108-01: 196000}  # 総調達コスト（省略可）
```
