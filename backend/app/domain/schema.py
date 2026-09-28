"""domain/ 配下の YAML を読むための型。

ここにある型は DB にも HTTP にも依存しない。判定エンジン（M2）、シード、
見積原本の生成器、評価はすべてこの型を入力にする。
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Yen = Annotated[int, Field(ge=0)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---- 会社・組織 -------------------------------------------------------------


class Company(Strict):
    name: str
    name_en: str | None = None  # 英語で依頼するときの社名
    name_kana: str
    email_domain: str
    fiscal_year_start: date


class Department(Strict):
    code: str
    name: str
    parent: str


Role = Literal["buyer", "approver", "requester", "admin"]
Tier = Literal["T1", "T2", "T3", "T4"]


class Person(Strict):
    login: str
    name: str
    kana: str
    role: Role
    department: str
    title: str
    tier: Tier | None = None


class ApprovalTier(Strict):
    tier: Tier
    min: Yen
    max: Yen | None
    title: str


class ReturnsLastYear(Strict):
    total_applications: int
    by_phase: dict[str, int]


class AsIs(Strict):
    minutes_per_case: dict[str, int]
    returns_last_year: ReturnsLastYear


class CompanyFile(Strict):
    anchor: date
    company: Company
    departments: list[Department]
    users: list[Person]
    approval_tiers: list[ApprovalTier]
    as_is: AsIs


# ---- マスタ -----------------------------------------------------------------


class Category(Strict):
    code: str
    name: str
    budget_account: str


class Product(Strict):
    code: str
    name: str
    name_en: str | None = None  # 英語で依頼するときの品名
    category: str
    unit: str
    standard_unit_price: Yen | None


class BudgetAccount(Strict):
    name: str
    annual: Yen
    executed_at_anchor: Yen


class Budgets(Strict):
    fiscal_year: int
    accounts: list[BudgetAccount]


class CatalogFile(Strict):
    categories: list[Category]
    products: list[Product]
    budgets: Budgets


QuoteFormat = Literal[
    "xlsx", "pdf", "scan_jpg", "scan_pdf", "csv_sjis", "mail_body", "mail_body_en", "docx", "html"
]


class Contact(Strict):
    name: str
    email: str


class Supplier(Strict):
    code: str
    name: str
    name_en: str | None = None
    categories: list[str]
    status: Literal["active", "suspended"]
    suspended_since: date | None = None
    rank: Literal["A", "B", "C", "D"]
    on_time_rate: int = Field(ge=0, le=100)
    quote_format: QuoteFormat
    contact: Contact


class SuppliersFile(Strict):
    suppliers: list[Supplier]


# ---- 案件と見積 ---------------------------------------------------------------


class Requirement(Strict):
    id: str
    text: str


class PurchaseRequest(Strict):
    product: str
    category: str
    quantity: int = Field(gt=0)
    unit: str
    desired_date: date
    delivery_location: str
    budget_account: str
    budget_amount: Yen
    estimated_unit_price: Yen
    requirements: list[Requirement]
    priorities: list[str] = []
    note: str | None = None


class QuoteLine(Strict):
    description: str
    unit_price: Yen
    quantity: int = Field(gt=0)
    amount: Yen


class ShippingIncluded(Strict):
    mode: Literal["included"]


class ShippingSeparate(Strict):
    mode: Literal["separate"]
    amount: Yen


class ShippingFreeOver(Strict):
    mode: Literal["free_over"]
    threshold: Yen
    amount: Yen = 0  # しきい値未満のときの送料（記載があれば）


class ShippingUnspecified(Strict):
    mode: Literal["unspecified"]


Shipping = Annotated[
    ShippingIncluded | ShippingSeparate | ShippingFreeOver | ShippingUnspecified,
    Field(discriminator="mode"),
]


class DeliveryArrival(Strict):
    kind: Literal["arrival"]
    date: date


class DeliveryShipment(Strict):
    kind: Literal["shipment"]
    date: date


class DeliveryUnspecified(Strict):
    kind: Literal["unspecified"]
    text: str | None = None


Delivery = Annotated[
    DeliveryArrival | DeliveryShipment | DeliveryUnspecified,
    Field(discriminator="kind"),
]


class QuoteOption(Strict):
    id: str
    name: str
    unit_price: Yen
    quantity: int = Field(gt=0)


class QuoteDocumentHints(Strict):
    """原本の生成器への指示。判定には使わない。"""

    model_config = ConfigDict(extra="allow", frozen=True)

    # 文字列の並びとして型を決めておく（YAML のフロー表記で「5,000円」が割れるのを防ぐ）
    remarks: list[str] = []
    traps: list[str] = []


class Quote(Strict):
    id: str
    supplier: str
    format: QuoteFormat
    channel: Literal["mail", "upload"]
    quote_no: str
    issued_on: date
    valid_until: date | None = None  # 読み取れなければ None（R-B6・R-B7 で情報不足）
    lines: list[QuoteLine]
    stated_subtotal: Yen
    lines_are_set: bool = False
    min_order_qty: int | None = None
    discount: Yen = 0
    shipping: Shipping
    delivery: Delivery
    # 値は "base" / "option:<id>" / "unsatisfiable" / "unknown"
    requirements: dict[str, str]
    options: list[QuoteOption] = []
    document: QuoteDocumentHints | None = None


RuleResult = Literal["pass", "warn", "fail", "missing", "out_of_scope", "na"]


class ExpectedQuote(Strict):
    total: Yen | None
    total_lower_bound: Yen | None = None
    order_quantity: int | None = None
    arrival: date | None
    missing_fields: list[str] = []
    findings: dict[str, RuleResult]


class ExpectedRecommendation(Strict):
    quote: str | None = None
    total: Yen | None = None
    hold: bool = False
    out_of_scope: bool = False


class Expected(Strict):
    model_config = ConfigDict(extra="allow", frozen=True)

    judge_date: date
    quotes: dict[str, ExpectedQuote]
    case_findings: dict[str, RuleResult]
    recommendation: ExpectedRecommendation
    tier: Tier | None
    headline_cheapest: str | None = None


class Approval(Strict):
    selected_quote: str
    amount: Yen
    tier: Tier
    approver: str
    approved_on: date


CaseStatus = Literal["received", "collecting", "comparing", "approved"]


class CaseFile(Strict):
    model_config = ConfigDict(extra="allow", frozen=True)

    case_no: str
    title: str
    department: str
    requester: str
    buyer: str
    created_on: date
    status: CaseStatus
    request: PurchaseRequest
    quotes: list[Quote]
    approval: Approval | None = None
    expected: Expected


# ---- 抽出だけを確かめる原本（domain/extraction/、docs/m3_ingest.md §2.3） ----------


class FixtureExpect(Strict):
    review: list[str] = []  # 「要確認」になるべき項目
    tax_basis: Literal["excluded", "included"] = "excluded"
    currency: str = "JPY"


class ExtractionFixture(Strict):
    id: str
    title: str
    case: str  # 宛先・単位・必須条件を借りる案件
    quote: Quote
    expect: FixtureExpect = FixtureExpect()
