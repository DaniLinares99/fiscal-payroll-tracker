"""On-Call & Overtime Auditor: Spanish holidays, midnight split, .ics & payroll reconciliation."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import cast
from uuid import UUID
from zoneinfo import ZoneInfo

from icalendar import Calendar
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from src.database import DatabaseManager
from src.models import OnCallCallout, OnCallRateConfig, OnCallShift, PayrollRead
from src.security import TenantAccessError

MADRID_TZ = ZoneInfo("Europe/Madrid")
_TWO_PLACES = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday using Meeus/Jones/Butcher algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def spanish_holidays_for_year(year: int, autonomous_region: str = "Madrid") -> set[date]:
    """Return Spanish national + key regional public holidays for a given year."""
    easter = _easter_sunday(year)
    holidays: set[date] = {
        date(year, 1, 1),  # Año Nuevo
        date(year, 1, 6),  # Reyes
        easter - timedelta(days=2),  # Viernes Santo
        date(year, 5, 1),  # Día del Trabajo
        date(year, 8, 15),  # Asunción
        date(year, 10, 12),  # Fiesta Nacional
        date(year, 11, 1),  # Todos los Santos
        date(year, 12, 6),  # Constitución
        date(year, 12, 8),  # Inmaculada
        date(year, 12, 25),  # Navidad
    }
    region = autonomous_region.lower()
    if "madrid" in region:
        holidays.update({easter - timedelta(days=3), date(year, 5, 2)})
    elif "catalu" in region:
        holidays.update(
            {easter + timedelta(days=1), date(year, 6, 24), date(year, 9, 11), date(year, 12, 26)}
        )
    elif "andaluc" in region:
        holidays.update({easter - timedelta(days=3), date(year, 2, 28)})
    elif "valenc" in region:
        holidays.update({date(year, 3, 19), easter + timedelta(days=1), date(year, 10, 9)})
    elif "galicia" in region:
        holidays.update({easter - timedelta(days=3), date(year, 5, 17), date(year, 7, 25)})
    else:
        holidays.add(easter - timedelta(days=3))
    return holidays


def is_special_holiday(day: date) -> bool:
    """Return True for Spanish special Christmas/New Year standby dates (Dec 25, Jan 1)."""
    return (day.month == 12 and day.day == 25) or (day.month == 1 and day.day == 1)


class RateConfigSchema(BaseModel):
    """Pydantic schema for user on-call & overtime rate configuration."""

    model_config = ConfigDict(from_attributes=True)

    base_annual_salary: Decimal = Field(default=Decimal("36000.00"), gt=Decimal("0"))
    annual_convention_hours: Decimal = Field(default=Decimal("1760.00"), gt=Decimal("0"))
    overtime_weekday_multiplier: Decimal = Field(default=Decimal("1.75"), ge=Decimal("1.00"))
    overtime_saturday_multiplier: Decimal = Field(default=Decimal("1.75"), ge=Decimal("1.00"))
    overtime_holiday_multiplier: Decimal = Field(default=Decimal("2.00"), ge=Decimal("1.00"))
    standby_billing_mode: str = Field(default="daily", pattern="^(daily|hourly)$")
    standby_weekday_rate: Decimal = Field(default=Decimal("30.00"), ge=Decimal("0.00"))
    standby_hourly_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    standby_saturday_rate: Decimal = Field(default=Decimal("45.00"), ge=Decimal("0.00"))
    standby_sunday_holiday_rate: Decimal = Field(default=Decimal("60.00"), ge=Decimal("0.00"))
    standby_special_holiday_rate: Decimal = Field(default=Decimal("90.00"), ge=Decimal("0.00"))
    payroll_lag_months: int = Field(default=0, ge=0, le=1)


class ShiftCreateSchema(BaseModel):
    """Input payload for registering an on-call shift."""

    starts_at: datetime
    ends_at: datetime
    shift_type: str = Field(default="standby", pattern="^(standby|scheduled_overtime)$")
    source: str = Field(default="manual", pattern="^(manual|ics_import)$")
    external_uid: str = Field(default="", max_length=255)
    notes: str = Field(default="", max_length=255)

    @model_validator(mode="after")
    def validate_interval(self) -> ShiftCreateSchema:
        if self.ends_at <= self.starts_at:
            raise ValueError("La fecha y hora de fin debe ser posterior a la de inicio.")
        return self


class ShiftReadSchema(BaseModel):
    """Serializable shift record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    starts_at: datetime
    ends_at: datetime
    shift_type: str
    source: str
    external_uid: str
    notes: str


