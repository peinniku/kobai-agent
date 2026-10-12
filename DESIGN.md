---
name: 購買稟議アシスタント
description: 規程・コスト・依頼の優先を量り、推薦 1 社とその理由を渡す購買稟議の作業画面
colors:
  accent: "#2f5bd3"
  accent-hover: "#264bb4"
  accent-ink: "#2448b0"
  accent-soft: "#edf2ff"
  accent-line: "#c9d6fb"
  on-accent: "#ffffff"
  frame: "#e8ebf0"
  nav-ink: "#4b5264"
  nav-ink-strong: "#141824"
  nav-active: "#ffffff"
  nav-hover: "rgba(255, 255, 255, 0.55)"
  nav-line: "#d3d8e2"
  pass: "#1e8e5a"
  pass-ink: "#17784b"
  pass-soft: "#e6f4ec"
  warn: "#c98311"
  warn-ink: "#8f5d0a"
  warn-soft: "#fbf1dd"
  fail: "#d5473f"
  fail-ink: "#b3342d"
  fail-soft: "#fce9e7"
  info: "#6e56cf"
  info-ink: "#5b45b8"
  info-soft: "#efecfb"
  bg: "#f2f4f7"
  panel: "#ffffff"
  panel-2: "#f8f9fb"
  sunken: "#eceef3"
  ink: "#141824"
  ink-2: "#4b5264"
  ink-3: "#697084"
  line: "#e4e7ee"
  line-2: "#d3d8e2"
  focus: "#2f5bd3"
  on-ink: "#ffffff"
typography:
  headline:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "24px"
    fontWeight: 600
    lineHeight: "32px"
    letterSpacing: "-0.01em"
  figure:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "24px"
    fontWeight: 600
    lineHeight: "28px"
    letterSpacing: "-0.01em"
    fontFeature: "tnum"
  metric:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: "26px"
    fontFeature: "tnum"
  title:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 600
    lineHeight: "24px"
  body:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "13.5px"
    fontWeight: 400
    lineHeight: "21px"
  label:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 500
    lineHeight: "18px"
  caption:
    fontFamily: "Geist Variable, LINE Seed JP, Hiragino Sans, Yu Gothic UI, system-ui, sans-serif"
    fontSize: "11px"
    fontWeight: 500
    lineHeight: "16px"
  mono:
    fontFamily: "Geist Mono Variable, ui-monospace, SFMono-Regular, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: "18px"
    fontFeature: "tnum"
rounded:
  sm: "5px"
  md: "7px"
  lg: "10px"
  xl: "14px"
  full: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  2xl: "24px"
  gutter: "32px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    typography: "{typography.body}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-primary-hover:
    backgroundColor: "{colors.accent-hover}"
    textColor: "{colors.on-accent}"
  button-secondary:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-secondary-hover:
    backgroundColor: "{colors.panel-2}"
  button-ghost:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-ghost-hover:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink}"
  button-sm:
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "0 10px"
    height: "28px"
  recommend-badge:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px"
    height: "24px"
  priority-chip:
    backgroundColor: "{colors.accent-soft}"
    textColor: "{colors.accent-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px"
    height: "24px"
  verdict-pill-pass:
    backgroundColor: "{colors.pass-soft}"
    textColor: "{colors.pass-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px 0 6px"
    height: "24px"
  verdict-pill-warn:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px 0 6px"
    height: "24px"
  verdict-pill-fail:
    backgroundColor: "{colors.fail-soft}"
    textColor: "{colors.fail-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px 0 6px"
    height: "24px"
  verdict-pill-missing:
    backgroundColor: "{colors.info-soft}"
    textColor: "{colors.info-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px 0 6px"
    height: "24px"
  status-badge:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink-2}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px 0 8px"
    height: "24px"
  status-badge-strong:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.on-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.full}"
    padding: "0 10px 0 8px"
    height: "24px"
  tag:
    backgroundColor: "{colors.panel-2}"
    textColor: "{colors.ink-2}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "0 6px"
    height: "22px"
  card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.xl}"
    padding: "20px"
  reason-note:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    padding: "12px 14px"
  compare-column-recommended:
    backgroundColor: "{colors.accent-soft}"
    rounded: "{rounded.lg}"
    padding: "12px"
  segmented:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink-3}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "2px"
  segmented-selected:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0 12px"
    height: "28px"
  tooltip:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.on-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "8px 10px"
  nav-item:
    textColor: "{colors.nav-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    padding: "0 10px"
    height: "36px"
  nav-item-active:
    backgroundColor: "{colors.nav-active}"
    textColor: "{colors.nav-ink-strong}"
    shadow: "{shadows.card}"
