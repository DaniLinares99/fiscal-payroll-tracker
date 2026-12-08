"""Official Spanish Labor Calendar (BOE 2026 & 2027 across 19 CCAA) + Local Holidays."""

from __future__ import annotations

import calendar as std_calendar
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

from icalendar import Calendar, Event
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from src.database import DatabaseManager
from src.models import UserLocalHoliday

_WEEKDAYS_ES = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
_WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

CANONICAL_REGIONS: tuple[str, ...] = (
    "Estatal (Referencia)",
    "Madrid",
    "Cataluña",
    "Andalucía",
    "Comunidad Valenciana",
    "Galicia",
    "País Vasco (Régimen Foral — ref.)",
    "Aragón",
    "Asturias",
    "Islas Baleares",
    "Canarias",
    "Cantabria",
    "Castilla-La Mancha",
    "Castilla y León",
    "Extremadura",
    "La Rioja",
    "Región de Murcia",
    "Navarra (Régimen Foral — ref.)",
    "Ceuta",
    "Melilla",
)

# Official national common holidays (BOE-A-2025-21667 for 2026, BOE-A-2026-21254 for 2027)
_BOE_NATIONAL_COMMON: dict[int, tuple[tuple[int, int, str], ...]] = {
    2026: (
        (1, 1, "Año Nuevo"),
        (1, 6, "Epifanía del Señor (Reyes)"),
        (4, 3, "Viernes Santo"),
        (5, 1, "Fiesta del Trabajo"),
        (8, 15, "Asunción de la Virgen"),
        (10, 12, "Fiesta Nacional de España"),
        (12, 8, "Inmaculada Concepción"),
        (12, 25, "Natividad del Señor (Navidad)"),
    ),
    2027: (
        (1, 1, "Año Nuevo"),
        (1, 6, "Epifanía del Señor (Reyes)"),
        (3, 26, "Viernes Santo"),
        (5, 1, "Fiesta del Trabajo"),
        (10, 12, "Fiesta Nacional de España"),
        (11, 1, "Todos los Santos"),
        (12, 6, "Día de la Constitución Española"),
        (12, 8, "Inmaculada Concepción"),
        (12, 25, "Natividad del Señor (Navidad)"),
    ),
}

