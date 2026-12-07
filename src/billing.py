"""Monetization prep (LemonSqueezy webhook verifier & FeatureGate, inactive by default)."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from src.config import Settings, get_settings
from src.database import DatabaseManager
from src.models import UserSubscription

PlanTier = Literal["free", "pro"]

PRO_FEATURES: frozenset[str] = frozenset(
    {
        "oncall_auditor",
        "ics_sync",
        "pension_planner",
        "flexible_remuneration",
        "offer_comparator",
        "aeat_excel_report",
        "beckham_regime",
        "unlimited_yoy_history",
    }
)


class SubscriptionRead(BaseModel):
    """Serializable subscription record."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    plan_tier: str = "free"
    provider: str = "lemonsqueezy"
    status: str = "active"
    current_period_end: datetime | None = None


def verify_lemonsqueezy_signature(raw_body: bytes, signature_header: str, secret: str) -> bool:
    """Verify X-Signature HMAC-SHA256 header from LemonSqueezy webhooks in constant time."""
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip().lower())


class FeatureGate:
    """Feature flag gatekeeper: allows all features when BILLING_ENABLED=false."""

    def __init__(self, db_manager: DatabaseManager, settings: Settings | None = None) -> None:
        self._db = db_manager
        self._settings = settings or get_settings()

    def get_subscription(self, user_id: UUID) -> SubscriptionRead:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(UserSubscription).where(UserSubscription.user_id == user_id)
            )
            if row is None:
                return SubscriptionRead(user_id=user_id, plan_tier="free", status="active")
            return SubscriptionRead.model_validate(row)

    def has_access(self, user_id: UUID, feature: str) -> bool:
        """Return True if billing is disabled OR user has an active Pro subscription."""
        if not self._settings.billing_enabled:
            return True
        if feature not in PRO_FEATURES:
            return True
        sub = self.get_subscription(user_id)
        return sub.plan_tier == "pro" and sub.status in {"active", "trialing"}

    def upsert_from_webhook(
        self,
        *,
        user_id: UUID,
        plan_tier: PlanTier,
        external_customer_id: str,
        external_subscription_id: str,
        status: str,
        current_period_end: datetime | None = None,
    ) -> SubscriptionRead:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(UserSubscription).where(UserSubscription.user_id == user_id)
            )
            if row is None:
                row = UserSubscription(
                    user_id=user_id,
                    plan_tier=plan_tier,
                    provider="lemonsqueezy",
                    external_customer_id=external_customer_id,
                    external_subscription_id=external_subscription_id,
                    status=status,
                    current_period_end=current_period_end,
                )
                session.add(row)
            else:
                row.plan_tier = plan_tier
                row.external_customer_id = external_customer_id
                row.external_subscription_id = external_subscription_id
                row.status = status
                row.current_period_end = current_period_end
            session.flush()
            return SubscriptionRead.model_validate(row)