---

# Design System: 購買稟議アシスタント

<!-- 出典：frontend/src/styles/app.css（トークン）、styles/fonts.ts、components/ui/*、components/shell/*、routes/cases/compare/{Recommendation,QuoteTable,TradeoffChart}.tsx、routes/cases/CaseDetailPage.tsx、routes/DashboardPage.tsx、routes/cases/next.tsx、.impeccable/review/ の出荷スクリーンショット。見出しは DESIGN.md 仕様の正準名（英語）のまま、本文は日本語。前版（墨の主要ボタン・条文番号の画面表示・ヘアラインのみのパネル）はユーザーが退けたため置き換えた。 -->

## Overview

**Creative North Star: "The Weighed Recommendation"（量った末の推薦）**

システムは規程・コスト・依頼の優先を量り、購買担当に推薦 1 社とその理由を手渡す。画面が見せるのは購買担当が実際に判断する 4 つだけ：予算に対する総調達コスト、希望納期に対する着荷、仕入先の状態、必須条件。規程の検査を並べたチェックリストは主役にしない。問題は平易な言葉で、問題のある場所にだけ出る。

世界は冷たく明るい。冷たいグレーの地に、柔らかい影を落とす白いカードが載り、画面の外枠（`frame`）は地より一段沈んだ灰で、サイドバーはその上に地を持たずに載る。本文は外枠から一段浮いた角丸の面（デスクトップ）に収まる。藍の 1 色が製品の声で、ロゴ、主要操作、推薦、優先の印に使う。判定の 4 色（緑・琥珀・赤・菫）は注意が要る所にだけ、薄く塗ったセルかチップとして現れ、必ず固有の記号の形と対になる。

密度は高いが、表の中の順位は太さと濃淡、そして推薦列の藍の下地で付ける。動きは短く静か：押すと縮み、ポップオーバーは引き金から開き、スマホのメニューは左から滑り出る。ライト優先で、同じ規則に従うダークテーマを持つ（`[data-theme="dark"]`、値は `app.css` と sidecar の `themes.dark`）。

**Key Characteristics:**
- 藍（accent）は製品の色：ロゴ、主要操作、推薦、優先の印。
- 沈んだ外枠の上に、地を持たないサイドバーと、一段浮いた角丸の本文面。現在地だけが白い面で浮く。
- 冷たいグレーの地に、柔らかい影（`shadow-card`）の白いカード。
- 判定の 4 色は問題のある所にだけ、記号の形と一緒に。適合の行を並べない。
- 条文番号は画面に出さない。行ラベルのツールチップにだけ置く。
- 数字は常に等幅（tabular）。Geist Mono は案件番号・品目コード・発注番号などの ID だけ。
- 和文は文節で改行し、禁則は strict。
- 動きは短い ease-out と押下の縮み。低モーション設定を尊重する。

## Colors

冷たい中立の地、一段沈んだ外枠、白いカード、藍の 1 声。判定の 4 色は注意のためだけに取っておく。

### Primary
- **Indigo / 藍**（`accent`）：製品の色。ロゴの角丸、主要ボタンの塗り、「推薦」バッジ、トレードオフ図の推薦点、アバター、メーターの既定の棒。ホバーは `accent-hover`、藍の上の文字は `on-accent`。
- **Indigo Ink**（`accent-ink`）：藍の文字。優先チップ、「すべて見る」などのリンク、図の優先軸のラベルと推薦の社名。
- **Indigo Wash**（`accent-soft`）：推薦列の下地、優先チップ、工程件数のうち案件がある段。
- **Indigo Edge**（`accent-line`）：スマホの推薦カードの枠。

### Secondary（外枠とサイドバー）
- **Frame / 外枠**（`frame`）：窓全体の地。サイドバーとスマホのドロワーはこの上に直接載る（`nav-bg` は透明）。ダークでは地より暗い `#090b10`。
- **Nav Ink**（`nav-ink`）：サイドバーの項目・肩書き・件数。グループ名は 75% に落とす。
- **Nav Ink Strong**（`nav-ink-strong`）：製品名・ユーザー名・現在地とホバーの文字。
- **Nav Active**（`nav-active`）：現在地の下地。ライトは白に `shadow-card`、ダークは `#1b2130`。
- **Nav Hover**（`nav-hover`）：ホバーの下地（白の 55%、ダークは白の 5%）。
- **Nav Rule**（`nav-line`）：サイドバー内の区切り線。

### Tertiary（判定の 4 色）
各判定は 3 段：記号と棒に使う本色、文字に使う `-ink`、セル・チップ・注記の下地に使う `-soft`。
- **Pass Green / 適合**（`pass`・`pass-ink`・`pass-soft`）：丸にチェック。表の中では記号も色も出さない（静かなのが適合）。
- **Warn Amber / 要確認**（`warn`・`warn-ink`・`warn-soft`）：角を丸めた三角に感嘆符。要確認のセル、「申請書に理由を書くこと」の枠。
- **Fail Red / 不適合**（`fail`・`fail-ink`・`fail-soft`）：角丸の四角にバツ。規程の対象外も同じ。予算超過のセル、「除外」の状態、図の予算線と希望納期線、超過範囲。
- **Needs-Info Violet / 情報不足**（`info`・`info-ink`・`info-soft`）：点線の輪に中心の点。回答待ちのセル、「推薦を保留」、図の未着の点（点線の輪）。

### Neutral
- **Cool Ground / 地**（`bg`）：アプリ全体の背景、上部バー（80% 透過＋ぼかし）。
- **Card White / 面**（`panel`）：すべてのカード、入力欄、セグメントの選択下地。
- **Card Tint**（`panel-2`）：カードの中の一段沈んだ区画（推薦カード右の図、経過、事実のタイル）、行ホバー、タグ。
- **Sunken**（`sunken`）：セグメントとメーターの溝、スケルトン、ゴーストボタンのホバー、「候補」の状態、中立の次の一手。
- **Ink / Ink 2 / Ink 3**（`ink`・`ink-2`・`ink-3`）：本文／二次文字／ラベル・単位・メタ・ID。`ink` はツールチップの地と、承認待ち・承認済みの状態バッジの塗りにもなる（その上は `on-ink`）。
- **Hairline / Hairline Strong**（`line`・`line-2`）：カード内の区切りと表の行線／入力欄・セカンダリボタン・状態バッジの枠、図の軸、スクロールバー。
- **Focus**（`focus`）：キーボードフォーカスの輪（2px、2px 離す）、選択範囲（22% 混色）、入力キャレット。ライトでは藍と同値。

### Named Rules
**The One Indigo Rule.** 藍は製品・操作・推薦・優先のためにある。判定や状態の意味を藍に持たせない。1 画面の藍の塗りは主要ボタンと「推薦」バッジ程度にとどめ、広い面は `accent-soft` で受ける。

**The Attention-Only Verdict Rule.** 判定色は注意が要る所にだけ出す：要確認・不適合・情報不足のセルを `-soft` で薄く塗り、記号を添える。適合は色も記号も出さない。適合の記号を行に並べた「チェックの列」は作らない。

**The Shape-Twin Rule.** 判定色は必ず判定の記号（丸チェック・三角・角丸四角バツ・点線の輪）と一緒に出す。記号を置けない図では点線の基準線と塗った範囲、点の形（塗り／輪／点線の輪）で手がかりを足す。

**The Neutral Status Rule.** 案件の状態バッジは無彩色（白地・`line-2` 枠・`ink-2`、lucide の線アイコン）。承認待ちと承認済みだけ `ink` の塗りに反転する。判定色も藍も使わない。

## Typography

**Display Font:** Geist Variable（欧文・数字）＋ LINE Seed JP（かな・漢字、400/700）、フォールバック Hiragino Sans, Yu Gothic UI, system-ui
**Body Font:** 同上（1 つのスタックで和欧混植）
**Label/Mono Font:** Geist Mono Variable（案件番号・品目コード・仕入先コード・発注番号・ログイン ID だけ）

**Character:** 幾何的で締まった Geist の数字と、柔らかく読みやすい LINE Seed JP の和文。見出しも本文も同じ家族で、差は太さと大きさだけ。和文フォントは初回描画を止めないよう後から読み込む。

### Hierarchy
- **Headline**（600, 24px/32px, -0.01em）：ページタイトル、推薦カードの仕入先名。案件ページのタイトルは sm 以上で 30px/36px。
- **Figure**（600, 24px/28px, -0.01em, 等幅数字）：比較表の総調達コスト。表で唯一大きい数字。
- **Metric**（600, 18px/26px, 等幅数字）：推薦カードの 4 つの指標、事実のタイル（15px）。
- **Title**（600, 15px/24px）：カード見出し。右に 12px・`ink-3` のメタを並べる。
- **Body**（400, 13.5px/21px）：アプリの基準サイズ（`html` の既定）。推薦の理由文、表のセル、ナビ。
- **Label**（500/400, 12px/18px）：指標のラベル、セルの補足、チップ・バッジ・小ボタン・ツールチップ。
- **Caption**（500, 11px/16px）：表の列頭の状態、「優先」「最安」「最短」の小札、ナビのグループ名。
- **Mono**（Geist Mono, 12px, `ink-3`）：ID 類のみ。

### Named Rules
**The Tabular Figures Rule.** 金額・件数・率・日付は必ず等幅数字（`.num`）。桁が縦にそろわない数字は置かない。

**The Mono-For-IDs Rule.** Geist Mono は機械が振った識別子だけ。条文番号・金額・日付には使わない。条文番号は画面に出さず、比較表の行ラベルのツールチップ（「依頼書の予算額と比べる（第12条）」）にだけ書く。

**The Phrase-Break Rule.** 見出し・段落・リスト・表のセルは `word-break: auto-phrase` と `line-break: strict`。長音や小書きを行頭に送らず、和文を文節で折り返す。

## Layout

窓の地は `frame`。左にサイドバー（開 244px／畳み 64px、幅の変化 200ms・ease-out、⌘\ / Ctrl \ で開閉したときは動かさない）が sticky で画面に貼り付く。右の本文面は lg 以上で上下右に 8px の余白を取り、16px 角・`shadow-card`・`line` の 1px 輪で外枠から浮く。本文面の中は sticky の上部バー（56px、地の 85% 透過＋ぼかし、パンくず。スクロールしたときだけ下に `line` の 1px）と本文（最大 1400px、左右 32px、スマホは 16px、下に 64px）。1024px 未満ではサイドバーが左から出るドロワー（272px）になる。

案件ページは上から：タイトル行（案件番号・状態・部署・担当・希望納期と残り日数）→ 推薦カード（lg 以上で本文と 360px の図の 2 列、図の区画は `panel-2` に `line` の縦線）→ 見積の比較 → 購買依頼と経過（300px）。カード同士の間隔は 20px、カードの内側は 20px（推薦の本文は lg で 24px）。比較表は 768px 以上で表（最小 720px、横スクロール、項目列 160px）、未満では仕入先ごとのカードを縦に積む（ラベル列 6rem）。ホームは本文と 360px の脇列（xl 以上）。

余白は 4px 刻み（Tailwind 既定）。よく使う段は 4・8・12・16・20・24・32px。

## Elevation & Depth

柔らかい影で持ち上げる階層。地（`bg`）の上に白いカードが `shadow-card` で浮き、カードは枠線を持たない。カードの中の区分けは `line` のヘアラインと `panel-2`／`sunken` の濃淡で行う。浮遊する層（ツールチップ・メニュー・ドロワー）だけが深い `shadow-pop` を持つ。

### Shadow Vocabulary
- **Card**（`box-shadow: 0 1px 2px rgb(20 24 36 / 0.04), 0 2px 8px -2px rgb(20 24 36 / 0.06)`）：すべてのカード。推薦・比較・購買依頼・ホームのパネル。
- **Lift**（`box-shadow: 0 1px 2px rgb(20 24 36 / 0.05), 0 4px 12px -4px rgb(20 24 36 / 0.1)`）：セグメントの選択下地、ログインのカード。
- **Pop**（`box-shadow: 0 1px 2px rgb(20 24 36 / 0.06), 0 12px 32px -8px rgb(20 24 36 / 0.2)`）：ツールチップ、アカウントメニュー、スマホのドロワー。

ダークテーマでは同名の影を黒の濃い値に差し替える（Card は 1 段の影だけになる。sidecar 参照）。

### Named Rules
**The Soft-Card Rule.** カードは白地に `shadow-card`、枠線なし。枠だけの白い紙（ヘアラインのみのパネル）には戻さない。色付きの影、ずらした硬い影は使わない。

## Shapes

角は段階的：カード 14px → 比較表の推薦列の上下端・注記の枠・事実のタイル・ナビ項目・セグメントの溝 10px → ボタン・タグ・ツールチップ・セグメントの選択 7px。外側ほど丸く、内側ほど締める。推薦・優先・状態・判定のチップ、次の一手、メーターは完全な丸（pill）。枠は 1px。点線は意味のある所だけ：情報不足の記号の輪、図の予算線と希望納期線、図の未着の点。

**The Nesting Radius Rule.** 入れ子の角は外側より小さく。カード（14px）の中にカードを入れない。中の区画は `panel-2` の下地か 10px のタイルで分ける。

## Components

### Buttons
静かで確かな押し心地。
- **Shape:** やや丸い角（7px）。
- **Primary:** 藍の塗りに白、ホバーで `accent-hover`。高さ 36px・左右 14px・500。1 画面に 1 つ、推薦カードの最下部。
- **Secondary（既定）:** 白の面に `line-2` の枠、ホバーで `panel-2`。
- **Ghost:** 文字だけ `ink-2`、ホバーで `sunken` と `ink`。
- **Small:** 高さ 28px・左右 10px・12px。
- **States:** 色の変化 150ms。押すと 0.97 に縮む（140ms、ease-out、無効時は縮まない）。無効は不透明度 45%。フォーカスは全体共通の輪。
- **Role gating:** まだ動かない操作は、役割が合うときだけ無効の主要ボタンとして置き、横に 12px・`ink-3` で「〜は次のリリースで使えます」と正直に添える。役割が合わなければボタンを出さない。

### Chips
- **推薦 Badge:** 藍の塗りに白、600、24px の pill。比較表の列頭では 20px・11px。
- **Priority Chip:** `accent-soft` に `accent-ink`、lucide のトラック（納期優先）か財布（コスト優先）を添える。表では優先の行ラベルの下に 11px の「優先」。
- **Verdict Pill:** 24px の pill、`-soft` 下地に `-ink` 文字、左に 14px の記号。
- **Status Badge:** 無彩色（The Neutral Status Rule）。
- **Next-Step Chip:** ホームの一覧で次の一手を 1 語で。進められる時は藍の淡色、照会・理由・対象外は該当する判定の淡色、待ちは `sunken`。
- **Tag / 小札:** `panel-2` 下地・`line` 枠・7px。表の「最安」「最短」は白地に `line-2` の ring の 11px pill。

### Cards / Containers
- **Corner Style:** 14px。
- **Background:** `panel`。中の区画は `panel-2`。
- **Shadow Strategy:** `shadow-card`（Elevation 参照）。
- **Border:** なし。区切りは内側の `line`。
- **Internal Padding:** 20px。見出し帯は上 14px・下 8px。

### Inputs / Fields
- **Style:** 白地、`line-2` の 1px 枠、10px 角、高さ 36–40px。スマホでは 15px の文字。
- **Focus:** 全体共通の 2px の輪、キャレットも `focus`。
- **Error:** 入力の下に `fail-soft` の帯と `fail-ink` の文字、不適合の記号を先頭に。

### Navigation
- **Sidebar:** 地を持たず `frame` に載る。最上段にロゴ（重なった 3 枚の見積。奥の 2 枚は藍の 22%、手前の 1 枚だけ藍の実色で「並べた中から選んだ 1 社」を表す。容れ物の枠もグラデーションも持たない。色は `currentColor` でテーマの `accent` に従う）と製品名・会社名、その右に開閉ボタン（ツールチップに ⌘\ / Ctrl \）。畳むとロゴの下に開閉ボタン。項目は 14px・`nav-ink`、高さ 36px、8px 角、17px の lucide 線アイコン。「案件」の右に進行中の件数。ホバーは `nav-hover`、現在地は `nav-active` の面に `shadow-card`、文字は `nav-ink-strong`・500。最下段にアバター（`accent-soft` に `accent-ink` の頭文字、`accent-line` の輪）のアカウントメニュー（上に開く白いポップオーバー、テーマ切り替えとログアウト）。
- **Mobile:** 上部バーのメニューボタンから `frame` の地のドロワー（左から滑り出る）。オーバーレイは `ink` の 25%。

### Tooltip
`ink` の地に `on-ink`、12px/18px、7px 角、Pop 影、引き金から 6px。最初は 250ms 待ち、続けて隣に移ると待たずに出る（400ms 以内）。比較表の行ラベルでは根拠（条文番号を含む）をここに出す。

### Recommendation Card（推薦カード）
案件ページ最上段。左の本文：「推薦」バッジ＋優先チップ → 仕入先名（Headline）→ 一行の理由（優先と、最安との差額を含む）→ 4 つの指標（総調達コスト＋「最安 +N円」／着荷予定＋希望納期との差／予算＋残り（超過なら `fail-ink`）／決裁＋決裁者）→ `warn-soft` の枠に要確認の記号と「申請書に理由を書くこと」、琥珀の点の箇条 → 役割で出し分けた主要操作と「次のリリースで使えます」の注記。右は `panel-2` の区画に「コストと納期」の図。保留のときは情報不足の「推薦を保留」チップと待っている仕入先、対象外のときは不適合の記号と一文だけ。

### Cost-vs-Delivery Chart（コストと納期）
縦に総調達コスト、横に着荷日の散布図。予算線と希望納期線は `fail` の点線、その先の範囲を `fail-soft` で薄く塗る。推薦の点は藍の塗りに淡い藍の輪、候補は `ink-2`、除外は `fail` の輪、未着は `info` の点線の輪。依頼の優先に当たる軸のラベルだけ `accent-ink` の太字で「（優先）」と示す。数字は表で読めるので、図は位置関係だけ。

### Quote Comparison Table（見積の比較）
仕入先を列に、購買担当が見る 5 行（総調達コスト・予算・着荷予定・仕入先・必須条件）＋「その他」を行に並べる。行ラベルは lucide アイコン（`ink-3`）と 13.5px の `ink-2`。列頭に状態（推薦＝藍／候補＝`sunken`／回答待ち＝`info-soft`／除外＝`fail-soft`）、社名、見積の形式か除外の理由。推薦列は上から下まで `accent-soft` で塗り、上下の端を 10px で丸める。推薦以外の列で要確認・不適合・情報不足のセルだけ判定の `-soft` で塗り、記号を添える。適合のセルは無地で記号なし。スマホでは仕入先ごとのカード（推薦は `accent-line` の枠と `accent-soft`）。

### Segmented（切り替え）
`sunken` の溝（10px 角、内側 2px）に白い選択下地（7px 角、Lift）が 200ms・ease-out で滑る。項目は高さ 28px・12px・500。← → キーで移動（radiogroup）。案件一覧の進行中／完了の切り替えに使う。

### Meter
高さ 6px の pill、溝は `sunken`、棒は既定で藍。閾値を割ったとき（予算超過・納期遵守率の基準割れ）だけ `fail`、`ink-2` の縦線で基準を示す。

### Motion
- 既定のイージングは `ease-out`（`cubic-bezier(0.23, 1, 0.32, 1)`）。色の変化 150ms、押下 140ms・0.97。
- ツールチップとポップオーバーは引き金の位置を原点に、0.96 と透明から 150ms で開く。続けて出すツールチップは 0ms。
- ドロワーは 260ms（`cubic-bezier(0.32, 0.72, 0, 1)`）で左から出て、180ms で戻る。オーバーレイは 200ms／160ms のフェード。
- サイドバーの幅とセグメントの選択下地は 200ms・ease-out。
- サイドバーの現在地の白い面は、項目の間を 260ms・ease-out で滑る（初回表示と開閉の直後はその場に置く）。
- 画面が替わったとき（パスの変化のみ。絞り込みやタブでは動かさない）本文が 6px 下から 220ms で入る。読み込み後に差し替わる中身は 220ms で溶け入る。
- 量の棒（予算の消化・納期遵守率）は 0 から 700ms で伸びる。月別の発注の棒は下から 560ms で、月ごとに 30ms ずらす。
- コストと納期の図の点は 0.4 倍から 420ms で着き、1 点ごとに 70ms ずらす。推薦の点だけ、一度だけ輪が広がる（900ms、320ms 遅れ）。繰り返さない。
- テーマの切り替えは View Transitions で画面全体を 240ms で溶かす（非対応ブラウザでは即時）。
- **申請書が書かれていく（この画面の見せ場）**：エージェントの文章は届き方に関係なく 1 コマずつ一定の速さで流れる（直近に届いている速さに合わせ、遅れは 0.9 秒で取り戻す。最低 90 字/秒）。欄は届いた順に 1 つずつ書き、キャレットは常に 1 つ。最後の 14 文字は乾いていないインクのように薄く、根拠の番号は閉じてから 300ms で小さく弾んで現れる。キャレットは書いている間は点灯、次を待つ間だけ点滅。書いている欄は本文の 62% の高さに保つように送り、利用者が自分でスクロールしたら追わない。流れ終わってから保存された版へ切り替える（いったん古い本文に戻らない）。
- **骨組みが変わるとき**（申請書を広げる・戻す、右がメールから申請書へ、下書きを始める）は React の `ViewTransition`：申請書のパネル（`ws-pane`）は今の位置と大きさから 380ms（`cubic-bezier(0.32, 0.72, 0, 1)`）で形を変えて移り、比較（`ws-main`）は左へ 12px 退いて消える。中身は引き伸ばさず左上に合わせて溶け合わせる。下書きを始めると、補足の画面の「発注先」の要約が申請書の「一 選定の内容」へ形を変える（`selection-card`）。データで骨組みが変わるときは `useDeferredValue` で遷移として描く。
- 段階の印：段が進むと、つなぎの線が左から 500ms で満ち、その後に下地が替わる（150ms 遅れ・300ms）。見ている間に済んだ段だけ、チェックが 0.3 倍から現れる。
- 操作バー：次にやることが替わると、文と主な操作が 6px 下からにじみを取りながら 300ms で入れ替わる。点の色は 300ms で移る。
- 新しく現れた知らせ・案・照会の回答・替わった推薦は 4px 下から 280ms（`reveal`）。採用した・直した欄は藍の下地が 1.3 秒で引き、どこが変わったかを残す（`settle`）。状態と版の札は替わると 3px 上から入る。
- 事実の一覧（並べた状態）は `grid-template-rows` で 0 から中身の高さへ 300ms で開く。スマホの「比較・選定／申請書」の下地は 200ms で滑り、出てきた側は 220ms で溶け入る（全面の重ね合わせはしない）。
- キーボードの開閉（⌘\）は動かさない。
- `prefers-reduced-motion` ではすべての遷移とアニメーションを 1ms にする（`data-motion="essential"` を除く）。

## Do's and Don'ts

### Do:
- **Do** 主要操作は藍の塗り（`accent`）で、1 画面に 1 つにとどめる。
- **Do** 推薦は藍で示す：「推薦」バッジ、比較表の `accent-soft` の列、図の藍の点。優先はチップと「優先」の小札と図の軸ラベルで。
- **Do** 判定は問題のある所にだけ、`VerdictGlyph` の記号と対の色（`-soft` の下地、`-ink` の文字）で出す。
- **Do** カードは白地・14px 角・`shadow-card`、中の区分けは `line` と `panel-2` で。
- **Do** 金額・件数・日付は等幅数字。Geist Mono は ID だけ（`ink-3`、12px）。
- **Do** 条文などの根拠は行ラベルのツールチップに置く。
- **Do** まだ使えない操作は、無効のボタンに「次のリリースで使えます」を添えて正直に見せる。
- **Do** 見出し・段落・表のセルに `word-break: auto-phrase` と `line-break: strict` を効かせる。
- **Do** 操作への反応は `ease-out` で 260ms 以下に収める。量や順位を読ませる図の入りだけは 700ms まで許す。いずれも一度きりで、低モーション設定を尊重する。

### Don't:
- **Don't** 条文番号を画面に出さない。
- **Don't** 適合の記号を行に並べたチェックリストを主役にしない。判定色を状態・種別・装飾に使わない。
- **Don't** 判定を色だけで伝えない（記号・点線の基準線・点の形のどれかを添える）。
- **Don't** 見積金額と総調達コストの切り替えを置かない。比べる金額は総調達コストだけ。
- **Don't** 白い紙に黒い文字だけの画面（枠線だけのパネル、影も色もない）に戻さない。
- **Don't** 状態バッジに色を付けない。強調が要るのは承認待ち・承認済みの `ink` の反転だけ。
- **Don't** 判定色やグラデーションのボタン、紫〜青のグラデーション、ネオンのダーク表現を持ち込まない。
- **Don't** カードの中にカードを入れない。
- **Don't** 注意を引くための動き（跳ねる・揺れる・長いフェード）を足さない。
