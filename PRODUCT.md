# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **購買担当（buyer）**: runs the whole purchase case at a desktop computer — receives a purchase request, sends RFQs, collects supplier quotes in mixed formats (Excel, PDF, mail body, Word, scans, English), compares total procurement cost, checks the purchasing regulation, picks a supplier, and writes the purchase application. Spends long stretches in the case/comparison screens.
- **決裁者（approver, 4 tiers）**: reviews and approves or returns applications, frequently on a phone between other work. Needs the decision, the numbers, and the reasons at a glance.
- **依頼者（requester）**: checks the status of their department's requests.
- **システム管理者（admin）**: accounts, audit, system status.
- **Secondary audience (equal weight)**: interviewers and engineers opening the public demo on a laptop or phone, who must understand the product's value and walk the full flow within minutes without prior domain knowledge.

## Product Purpose

Help indirect-materials buyers compare supplier quotes on true total cost, catch regulation violations and missing information before ordering, and produce a well-grounded purchase application — while leaving the final choice and approval to people. Success: a buyer finishes a case faster and with fewer returns; an approver can decide confidently from a phone; a first-time demo visitor gets it quickly.

## Positioning

Work is split by its nature: AI reads messy quotes and drafts text; deterministic code computes totals and applies the regulation; people decide and approve. Every AI-extracted number and every rule finding is traceable to the source document and the regulation article. When information is missing, the system holds its recommendation and runs a supplier-inquiry loop instead of guessing.

## Operating Context

- Fictional company 朝凪精密工業 (all data fictional; `docs/domain/`). Regulation: 購買管理規程 (21 articles), rules R-A1–A5, R-B1–B9, R-C1, R-D1.
- Case lifecycle: 受付 → 見積回収中 → 確認・比較中 (→ 仕入先照会中) → 申請書作成中 → 承認待ち → 承認済み / 差し戻し / 取下げ / 対象外.
- Mail-based RFQ and quote intake via a development mail server and a supplier simulator.
- Multiple accounts side by side (one per browser tab) during demos.

## Capabilities and Constraints

- UI language: Japanese only (for now). Light and dark themes.
- Desktop-first for buyers; approver flows must be excellent on mobile.
- Stack: React 19 + TypeScript + Vite, Tailwind CSS v4, Radix primitives, TanStack Router/Query; FastAPI backend with typed OpenAPI client.
- LLM provider is pluggable; a replay mode lets the full demo run without an API key.

## Brand Commitments

- Product name: 購買稟議アシスタント (working name).
- The user explicitly rejected a traditional Japanese-enterprise aesthetic (稟議書 paper, hanko seals, Mincho headings, graph paper). The product should feel like a modern, easy-to-use, well-designed tool.

## Evidence on Hand

- Domain data and ground truth: `domain/` (8 benchmark cases, 15 suppliers, 2 years of generated purchase orders).
- Evaluation numbers for this rebuild are in `docs/eval/` (summary: `docs/eval/summary.md`) — e.g. 100 generated quotes read with 0 silent errors, 9/9 past incidents caught before ordering. The original internship numbers must not be reused.

## Product Principles

1. Decisions stay with people; the system supplies materials and evidence.
2. Every number can be traced to where it came from.
3. Say what is missing instead of guessing.
4. The next action is always obvious for the current role and case state.
5. A newcomer can understand a case from one screen.