# Official regional & substituted holidays per CCAA (12 BOE days; 11 + insular in Canarias)
_BOE_REGIONAL_HOLIDAYS: dict[int, dict[str, tuple[tuple[int, int, str], ...]]] = {
    2026: {
        "Estatal (Referencia)": ((4, 2, "Jueves Santo"),),
        "Andalucía": (
            (2, 28, "Día de Andalucía"),
            (4, 2, "Jueves Santo"),
            (11, 2, "Todos los Santos (traslado)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Aragón": (
            (4, 2, "Jueves Santo"),
            (4, 23, "San Jorge · Día de Aragón"),
            (11, 2, "Todos los Santos (traslado)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Asturias": (
            (4, 2, "Jueves Santo"),
            (9, 8, "Día de Asturias"),
            (11, 2, "Todos los Santos (traslado)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Islas Baleares": (
            (3, 2, "Día de les Illes Balears (traslado)"),
            (4, 2, "Jueves Santo"),
            (4, 6, "Lunes de Pascua"),
            (12, 26, "San Esteban"),
        ),
        "Canarias": (
            (4, 2, "Jueves Santo"),
            (5, 30, "Día de Canarias"),
            (11, 2, "Todos los Santos (traslado)"),
        ),
        "Cantabria": (
            (4, 2, "Jueves Santo"),
            (7, 28, "Día de las Instituciones de Cantabria"),
            (9, 15, "La Bien Aparecida"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Castilla-La Mancha": (
            (4, 2, "Jueves Santo"),
            (4, 6, "Lunes de Pascua"),
            (6, 4, "Corpus Christi"),
            (11, 2, "Todos los Santos (traslado)"),
        ),
        "Castilla y León": (
            (4, 2, "Jueves Santo"),
            (4, 23, "Día de Castilla y León"),
            (11, 2, "Todos los Santos (traslado)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Cataluña": (
            (4, 6, "Lunes de Pascua"),
            (6, 24, "San Juan"),
            (9, 11, "Diada Nacional de Cataluña"),
            (12, 26, "San Esteban (Sant Esteve)"),
        ),
        "Comunidad Valenciana": (
            (3, 19, "San José"),
            (4, 6, "Lunes de Pascua"),
            (6, 24, "San Juan"),
            (10, 9, "Día de la Comunitat Valenciana"),
        ),
        "Extremadura": (
            (4, 2, "Jueves Santo"),
            (9, 8, "Día de Extremadura"),
            (11, 2, "Todos los Santos (traslado)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Galicia": (
            (3, 19, "San José"),
            (4, 2, "Jueves Santo"),
            (6, 24, "San Juan"),
            (7, 25, "Día Nacional de Galicia · Santiago Apóstol"),
        ),
        "Madrid": (
            (4, 2, "Jueves Santo"),
            (5, 2, "Fiesta de la Comunidad de Madrid"),
            (11, 2, "Todos los Santos (traslado)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Región de Murcia": (
            (3, 19, "San José"),
            (4, 2, "Jueves Santo"),
            (6, 9, "Día de la Región de Murcia"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Navarra (Régimen Foral — ref.)": (
            (3, 19, "San José"),
            (4, 2, "Jueves Santo"),
            (4, 6, "Lunes de Pascua"),
            (11, 2, "Todos los Santos (traslado)"),
        ),
        "País Vasco (Régimen Foral — ref.)": (
            (3, 19, "San José"),
            (4, 2, "Jueves Santo"),
            (4, 6, "Lunes de Pascua"),
            (7, 25, "Santiago Apóstol"),
        ),
        "La Rioja": (
            (4, 2, "Jueves Santo"),
            (4, 6, "Lunes de Pascua"),
            (6, 9, "Día de La Rioja"),
            (12, 7, "Constitución Española (traslado)"),
        ),
        "Ceuta": (
            (4, 2, "Jueves Santo"),
            (5, 27, "Fiesta del Sacrificio (Eidul Adha)"),
            (8, 5, "Nuestra Señora de África"),
            (9, 2, "Día de Ceuta"),
        ),
        "Melilla": (
            (3, 20, "Fiesta del Eid Fitr"),
            (4, 2, "Jueves Santo"),
            (5, 27, "Fiesta del Sacrificio (Aid Al Adha)"),
            (12, 7, "Constitución Española (traslado)"),
        ),
    },
    2027: {
        "Estatal (Referencia)": ((3, 25, "Jueves Santo"),),
        "Andalucía": (
            (3, 1, "Día de Andalucía (traslado)"),
            (3, 25, "Jueves Santo"),
            (8, 16, "Asunción de la Virgen (traslado)"),
        ),
        "Aragón": (
            (3, 25, "Jueves Santo"),
            (4, 23, "San Jorge · Día de Aragón"),
            (8, 16, "Asunción de la Virgen (traslado)"),
        ),
        "Asturias": (
            (3, 25, "Jueves Santo"),
            (8, 16, "Asunción de la Virgen (traslado)"),
            (9, 8, "Día de Asturias"),
        ),
        "Islas Baleares": (
            (3, 1, "Día de les Illes Balears"),
            (3, 25, "Jueves Santo"),
            (3, 29, "Lunes de Pascua"),
        ),
        "Canarias": (
            (3, 25, "Jueves Santo"),
            (8, 16, "Asunción de la Virgen (traslado)"),
        ),
        "Cantabria": (
            (3, 25, "Jueves Santo"),
            (7, 28, "Día de las Instituciones de Cantabria"),
            (9, 15, "La Bien Aparecida"),
        ),
        "Castilla-La Mancha": (
            (3, 25, "Jueves Santo"),
            (5, 27, "Corpus Christi"),
            (5, 31, "Día de Castilla-La Mancha"),
        ),
        "Castilla y León": (
            (3, 25, "Jueves Santo"),
            (4, 23, "Día de Castilla y León"),
            (8, 16, "Asunción de la Virgen (traslado)"),
        ),
        "Cataluña": (
            (3, 29, "Lunes de Pascua"),
            (6, 24, "San Juan"),
            (9, 11, "Diada Nacional de Cataluña"),
        ),
        "Comunidad Valenciana": (
            (3, 19, "San José"),
            (3, 29, "Lunes de Pascua"),
            (10, 9, "Día de la Comunitat Valenciana"),
        ),
        "Extremadura": (
            (3, 25, "Jueves Santo"),
            (9, 8, "Día de Extremadura"),
            (10, 11, "Sustitución Asunción (Puente 12-O)"),
        ),
        "Galicia": (
            (3, 19, "San José"),
            (3, 25, "Jueves Santo"),
            (5, 17, "Día de las Letras Galegas"),
        ),
        "Madrid": (
            (3, 19, "San José"),
            (3, 25, "Jueves Santo"),
            (8, 16, "Asunción de la Virgen (traslado)"),
        ),
        "Región de Murcia": (
            (3, 19, "San José"),
            (3, 25, "Jueves Santo"),
            (6, 9, "Día de la Región de Murcia"),
        ),
        "Navarra (Régimen Foral — ref.)": (
            (3, 19, "San José"),
            (3, 25, "Jueves Santo"),
            (3, 29, "Lunes de Pascua"),
        ),
        "País Vasco (Régimen Foral — ref.)": (
            (3, 25, "Jueves Santo"),
            (3, 29, "Lunes de Pascua"),
            (10, 7, "Aniversario del primer Gobierno de Euskadi"),
        ),
        "La Rioja": (
            (3, 25, "Jueves Santo"),
            (3, 29, "Lunes de Pascua"),
            (6, 9, "Día de La Rioja"),
        ),
        "Ceuta": (
            (3, 25, "Jueves Santo"),
            (5, 17, "Fiesta del Sacrificio (Eidul Adha)"),
            (8, 5, "Nuestra Señora de África"),
        ),
        "Melilla": (
            (3, 10, "Fiesta del Eid Fitr"),
            (3, 25, "Jueves Santo"),
            (5, 17, "Fiesta del Sacrificio (Aid Al Adha)"),
        ),
    },
}

_BOE_REFERENCES: dict[int, str] = {
    2026: "BOE-A-2025-21667",
    2027: "BOE-A-2026-21254",
}


class HolidayItem(BaseModel):
    """Serialized public or local holiday with weekday and long-weekend classification."""

    date: date
    name: str
    scope: Literal["national", "regional", "local"]
    weekday: int
    weekday_label_es: str
    weekday_label_en: str
    bridge_type: Literal["none", "long_weekend", "bridge"]


class LocalHolidayInput(BaseModel):
    """Input payload for saving one municipality holiday (max 2 per user/year)."""

    holiday_date: date
    name: str = Field(min_length=1, max_length=120)


class LocalHolidayRead(BaseModel):
    """Serialized optional municipality holiday stored for a user."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    fiscal_year: int
    holiday_date: date
    name: str


def easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday using the Meeus/Jones/Butcher algorithm."""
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


def normalize_region_key(autonomous_region: str) -> str:
    """Map exact or partial region strings to a canonical region key."""
    cleaned = autonomous_region.strip()
    if cleaned in CANONICAL_REGIONS:
        return cleaned
    low = cleaned.lower()
    mapping: tuple[tuple[str, str], ...] = (
        ("madrid", "Madrid"),
        ("catalu", "Cataluña"),
        ("andaluc", "Andalucía"),
        ("valenc", "Comunidad Valenciana"),
        ("galic", "Galicia"),
        ("vasc", "País Vasco (Régimen Foral — ref.)"),
        ("eusk", "País Vasco (Régimen Foral — ref.)"),
        ("arag", "Aragón"),
        ("astur", "Asturias"),
        ("balear", "Islas Baleares"),
        ("canar", "Canarias"),
        ("cantabr", "Cantabria"),
        ("mancha", "Castilla-La Mancha"),
        ("león", "Castilla y León"),
        ("leon", "Castilla y León"),
        ("extremad", "Extremadura"),
        ("rioja", "La Rioja"),
        ("murc", "Región de Murcia"),
        ("navarr", "Navarra (Régimen Foral — ref.)"),
        ("ceut", "Ceuta"),
        ("melill", "Melilla"),
    )
    for token, canonical in mapping:
        if token in low:
            return canonical
    return "Estatal (Referencia)"


def _bridge_type_for_weekday(wd: int) -> Literal["none", "long_weekend", "bridge"]:
    if wd in (0, 4):
        return "long_weekend"
    if wd in (1, 3):
        return "bridge"
    return "none"


def _make_item(
    day: date, name: str, scope: Literal["national", "regional", "local"]
) -> HolidayItem:
    wd = day.weekday()
    return HolidayItem(
        date=day,
        name=name,
        scope=scope,
        weekday=wd,
        weekday_label_es=_WEEKDAYS_ES[wd],
        weekday_label_en=_WEEKDAYS_EN[wd],
        bridge_type=_bridge_type_for_weekday(wd),
    )


def _fallback_holidays(year: int, region: str) -> list[HolidayItem]:
    """Algorithmic fallback for non-BOE-tabulated years (e.g. 2025 or >2027)."""
    easter = easter_sunday(year)
    nat: list[tuple[date, str]] = [
        (date(year, 1, 1), "Año Nuevo"),
        (date(year, 1, 6), "Epifanía del Señor (Reyes)"),
        (easter - timedelta(days=2), "Viernes Santo"),
        (date(year, 5, 1), "Fiesta del Trabajo"),
        (date(year, 8, 15), "Asunción de la Virgen"),
        (date(year, 10, 12), "Fiesta Nacional de España"),
        (date(year, 11, 1), "Todos los Santos"),
        (date(year, 12, 6), "Día de la Constitución Española"),
        (date(year, 12, 8), "Inmaculada Concepción"),
        (date(year, 12, 25), "Natividad del Señor (Navidad)"),
    ]
    reg_extra: list[tuple[date, str]] = []
    if region not in ("Cataluña", "Comunidad Valenciana"):
        reg_extra.append((easter - timedelta(days=3), "Jueves Santo"))
    fixed_by_region: dict[str, tuple[tuple[date, str], ...]] = {
        "Andalucía": ((date(year, 2, 28), "Día de Andalucía"),),
        "Aragón": ((date(year, 4, 23), "San Jorge · Día de Aragón"),),
        "Asturias": ((date(year, 9, 8), "Día de Asturias"),),
        "Islas Baleares": (
            (date(year, 3, 1), "Día de les Illes Balears"),
            (easter + timedelta(days=1), "Lunes de Pascua"),
        ),
        "Canarias": ((date(year, 5, 30), "Día de Canarias"),),
        "Cantabria": (
            (date(year, 7, 28), "Día de las Instituciones de Cantabria"),
            (date(year, 9, 15), "La Bien Aparecida"),
        ),
        "Castilla-La Mancha": ((date(year, 5, 31), "Día de Castilla-La Mancha"),),
        "Castilla y León": ((date(year, 4, 23), "Día de Castilla y León"),),
        "Cataluña": (
            (easter + timedelta(days=1), "Lunes de Pascua"),
            (date(year, 6, 24), "San Juan"),
            (date(year, 9, 11), "Diada Nacional de Cataluña"),
            (date(year, 12, 26), "San Esteban"),
        ),
        "Comunidad Valenciana": (
            (date(year, 3, 19), "San José"),
            (easter + timedelta(days=1), "Lunes de Pascua"),
            (date(year, 10, 9), "Día de la Comunitat Valenciana"),
        ),
        "Extremadura": ((date(year, 9, 8), "Día de Extremadura"),),
        "Galicia": (
            (date(year, 5, 17), "Día de las Letras Galegas"),
            (date(year, 7, 25), "Día Nacional de Galicia"),
        ),
        "Madrid": ((date(year, 5, 2), "Fiesta de la Comunidad de Madrid"),),
        "Región de Murcia": ((date(year, 6, 9), "Día de la Región de Murcia"),),
        "Navarra (Régimen Foral — ref.)": (
            (easter + timedelta(days=1), "Lunes de Pascua"),
            (date(year, 12, 3), "San Francisco Javier"),
        ),
        "País Vasco (Régimen Foral — ref.)": (
            (easter + timedelta(days=1), "Lunes de Pascua"),
            (date(year, 7, 25), "Santiago Apóstol"),
        ),
        "La Rioja": (
            (easter + timedelta(days=1), "Lunes de Pascua"),
            (date(year, 6, 9), "Día de La Rioja"),
        ),
        "Ceuta": ((date(year, 8, 5), "Nuestra Señora de África"),),
        "Melilla": ((date(year, 9, 17), "Día de Melilla"),),
    }
    reg_extra.extend(fixed_by_region.get(region, ()))
    seen: set[date] = set()
    items: list[HolidayItem] = []
    for d, title in nat:
        seen.add(d)
        items.append(_make_item(d, title, "national"))
    for d, title in reg_extra:
        if d not in seen:
            seen.add(d)
            items.append(_make_item(d, title, "regional"))
    return sorted(items, key=lambda h: h.date)


def get_holidays_for_region(
    year: int,
    autonomous_region: str = "Madrid",
    local_holidays: Sequence[tuple[date, str]] = (),
) -> list[HolidayItem]:
    """Return all national, regional (BOE), and optional local holidays for a year & CCAA."""
    region = normalize_region_key(autonomous_region)
    if year in _BOE_NATIONAL_COMMON and year in _BOE_REGIONAL_HOLIDAYS:
        by_date: dict[date, HolidayItem] = {}
        for m, d, title in _BOE_NATIONAL_COMMON[year]:
            dt = date(year, m, d)
            by_date[dt] = _make_item(dt, title, "national")
        for m, d, title in _BOE_REGIONAL_HOLIDAYS[year].get(region, ()):
            dt = date(year, m, d)
            if dt not in by_date:
                by_date[dt] = _make_item(dt, title, "regional")
        items = list(by_date.values())
    else:
        items = _fallback_holidays(year, region)
        by_date = {h.date: h for h in items}

    for dt, title in local_holidays:
        if dt.year != year or not title.strip():
            continue
        if dt not in by_date:
            by_date[dt] = _make_item(dt, title.strip(), "local")

    return sorted(by_date.values(), key=lambda h: h.date)


def get_holiday_map(
    year: int,
    autonomous_region: str = "Madrid",
    extra_holidays: Sequence[tuple[date, str]] = (),
) -> dict[date, str]:
    """Return {date: holiday_name} lookup map for on-call/overtime holiday detection."""
    return {
        h.date: h.name
        for h in get_holidays_for_region(
            year, autonomous_region=autonomous_region, local_holidays=extra_holidays
        )
    }


def count_working_days_in_month(year: int, month: int, holiday_dates: set[date]) -> int:
    """Count Monday-Friday business days in a month excluding public/local holidays."""
    _, days_in_month = std_calendar.monthrange(year, month)
    count = 0
    for day_num in range(1, days_in_month + 1):
        dt = date(year, month, day_num)
        if dt.weekday() < 5 and dt not in holiday_dates:
            count += 1
    return count


def build_calendar_summary(
    year: int,
    autonomous_region: str = "Madrid",
    local_holidays: Sequence[tuple[date, str]] = (),
    *,
    today: date | None = None,
) -> dict[str, Any]:
    """Build complete Labor Calendar payload with KPIs, BOE ref, working days, and bridges."""
    region = normalize_region_key(autonomous_region)
    ref_today = today or date.today()
    items = get_holidays_for_region(year, region, local_holidays=local_holidays)
    holiday_dates = {h.date for h in items}

    if year == ref_today.year:
        remaining = [h for h in items if h.date >= ref_today]
        next_h = remaining[0] if remaining else None
        active_month = ref_today.month
    elif year > ref_today.year:
        remaining = list(items)
        next_h = remaining[0] if remaining else None
        active_month = 1
    else:
        remaining = []
        next_h = None
        active_month = 1

    monthly_working = [count_working_days_in_month(year, m, holiday_dates) for m in range(1, 13)]
    next_payload = (
        {
            "date": next_h.date.isoformat(),
            "name": next_h.name,
            "scope": next_h.scope,
            "days_until": (next_h.date - ref_today).days,
        }
        if next_h is not None
        else None
    )

    return {
        "year": year,
        "region": region,
        "boe_reference": _BOE_REFERENCES.get(year, "Referencia algorítmica"),
        "is_canarias_insular_note": region == "Canarias",
        "holidays": [h.model_dump(mode="json") for h in items],
        "total_holidays": len(items),
        "remaining_holidays": len(remaining),
        "next_holiday": next_payload,
        "bridges_count": sum(1 for h in items if h.bridge_type != "none"),
        "working_days_current_month": monthly_working[active_month - 1],
        "active_month": active_month,
        "working_days_year": sum(monthly_working),
        "monthly_working_days": monthly_working,
    }


def export_holidays_ics(
    year: int, autonomous_region: str, holidays: Sequence[HolidayItem]
) -> bytes:
    """Serialize regional & local holidays into an RFC 5545 .ics calendar."""
    region = normalize_region_key(autonomous_region)
    cal = Calendar()
    cal.add("prodid", "-//FiscalTracker//Spanish Labor Calendar//ES")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", f"Festivos {region} {year} — FiscalTracker")

    scope_labels = {"national": "Nacional", "regional": "Autonómico", "local": "Local"}
    for h in holidays:
        ev = Event()
        ev.add("uid", f"ft-holiday-{h.date.isoformat()}-{h.scope}@fiscaltracker.es")
        ev.add("summary", f"[Festivo] {h.name}")
        ev.add("dtstart", h.date)
        ev.add("dtend", h.date + timedelta(days=1))
        ev.add("description", f"Ámbito: {scope_labels[h.scope]} ({region})")
        cal.add_component(ev)
    return bytes(cal.to_ical())


class LocalHolidayRepository:
    """Tenant-isolated CRUD for optional municipality holidays (max 2 per year/user)."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def list_for_year(self, user_id: UUID, fiscal_year: int) -> list[LocalHolidayRead]:
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = (
                select(UserLocalHoliday)
                .where(
                    UserLocalHoliday.user_id == user_id,
                    UserLocalHoliday.fiscal_year == fiscal_year,
                )
                .order_by(UserLocalHoliday.holiday_date.asc())
            )
            return [LocalHolidayRead.model_validate(r) for r in session.scalars(stmt).all()]

    def list_all(self, user_id: UUID) -> list[LocalHolidayRead]:
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = (
                select(UserLocalHoliday)
                .where(UserLocalHoliday.user_id == user_id)
                .order_by(UserLocalHoliday.holiday_date.asc())
            )
            return [LocalHolidayRead.model_validate(r) for r in session.scalars(stmt).all()]

    def replace_for_year(
        self, user_id: UUID, fiscal_year: int, items: Sequence[LocalHolidayInput]
    ) -> list[LocalHolidayRead]:
        if len(items) > 2:
            raise ValueError("Solo puedes configurar un máximo de 2 festivos locales por año.")
        seen_dates: set[date] = set()
        cleaned: list[LocalHolidayInput] = []
        for item in items:
            if item.holiday_date.year != fiscal_year:
                msg = f"La fecha {item.holiday_date.isoformat()} no pertenece a {fiscal_year}."
                raise ValueError(msg)
            if item.holiday_date in seen_dates:
                raise ValueError("No puedes repetir la misma fecha en ambos festivos locales.")
            seen_dates.add(item.holiday_date)
            cleaned.append(
                LocalHolidayInput(holiday_date=item.holiday_date, name=item.name.strip())
            )

        with self._db.session(tenant_user_id=user_id) as session:
            session.execute(
                delete(UserLocalHoliday).where(
                    UserLocalHoliday.user_id == user_id,
                    UserLocalHoliday.fiscal_year == fiscal_year,
                )
            )
            created: list[UserLocalHoliday] = []
            for entry in cleaned:
                row = UserLocalHoliday(
                    user_id=user_id,
                    fiscal_year=fiscal_year,
                    holiday_date=entry.holiday_date,
                    name=entry.name,
                )
                session.add(row)
                created.append(row)
            session.flush()
            return [LocalHolidayRead.model_validate(r) for r in created]
