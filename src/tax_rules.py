"""Versioned annual Spanish tax & Social Security parameters loaded from data/tax_rules/*.json."""

from __future__ import annotations

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

_RULES_DIR = Path(__file__).resolve().parent.parent / "data" / "tax_rules"


class AnnualTaxRules(BaseModel):
    """Typed annual LIRPF & Social Security statutory thresholds for a fiscal year."""

    year: int = Field(ge=2020, le=2100)
    last_verified: str = ""
    boe_ref: str = ""
    single_payer_filing_threshold: Decimal = Decimal("22000.00")
    multi_payer_filing_threshold: Decimal = Decimal("15876.00")
    second_payer_trigger_amount: Decimal = Decimal("1500.00")
    general_work_expenses_deduction: Decimal = Decimal("2000.00")
    mei_worker_rate_pct: Decimal = Decimal("0.15")
    mei_employer_rate_pct: Decimal = Decimal("0.75")
    ss_max_monthly_base: Decimal = Decimal("5101.20")
    smi_annual_gross: Decimal = Decimal("16576.00")
    beckham_threshold: Decimal = Decimal("600000.00")
    beckham_lower_rate: Decimal = Decimal("0.24")
    beckham_upper_rate: Decimal = Decimal("0.47")
    pension_individual_cap: Decimal = Decimal("1500.00")
    pension_employer_extra_cap: Decimal = Decimal("8500.00")
    savings_brackets: list[tuple[Decimal | None, Decimal]] = Field(default_factory=list)


@lru_cache(maxsize=1)
def list_available_tax_years() -> tuple[int, ...]:
    """Return sorted fiscal years that have a versioned JSON rules file."""
    if not _RULES_DIR.exists():
        return ()
    years: list[int] = []
    for path in _RULES_DIR.glob("*.json"):
        if path.stem.isdigit():
            years.append(int(path.stem))
    return tuple(sorted(years))


@lru_cache(maxsize=16)
def get_tax_rules_for_year(year: int) -> AnnualTaxRules:
    """Load annual tax rules for the requested year, falling back to the nearest defined year."""
    available = list_available_tax_years()
    if not available:
        return AnnualTaxRules(year=year)
    target_year = (
        year if year in available else min(available, key=lambda candidate: abs(candidate - year))
    )
    rules_path = _RULES_DIR / f"{target_year}.json"
    raw = json.loads(rules_path.read_text(encoding="utf-8"))
    parsed = AnnualTaxRules.model_validate(raw)
    if target_year != year:
        return parsed.model_copy(update={"year": year})
    return parsed
