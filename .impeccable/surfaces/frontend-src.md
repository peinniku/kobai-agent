---
version: 1
slug: "frontend-src"
primary_target: "frontend/src"
related_targets: []
---

# Surface brief: product app (frontend/src)

Scope: the whole signed-in application and login. Visitor mode: **Operate**. Design for the buyer doing daily work, not for a demo audience: no marketing copy, no explanatory captions that restate what the UI shows.
Audience/job: buyers compare quotes and prepare applications at a desk; approvers decide on a phone. Japanese UI, light and dark themes. User-rejected looks: traditional enterprise, template SaaS, flashy motion, dark neon tech, and (2026-09-27 round 2) "white paper with black text" — plain backgrounds with text only, rows of check glyphs, article numbers on screen.
Memorable moment (user-chosen): the quote comparison.

## Direction contract

THESIS: The system weighs regulation, cost and the request's priority and hands the buyer one recommendation with its reasons; the comparison shows only what a buyer judges — total cost vs budget, arrival vs desired date, supplier standing, required conditions — with problems called out in plain words. Refuses a checklist of rules as the primary view and refuses a raw quote-amount toggle (the total is the only amount that matters).

OWN-WORLD: Cool light ground (#F2F4F7) with white cards on soft shadows; a recessed frame (#E8EBF0) carries a ground-less sidebar while content sits on an inset rounded panel; indigo-blue accent (#2F5BD3) for brand, primary actions and the recommendation; four verdict colours (green/amber/red/violet) with distinct glyph shapes appear only where something needs attention, as tinted cells or chips. Geist + LINE Seed JP, tabular numerals, lucide icons on row labels.

STORY: The buyer opens a case, reads the recommendation (supplier, reason including priority and premium over the cheapest, total, arrival slack, budget room, approver), sees where every quote sits on cost vs delivery, scans the comparison table for tinted problem cells, and knows what to write in the application.

FIRST VIEWPORT: Case page at 1440: title row with status; recommendation card (accent 推薦 + priority chip, supplier, one-line reason, four metrics, amber "申請書に理由を書くこと" box, primary action) beside a cost-vs-delivery chart; then the comparison table with suppliers as columns (recommended column tinted) and five labelled rows plus その他.

FORM: grounded candidate 4 of 7 (seed 21fe67b5), revised with the user's corrections after the first finish; carried forward: glyph-shaped verdicts, one-size dense table, role-aware action with an honest not-yet note.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
