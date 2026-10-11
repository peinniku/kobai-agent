"""domain/ ディレクトリを読み込み、型付きの World にまとめる。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from app.domain.schema import (
    CaseFile,
    CatalogFile,
    CompanyFile,
    ExtractionFixture,
    Supplier,
    SuppliersFile,
)

DEFAULT_DOMAIN_DIR = Path(__file__).resolve().parents[3] / "domain"


@dataclass(frozen=True)
class World:
    company: CompanyFile
    catalog: CatalogFile
    suppliers: list[Supplier]
    cases: list[CaseFile]
    fixtures: list[ExtractionFixture]
    incidents: list[CaseFile]  # 過去事例の再現（評価専用。デモのデータには入れない）

    def supplier(self, code: str) -> Supplier:
        return next(s for s in self.suppliers if s.code == code)

    def case(self, case_no: str) -> CaseFile:
        return next(c for c in self.cases if c.case_no == case_no)


def _read(path: Path) -> object:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_world(domain_dir: Path = DEFAULT_DOMAIN_DIR) -> World:
    company = CompanyFile.model_validate(_read(domain_dir / "company.yaml"))
    catalog = CatalogFile.model_validate(_read(domain_dir / "masters" / "catalog.yaml"))
    suppliers = SuppliersFile.model_validate(_read(domain_dir / "masters" / "suppliers.yaml"))
    cases = [
        CaseFile.model_validate(_read(p)) for p in sorted((domain_dir / "cases").glob("REQ-*.yaml"))
    ]
    fixtures = [
        ExtractionFixture.model_validate(_read(p))
        for p in sorted((domain_dir / "extraction").glob("X-*.yaml"))
    ]
    incidents = [
        CaseFile.model_validate(_read(p))
        for p in sorted((domain_dir / "incidents").glob("I-*.yaml"))
    ]
    return World(
        company=company,
        catalog=catalog,
        suppliers=suppliers.suppliers,
        cases=cases,
        fixtures=fixtures,
        incidents=incidents,
    )


@cache
def default_world() -> World:
    return load_world()