class CalloutCreateSchema(BaseModel):
    """Input payload for logging an active call-out intervention."""

    shift_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime
    is_billable_overtime: bool = True
    resolution_notes: str = Field(default="", max_length=255)

    @model_validator(mode="after")
    def validate_interval(self) -> CalloutCreateSchema:
        if self.ends_at <= self.starts_at:
            raise ValueError("La fecha y hora de fin debe ser posterior a la de inicio.")
        return self


class CalloutReadSchema(BaseModel):
    """Serializable call-out record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    shift_id: UUID | None
    starts_at: datetime
    ends_at: datetime
    is_billable_overtime: bool
    resolution_notes: str


@dataclass(frozen=True, slots=True)
class MonthlyOnCallAudit:
    """Computed theoretical on-call + overtime accrual vs. payslip variable pay."""

    year: int
    month: int
    standby_days: int
    standby_hours: Decimal
    overtime_hours: Decimal
    theoretical_standby_eur: Decimal
    theoretical_overtime_eur: Decimal
    theoretical_total_eur: Decimal
    payroll_paid_eur: Decimal
    discrepancy_eur: Decimal
    status: str  # "MATCHED" | "UNDERPAID" | "OVERPAID" | "NO_PAYROLL"
    hr_claim_draft: str
    daily_breakdown: list[dict[str, str]]


def _to_madrid(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=MADRID_TZ)
    return dt.astimezone(MADRID_TZ)


def _snap_near_whole_hour(hours: Decimal, *, tolerance_minutes: int = 5) -> Decimal:
    """Snap durations within `tolerance_minutes` below the next whole hour up to that hour."""
    if hours <= Decimal("0"):
        return hours
    next_whole = Decimal(math.ceil(hours))
    if (next_whole - hours) <= (Decimal(tolerance_minutes) / Decimal("60")):
        return next_whole
    return hours


def _split_interval_by_day(starts_at: datetime, ends_at: datetime) -> list[tuple[date, Decimal]]:
    """Split a datetime interval across midnight boundaries into (local_date, hours)."""
    cur = _to_madrid(starts_at)
    end = _to_madrid(ends_at)
    if end <= cur:
        return []

    slices: list[tuple[date, Decimal]] = []
    while cur < end:
        next_midnight = datetime.combine(cur.date() + timedelta(days=1), time.min, tzinfo=MADRID_TZ)
        segment_end = min(end, next_midnight)
        hours = _snap_near_whole_hour(Decimal(str((segment_end - cur).total_seconds() / 3600.0)))
        if hours > Decimal("0"):
            slices.append((cur.date(), hours))
        cur = segment_end
    return slices


def parse_ics_shifts(ics_bytes: bytes, *, keyword_filter: str = "") -> list[ShiftCreateSchema]:
    """Parse an RFC 5545 .ics calendar payload into validated ShiftCreateSchema items."""
    cal = Calendar.from_ical(ics_bytes)
    kw = keyword_filter.strip().lower()
    results: list[ShiftCreateSchema] = []

    for component in cal.walk():
        if component.name != "VEVENT":
            continue
        summary = str(component.get("SUMMARY", "")).strip()
        if kw and kw not in summary.lower():
            continue
        dtstart = component.get("DTSTART")
        dtend = component.get("DTEND")
        if dtstart is None or dtend is None:
            continue
        start_val = dtstart.dt
        end_val = dtend.dt
        if isinstance(start_val, date) and not isinstance(start_val, datetime):
            start_dt = datetime.combine(start_val, time.min, tzinfo=MADRID_TZ)
        else:
            start_dt = _to_madrid(cast(datetime, start_val))
        if isinstance(end_val, date) and not isinstance(end_val, datetime):
            end_dt = datetime.combine(end_val, time.min, tzinfo=MADRID_TZ)
        else:
            end_dt = _to_madrid(cast(datetime, end_val))

        if end_dt <= start_dt:
            continue
        uid = str(component.get("UID", ""))[:255]
        shift_type = "scheduled_overtime" if "overtime" in summary.lower() else "standby"
        results.append(
            ShiftCreateSchema(
                starts_at=start_dt.astimezone(UTC),
                ends_at=end_dt.astimezone(UTC),
                shift_type=shift_type,
                source="ics_import",
                external_uid=uid,
                notes=summary[:255],
            )
        )
    return results


def _standby_rate_for_day(day: date, config: RateConfigSchema, holidays: set[date]) -> Decimal:
    if is_special_holiday(day):
        return config.standby_special_holiday_rate
    if day in holidays or day.weekday() == 6:
        return config.standby_sunday_holiday_rate
    if day.weekday() == 5:
        return config.standby_saturday_rate
    return config.standby_weekday_rate


def _overtime_multiplier_for_day(
    day: date, config: RateConfigSchema, holidays: set[date]
) -> Decimal:
    if day in holidays or day.weekday() == 6:
        return config.overtime_holiday_multiplier
    if day.weekday() == 5:
        return config.overtime_saturday_multiplier
    return config.overtime_weekday_multiplier


def compute_monthly_oncall_audit(
    *,
    year: int,
    month: int,
    config: RateConfigSchema,
    shifts: Sequence[ShiftReadSchema],
    callouts: Sequence[CalloutReadSchema],
    payrolls: Sequence[PayrollRead],
    autonomous_region: str = "Madrid",
) -> MonthlyOnCallAudit:
    """Calculate exact standby + overtime accruals and reconcile against payslip variables."""
    hourly_rate = config.base_annual_salary / config.annual_convention_hours
    holidays = spanish_holidays_for_year(year, autonomous_region)

    standby_dates: set[date] = set()
    standby_hours_by_day: dict[date, Decimal] = {}
    overtime_hours_by_day: dict[date, Decimal] = {}
    overtime_eur_by_day: dict[date, Decimal] = {}
    standby_hours_total = Decimal("0.00")
    computed_shift_days = 0
    overtime_hours_total = Decimal("0.00")
    overtime_eur_total = Decimal("0.00")

    for sh in shifts:
        shift_standby_hrs = Decimal("0.00")
        for local_day, hrs in _split_interval_by_day(sh.starts_at, sh.ends_at):
            if local_day.year != year or local_day.month != month:
                continue
            if sh.shift_type == "standby":
                standby_dates.add(local_day)
                standby_hours_by_day[local_day] = (
                    standby_hours_by_day.get(local_day, Decimal("0.00")) + hrs
                )
                standby_hours_total += hrs
                shift_standby_hrs += hrs
            else:
                mult = _overtime_multiplier_for_day(local_day, config, holidays)
                eur_slice = hrs * hourly_rate * mult
                overtime_hours_total += hrs
                overtime_eur_total += eur_slice
                overtime_hours_by_day[local_day] = (
                    overtime_hours_by_day.get(local_day, Decimal("0.00")) + hrs
                )
                overtime_eur_by_day[local_day] = (
                    overtime_eur_by_day.get(local_day, Decimal("0.00")) + eur_slice
                )
        if shift_standby_hrs > Decimal("0"):
            computed_shift_days += math.ceil(float(shift_standby_hrs / Decimal("24")))

    standby_days = min(len(standby_dates), computed_shift_days) if standby_dates else 0

    for co in callouts:
        if not co.is_billable_overtime:
            continue
        for local_day, hrs in _split_interval_by_day(co.starts_at, co.ends_at):
            if local_day.year != year or local_day.month != month:
                continue
            mult = _overtime_multiplier_for_day(local_day, config, holidays)
            eur_slice = hrs * hourly_rate * mult
            overtime_hours_total += hrs
            overtime_eur_total += eur_slice
            overtime_hours_by_day[local_day] = (
                overtime_hours_by_day.get(local_day, Decimal("0.00")) + hrs
            )
            overtime_eur_by_day[local_day] = (
                overtime_eur_by_day.get(local_day, Decimal("0.00")) + eur_slice
            )

    standby_eur_by_day: dict[date, Decimal] = {}
    standby_eur_total = Decimal("0.00")
    if config.standby_billing_mode == "hourly":
        for day, hrs in standby_hours_by_day.items():
            val = hrs * _standby_rate_for_day(day, config, holidays)
            standby_eur_by_day[day] = val
            standby_eur_total += val
    elif config.standby_hourly_rate > Decimal("0.00"):
        for day, hrs in standby_hours_by_day.items():
            val = hrs * config.standby_hourly_rate
            standby_eur_by_day[day] = val
            standby_eur_total += val
    else:
        for day in standby_dates:
            val = _standby_rate_for_day(day, config, holidays)
            standby_eur_by_day[day] = val
            standby_eur_total += val

    all_days = sorted(standby_dates | set(overtime_hours_by_day.keys()))
    daily_breakdown: list[dict[str, str]] = []
    for day in all_days:
        if is_special_holiday(day):
            day_type = "Festivo Especial"
        elif day in holidays or day.weekday() == 6:
            day_type = "Dom / Festivo"
        elif day.weekday() == 5:
            day_type = "Sábado"
        else:
            day_type = "L-V"
        daily_breakdown.append(
            {
                "date": day.isoformat(),
                "day_type": day_type,
                "standby_hours": str(_q(standby_hours_by_day.get(day, Decimal("0.00")))),
                "standby_eur": str(_q(standby_eur_by_day.get(day, Decimal("0.00")))),
                "overtime_hours": str(_q(overtime_hours_by_day.get(day, Decimal("0.00")))),
                "overtime_eur": str(_q(overtime_eur_by_day.get(day, Decimal("0.00")))),
            }
        )

    standby_eur = _q(standby_eur_total)
    overtime_eur = _q(overtime_eur_total)
    theoretical_total = _q(standby_eur + overtime_eur)

    # Locate matching payroll (accounting for optional M+1 lag)
    target_year, target_month = year, month
    if config.payroll_lag_months == 1:
        if month == 12:
            target_year, target_month = year + 1, 1
        else:
            target_month = month + 1

    matching_payrolls = [
        p
        for p in payrolls
        if p.year == target_year and p.month == target_month and not p.is_extra_pay
    ]
    if not matching_payrolls:
        return MonthlyOnCallAudit(
            year=year,
            month=month,
            standby_days=standby_days,
            standby_hours=_q(standby_hours_total),
            overtime_hours=_q(overtime_hours_total),
            theoretical_standby_eur=standby_eur,
            theoretical_overtime_eur=overtime_eur,
            theoretical_total_eur=theoretical_total,
            payroll_paid_eur=Decimal("0.00"),
            discrepancy_eur=-theoretical_total,
            status="NO_PAYROLL",
            hr_claim_draft="",
            daily_breakdown=daily_breakdown,
        )

    paid_eur = Decimal("0.00")
    for p in matching_payrolls:
        try:
            items = cast(list[dict[str, str]], json.loads(p.variable_concepts_json or "[]"))
        except ValueError:
            items = []
        for item in items:
            paid_eur += Decimal(str(item.get("amount", "0.00")))

    paid_eur = _q(paid_eur)
    discrepancy = _q(paid_eur - theoretical_total)
    if abs(discrepancy) <= Decimal("1.00"):
        status = "MATCHED"
        draft = ""
    elif discrepancy < Decimal("0.00"):
        status = "UNDERPAID"
        missing = abs(discrepancy)
        draft = (
            f"Asunto: Revisión de pluses de guardia y horas extra ({month:02d}/{year})\n\n"
            f"Hola equipo de RRHH / Nóminas,\n\n"
            f"Al conciliar mis turnos de disponibilidad ({standby_days} días) y horas extra "
            f"({_q(overtime_hours_total)} h) de {month:02d}/{year} frente a la nómina "
            f"de {target_month:02d}/{target_year}, he detectado una diferencia pendiente de "
            f"{missing:.2f} €:\n"
            f"- Devengo teórico calculado: {theoretical_total:.2f} € "
            f"(Disponibilidad: {standby_eur:.2f} € + Horas Extra: {overtime_eur:.2f} €)\n"
            f"- Importe abonado en nómina: {paid_eur:.2f} €\n\n"
            "¿Podríais revisar este desajuste para regularizarlo en el próximo recibo salarial?\n\n"
            "Muchas gracias."
        )
    else:
        status = "OVERPAID"
        draft = ""

    return MonthlyOnCallAudit(
        year=year,
        month=month,
        standby_days=standby_days,
        standby_hours=_q(standby_hours_total),
        overtime_hours=_q(overtime_hours_total),
        theoretical_standby_eur=standby_eur,
        theoretical_overtime_eur=overtime_eur,
        theoretical_total_eur=theoretical_total,
        payroll_paid_eur=paid_eur,
        discrepancy_eur=discrepancy,
        status=status,
        hr_claim_draft=draft,
        daily_breakdown=daily_breakdown,
    )


class OnCallRepository:
    """Tenant-isolated persistence for on-call rate configs, shifts, and call-outs."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def get_or_default_config(self, user_id: UUID) -> RateConfigSchema:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(OnCallRateConfig).where(OnCallRateConfig.user_id == user_id)
            )
            if row is None:
                return RateConfigSchema()
            return RateConfigSchema.model_validate(row)

    def save_config(self, user_id: UUID, payload: RateConfigSchema) -> RateConfigSchema:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(OnCallRateConfig).where(OnCallRateConfig.user_id == user_id)
            )
            if row is None:
                row = OnCallRateConfig(user_id=user_id, **payload.model_dump())
                session.add(row)
            else:
                for key, val in payload.model_dump().items():
                    setattr(row, key, val)
            session.flush()
            return RateConfigSchema.model_validate(row)

    def create_shift(self, user_id: UUID, payload: ShiftCreateSchema) -> ShiftReadSchema:
        with self._db.session(tenant_user_id=user_id) as session:
            if payload.external_uid:
                existing = session.scalar(
                    select(OnCallShift).where(
                        OnCallShift.user_id == user_id,
                        OnCallShift.external_uid == payload.external_uid,
                    )
                )
                if existing is not None:
                    return ShiftReadSchema.model_validate(existing)
            row = OnCallShift(user_id=user_id, **payload.model_dump())
            session.add(row)
            session.flush()
            return ShiftReadSchema.model_validate(row)

    def list_shifts(self, user_id: UUID) -> list[ShiftReadSchema]:
        with self._db.session(tenant_user_id=user_id) as session:
            rows = session.scalars(
                select(OnCallShift)
                .where(OnCallShift.user_id == user_id)
                .order_by(OnCallShift.starts_at.desc())
            ).all()
            return [ShiftReadSchema.model_validate(r) for r in rows]

    def delete_shift(self, user_id: UUID, shift_id: UUID) -> None:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(OnCallShift).where(
                    OnCallShift.id == shift_id, OnCallShift.user_id == user_id
                )
            )
            if row is None:
                raise TenantAccessError("Turno de guardia no encontrado.")
            session.delete(row)

    def create_callout(self, user_id: UUID, payload: CalloutCreateSchema) -> CalloutReadSchema:
        with self._db.session(tenant_user_id=user_id) as session:
            row = OnCallCallout(user_id=user_id, **payload.model_dump())
            session.add(row)
            session.flush()
            return CalloutReadSchema.model_validate(row)

    def list_callouts(self, user_id: UUID) -> list[CalloutReadSchema]:
        with self._db.session(tenant_user_id=user_id) as session:
            rows = session.scalars(
                select(OnCallCallout)
                .where(OnCallCallout.user_id == user_id)
                .order_by(OnCallCallout.starts_at.desc())
            ).all()
            return [CalloutReadSchema.model_validate(r) for r in rows]

    def delete_callout(self, user_id: UUID, callout_id: UUID) -> None:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(OnCallCallout).where(
                    OnCallCallout.id == callout_id, OnCallCallout.user_id == user_id
                )
            )
            if row is None:
                raise TenantAccessError("Intervención no encontrada.")
            session.delete(row)
