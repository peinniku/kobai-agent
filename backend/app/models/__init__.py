"""全 ORM モデル。Alembic が metadata を集めるため、ここで import しておく。"""

from app.models.application import (
    Application,
    ApplicationVersion,
    ApprovalStep,
    CaseLock,
    UserPreset,
)
from app.models.base import Base
from app.models.ingest import QuoteDocument, QuoteExtraction
from app.models.llm import LlmCall
from app.models.mail import Inquiry, MailMessage, Rfq
from app.models.master import (
    ApprovalTier,
    BudgetAccount,
    Category,
    MasterChange,
    Product,
    Supplier,
    SupplierEvaluation,
    supplier_category,
)
from app.models.notification import Notification, WorkTime
from app.models.org import AppMeta, AuthSession, Department, Role, User
from app.models.purchasing import Case, CaseEvent, CaseQuote, CaseRequirement, PurchaseOrder

__all__ = [
    "AppMeta",
    "Application",
    "ApplicationVersion",
    "ApprovalStep",
    "ApprovalTier",
    "AuthSession",
    "Base",
    "BudgetAccount",
    "Case",
    "CaseEvent",
    "CaseLock",
    "CaseQuote",
    "CaseRequirement",
    "Category",
    "Department",
    "Inquiry",
    "LlmCall",
    "MailMessage",
    "MasterChange",
    "Notification",
    "Product",
    "PurchaseOrder",
    "QuoteDocument",
    "QuoteExtraction",
    "Rfq",
    "Role",
    "Supplier",
    "SupplierEvaluation",
    "User",
    "UserPreset",
    "WorkTime",
    "supplier_category",
]
