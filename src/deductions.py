"""Comprehensive Spanish IRPF tax reliefs, deductions & regional allowances engine (LIRPF).

Implements the official 6-stage AEAT Renta settlement cascade:
  1. Work-related deductible expenses (Art. 19 LIRPF: union, bar, legal, mobility, disability)
  2. Taxable base reductions (Arts. 51-55 & 84 LIRPF: own/spouse pensions, joint filing, alimony)
  3. Extended Personal & Family Minimum (Arts. 57-60: age >=65/75, <3yo kids, disability)
  4. State Tax Quota deductions (Arts. 68-70, DA 50/58, DT 15/18, Law 49/2002, Art. 64/75)
  5. Differential Quota "negative tax" credits (Arts. 81 & 81 bis: maternity, large family)
  6. Autonomous Region deduction catalog (17 common-regime CCAA + Ceuta/Melilla + Foral notice)
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

_TWO = Decimal("0.01")
_ZERO = Decimal("0.00")

# Statutory caps & thresholds (LIRPF Spain)
MAX_PROFESSIONAL_COLLEGE_EUR = Decimal("500.00")
MAX_LEGAL_DEFENSE_EUR = Decimal("300.00")
GEOGRAPHIC_MOBILITY_BONUS_EUR = Decimal("2000.00")
ACTIVE_DISABILITY_33_EUR = Decimal("3500.00")
ACTIVE_DISABILITY_65_EUR = Decimal("7750.00")

SPOUSE_PENSION_MAX_EUR = Decimal("1000.00")
JOINT_FILING_BIPARENTAL_EUR = Decimal("3400.00")
JOINT_FILING_MONOPARENTAL_EUR = Decimal("2150.00")

AGE_65_INCREMENT_EUR = Decimal("1150.00")
AGE_75_INCREMENT_EUR = Decimal("1400.00")
CHILD_UNDER_3_INCREMENT_EUR = Decimal("2800.00")
ASCENDANT_65_EUR = Decimal("1150.00")
ASCENDANT_75_EXTRA_EUR = Decimal("1400.00")
DISABILITY_33_MIN_EUR = Decimal("3000.00")
DISABILITY_65_MIN_EUR = Decimal("9000.00")
DISABILITY_ASSISTANCE_EUR = Decimal("3000.00")
ALIMONY_MIN_INCREMENT_EUR = Decimal("1980.00")

MORTGAGE_PRE2013_BASE_CAP = Decimal("9040.00")
MORTGAGE_PRE2013_RATE = Decimal("0.15")

RENT_PRE2015_LOWER_BI = Decimal("17707.20")
RENT_PRE2015_UPPER_BI = Decimal("24107.20")
RENT_PRE2015_BASE_CAP = Decimal("9040.00")
RENT_PRE2015_SLOPE = Decimal("1.4125")
RENT_PRE2015_RATE = Decimal("0.1005")

DONATION_TIER1_EUR = Decimal("250.00")
DONATION_TIER1_RATE = Decimal("0.80")
DONATION_TIER2_RATE = Decimal("0.40")
DONATION_RECURRENT_RATE = Decimal("0.45")
DONATION_BASE_MAX_PCT = Decimal("0.10")

POLITICAL_DUES_BASE_CAP = Decimal("600.00")
POLITICAL_DUES_RATE = Decimal("0.20")

ENERGY_20_BASE_CAP = Decimal("5000.00")
ENERGY_40_BASE_CAP = Decimal("7500.00")
ENERGY_60_BASE_CAP = Decimal("5000.00")

# Art. 66 & 76 LIRPF Savings Income Scale (Base del Ahorro 2025/2026)
SAVINGS_IRPF_BRACKETS: tuple[tuple[Decimal | None, Decimal], ...] = (
    (Decimal("6000.00"), Decimal("0.19")),
    (Decimal("50000.00"), Decimal("0.21")),
    (Decimal("200000.00"), Decimal("0.23")),
    (Decimal("300000.00"), Decimal("0.27")),
    (None, Decimal("0.30")),
)
SAVINGS_LOSS_OFFSET_YIELD_CAP_PCT = Decimal("0.25")

EV_PURCHASE_BASE_CAP = Decimal("20000.00")
EV_CHARGER_BASE_CAP = Decimal("4000.00")
EV_RATE = Decimal("0.15")

STARTUP_BASE_CAP = Decimal("100000.00")
STARTUP_RATE = Decimal("0.50")

MATERNITY_PER_CHILD_EUR = Decimal("1200.00")
MATERNITY_DAYCARE_MAX_PER_CHILD_EUR = Decimal("1000.00")
LARGE_FAMILY_GENERAL_EUR = Decimal("1200.00")
LARGE_FAMILY_SPECIAL_EUR = Decimal("2400.00")
LARGE_FAMILY_EXTRA_CHILD_EUR = Decimal("600.00")
DISABILITY_CARE_PER_PERSON_EUR = Decimal("1200.00")
SINGLE_PARENT_2KIDS_EUR = Decimal("1200.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(_TWO, rounding=ROUND_HALF_UP)


# ==============================================================================
# Autonomous Region Catalog (17 Common-Regime CCAA + Ceuta/Melilla + Foral note)
# ==============================================================================


@dataclass(frozen=True, slots=True)
class RegionalDeductionRule:
    """Declarative rule for a regional IRPF deduction (cuota íntegra autonómica)."""

    id: str
    region: str
    category: str
    title: str
    description: str
    input_type: Literal["amount_pct", "count_fixed", "checkbox_fixed"]
    rate: Decimal = Decimal("0.00")
    fixed_amount: Decimal = Decimal("0.00")
    max_deduction: Decimal = Decimal("99999.00")
    max_income_individual: Decimal | None = None
    max_income_joint: Decimal | None = None
    max_age: int | None = None
    legal_ref: str = "Normativa Autonómica IRPF"
    unit_label: str = "Importe pagado (€)"


def _build_regional_rules() -> tuple[RegionalDeductionRule, ...]:
    R = RegionalDeductionRule
    D = Decimal
    return (
        # ---------------- MADRID ----------------
        R(
            id="mad_rent_young",
            region="Madrid",
            category="Vivienda",
            title="Alquiler vivienda habitual (<35 / <40 años desempleado)",
            description=(
                "30 % de las cantidades satisfechas por alquiler en Madrid, hasta 1.237,20 €/año "
                "(BI ≤ 26.414,22 € ind. / 37.322,20 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.30"),
            max_deduction=D("1237.20"),
            max_income_individual=D("26414.22"),
            max_income_joint=D("37322.20"),
            max_age=39,
            legal_ref="Art. 8 DL 1/2010 Madrid",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="mad_birth",
            region="Madrid",
            category="Familia",
            title="Nacimiento o adopción de hijos",
            description=(
                "721,70 € por cada hijo nacido o adoptado en el ejercicio "
                "(BI ≤ 30.930 € ind. / 37.322,20 € conj.)."
            ),
            input_type="count_fixed",
            fixed_amount=D("721.70"),
            max_deduction=D("7217.00"),
            max_income_individual=D("30930.00"),
            max_income_joint=D("37322.20"),
            legal_ref="Art. 4 DL 1/2010 Madrid",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="mad_schooling",
            region="Madrid",
            category="Educación",
            title="Gastos educativos (escolaridad, idiomas y uniforme)",
            description=(
                "15 % escolaridad, 15 % enseñanza de idiomas y 5 % uniforme "
                "(hasta 412,40 € - 1.031 € por hijo)."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("1031.00"),
            legal_ref="Art. 11 DL 1/2010 Madrid",
            unit_label="Gasto educativo elegible (€)",
        ),
        R(
            id="mad_care_minors",
            region="Madrid",
            category="Familia",
            title="Cuidado de hijos menores de 3 años (Seguridad Social empleado hogar)",
            description=(
                "25 % de cuotas SS por cuidado de menores de 3 años "
                "(hasta 463,95 €; 40 % familia numerosa hasta 618,60 €)."
            ),
            input_type="amount_pct",
            rate=D("0.25"),
            max_deduction=D("618.60"),
            legal_ref="Art. 10 bis DL 1/2010 Madrid",
            unit_label="Cuotas SS pagadas (€)",
        ),
        # ---------------- CATALUÑA ----------------
        R(
            id="cat_rent",
            region="Cataluña",
            category="Vivienda",
            title="Alquiler vivienda habitual (jóvenes ≤32, paro o discapacidad)",
            description=(
                "10 % del alquiler anual hasta 300 € (600 € si familia numerosa/monoparental), "
                "BI ≤ 20.000 € ind. / 30.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("600.00"),
            max_income_individual=D("20000.00"),
            max_income_joint=D("30000.00"),
            legal_ref="Art. 612-1 Codi Tributari Cat.",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="cat_birth",
            region="Cataluña",
            category="Familia",
            title="Nacimiento o adopción de hijo",
            description=(
                "150 € por progenitor (300 € si declaración conjunta o monoparental) "
                "por cada hijo nacido o adoptado."
            ),
            input_type="count_fixed",
            fixed_amount=D("150.00"),
            max_deduction=D("1500.00"),
            legal_ref="Art. 611-1 Codi Tributari Cat.",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="cat_mortgage_rehab",
            region="Cataluña",
            category="Vivienda",
            title="Rehabilitación de vivienda habitual",
            description=(
                "1,5 % de las cantidades satisfechas por rehabilitación de vivienda habitual "
                "(base máx. 9.040 € -> 135,60 €)."
            ),
            input_type="amount_pct",
            rate=D("0.015"),
            max_deduction=D("135.60"),
            legal_ref="Art. 612-2 Codi Tributari Cat.",
            unit_label="Importe rehabilitación (€)",
        ),
        # ---------------- ANDALUCÍA ----------------
        R(
            id="and_rent",
            region="Andalucía",
            category="Vivienda",
            title="Alquiler vivienda habitual (<35 años o >65 años)",
            description=(
                "15 % del alquiler anual hasta 600 € (900 € si discapacidad), "
                "BI ≤ 25.000 € ind. / 30.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("600.00"),
            max_income_individual=D("25000.00"),
            max_income_joint=D("30000.00"),
            legal_ref="Art. 14 Ley 5/2021 Andalucía",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="and_birth",
            region="Andalucía",
            category="Familia",
            title="Nacimiento, adopción o acogimiento de hijos",
            description=(
                "200 € por cada hijo nacido o adoptado (400 € en municipios despoblados), "
                "BI ≤ 25.000 € ind. / 30.000 € conj."
            ),
            input_type="count_fixed",
            fixed_amount=D("200.00"),
            max_deduction=D("2000.00"),
            max_income_individual=D("25000.00"),
            max_income_joint=D("30000.00"),
            legal_ref="Art. 15 Ley 5/2021 Andalucía",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="and_schooling",
            region="Andalucía",
            category="Educación",
            title="Gastos educativos (idiomas e informática hijos)",
            description=(
                "15 % gastos de idiomas o informática hasta 150 € por hijo "
                "(BI ≤ 80.000 € ind.)."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("150.00"),
            max_income_individual=D("80000.00"),
            max_income_joint=D("100000.00"),
            legal_ref="Art. 21 Ley 5/2021 Andalucía",
            unit_label="Gasto idiomas/informática (€)",
        ),
        R(
            id="and_domestic_help",
            region="Andalucía",
            category="Familia",
            title="Ayuda doméstica (cotización SS empleado del hogar)",
            description=(
                "20 % de la cuota a la Seguridad Social por empleado del hogar hasta 500 €/año."
            ),
            input_type="amount_pct",
            rate=D("0.20"),
            max_deduction=D("500.00"),
            legal_ref="Art. 17 Ley 5/2021 Andalucía",
            unit_label="Cuotas SS empleado hogar (€)",
        ),
        # ---------------- COMUNIDAD VALENCIANA ----------------
        R(
            id="val_sport",
            region="Comunidad Valenciana",
            category="Salud y Deporte",
            title="Práctica deportiva y actividades saludables (gimnasio, clubes)",
            description=(
                "30 % de cuotas de gimnasio, clubes o federaciones deportivas hasta 150 €/año "
                "(BI ≤ 32.000 € ind. / 48.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.30"),
            max_deduction=D("150.00"),
            max_income_individual=D("32000.00"),
            max_income_joint=D("48000.00"),
            legal_ref="Art. 4.Uno.ad Ley 13/1997 CV",
            unit_label="Cuotas gimnasio/deporte (€)",
        ),
        R(
            id="val_health",
            region="Comunidad Valenciana",
            category="Salud y Deporte",
            title="Gastos sanitarios (dentista, óptica, salud mental)",
            description=(
                "30 % en dentista, óptica o salud mental hasta 150 €/año por concepto "
                "(BI ≤ 32.000 € ind. / 48.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.30"),
            max_deduction=D("150.00"),
            max_income_individual=D("32000.00"),
            max_income_joint=D("48000.00"),
            legal_ref="Art. 4.Uno.ae Ley 13/1997 CV",
            unit_label="Gastos dentista/óptica/psicólogo (€)",
        ),
        R(
            id="val_rent",
            region="Comunidad Valenciana",
            category="Vivienda",
            title="Alquiler vivienda habitual (general / jóvenes ≤35)",
            description=(
                "20 % del alquiler hasta 800 € (25 % hasta 950 € si ≤35 años), "
                "BI ≤ 30.000 € ind. / 47.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.20"),
            max_deduction=D("950.00"),
            max_income_individual=D("30000.00"),
            max_income_joint=D("47000.00"),
            legal_ref="Art. 4.Uno.n Ley 13/1997 CV",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="val_daycare",
            region="Comunidad Valenciana",
            category="Familia",
            title="Guardería y primer ciclo educación infantil (<3 años)",
            description=(
                "15 % de gastos de custodia en guarderías hasta 297 € por hijo < 3 años "
                "(BI ≤ 30.000 € ind. / 47.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("297.00"),
            max_income_individual=D("30000.00"),
            max_income_joint=D("47000.00"),
            legal_ref="Art. 4.Uno.e Ley 13/1997 CV",
            unit_label="Gasto anual guardería (€)",
        ),
        R(
            id="val_solar",
            region="Comunidad Valenciana",
            category="Energía",
            title="Instalación autoconsumo solar o energías renovables en vivienda",
            description=(
                "40 % de inversiones en energías renovables en vivienda habitual "
                "(base máx. 8.800 €)."
            ),
            input_type="amount_pct",
            rate=D("0.40"),
            max_deduction=D("3520.00"),
            legal_ref="Art. 4.Uno.o Ley 13/1997 CV",
            unit_label="Inversión placas/renovables (€)",
        ),
        # ---------------- GALICIA ----------------
        R(
            id="gal_rent_young",
            region="Galicia",
            category="Vivienda",
            title="Alquiler de vivienda habitual por jóvenes (≤35 años)",
            description=(
                "10 % del alquiler hasta 300 € (20 % hasta 600 € si ≥2 hijos menores), "
                "BI ≤ 22.000 €."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("600.00"),
            max_income_individual=D("22000.00"),
            max_income_joint=D("22000.00"),
            max_age=35,
            legal_ref="Art. 5.Tres DL 1/2011 Galicia",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="gal_birth",
            region="Galicia",
            category="Familia",
            title="Nacimiento o adopción de hijos",
            description=(
                "300 € por el primer hijo (hasta 1.200 € - 2.400 € en sucesivos según renta)."
            ),
            input_type="count_fixed",
            fixed_amount=D("300.00"),
            max_deduction=D("2400.00"),
            legal_ref="Art. 5.Uno DL 1/2011 Galicia",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="gal_daycare",
            region="Galicia",
            category="Familia",
            title="Cuidado de hijos menores (guarderías o empleado hogar)",
            description=(
                "30 % en escuelas infantiles o empleado hogar hasta 400 € (600 € ≥2 hijos), "
                "BI ≤ 22.000 € ind. / 31.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.30"),
            max_deduction=D("600.00"),
            max_income_individual=D("22000.00"),
            max_income_joint=D("31000.00"),
            legal_ref="Art. 5.Dos DL 1/2011 Galicia",
            unit_label="Gasto cuidado hijos (€)",
        ),
        # ---------------- ARAGÓN ----------------
        R(
            id="ara_birth",
            region="Aragón",
            category="Familia",
            title="Nacimiento o adopción de hijos (3.er hijo o despoblación)",
            description=(
                "500 € por nacimiento/adopción de 3.er hijo o sucesivos "
                "(600 € si renta < 35.000 € o municipio rural)."
            ),
            input_type="count_fixed",
            fixed_amount=D("500.00"),
            max_deduction=D("1800.00"),
            legal_ref="Art. 110-1 DL 1/2005 Aragón",
            unit_label="N.º hijos aplicables",
        ),
        R(
            id="ara_daycare",
            region="Aragón",
            category="Familia",
            title="Gastos de guardería de hijos menores de 3 años",
            description=(
                "15 % de gastos de guardería hasta 250 € por hijo "
                "(BI ≤ 35.000 € ind. / 50.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("250.00"),
            max_income_individual=D("35000.00"),
            max_income_joint=D("50000.00"),
            legal_ref="Art. 110-13 DL 1/2005 Aragón",
            unit_label="Gasto anual guardería (€)",
        ),
        R(
            id="ara_books",
            region="Aragón",
            category="Educación",
            title="Libros de texto y material escolar",
            description=(
                "100 % de compra de libros de texto y material escolar "
                "(hasta 75 € - 150 € según renta)."
            ),
            input_type="amount_pct",
            rate=D("1.00"),
            max_deduction=D("150.00"),
            max_income_individual=D("25000.00"),
            max_income_joint=D("40000.00"),
            legal_ref="Art. 110-9 DL 1/2005 Aragón",
            unit_label="Gasto libros/material (€)",
        ),
        # ---------------- ASTURIAS ----------------
        R(
            id="ast_rent",
            region="Asturias",
            category="Vivienda",
            title="Arrendamiento de vivienda habitual",
            description=(
                "10 % del alquiler hasta 500 € (20 % hasta 1.000 € en concejos rurales), "
                "BI ≤ 35.000 € ind. / 45.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("500.00"),
            max_income_individual=D("35000.00"),
            max_income_joint=D("45000.00"),
            legal_ref="Art. 14 bis DL 2/2014 Asturias",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="ast_daycare",
            region="Asturias",
            category="Familia",
            title="Gastos en centros de educación infantil (0-3 años)",
            description=(
                "15 % escuelas infantiles hasta 500 €/hijo (30 % hasta 1.000 € rural), "
                "BI ≤ 26.000 € ind."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("500.00"),
            max_income_individual=D("26000.00"),
            max_income_joint=D("37000.00"),
            legal_ref="Art. 14 undecies DL 2/2014 Asturias",
            unit_label="Gasto guardería (€)",
        ),
        R(
            id="ast_books",
            region="Asturias",
            category="Educación",
            title="Libros de texto y material escolar",
            description=(
                "Hasta 100 € por hijo en libros de texto de Primaria y ESO (con límite de renta)."
            ),
            input_type="amount_pct",
            rate=D("1.00"),
            max_deduction=D("100.00"),
            max_income_individual=D("26000.00"),
            max_income_joint=D("37000.00"),
            legal_ref="Art. 14 septies DL 2/2014 Asturias",
            unit_label="Gasto libros/material (€)",
        ),
        # ---------------- ISLAS BALEARES ----------------
        R(
            id="bal_rent",
            region="Islas Baleares",
            category="Vivienda",
            title="Alquiler de vivienda habitual (<36 años, discapacidad o fam. numerosa)",
            description=(
                "15 % hasta 530 € (20 % hasta 650 € para menores de 30 años), "
                "BI ≤ 33.000 € ind. / 52.800 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("650.00"),
            max_income_individual=D("33000.00"),
            max_income_joint=D("52800.00"),
            legal_ref="Art. 3 bis DL 1/2014 Baleares",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="bal_books",
            region="Islas Baleares",
            category="Educación",
            title="Libros de texto escolares",
            description=(
                "100 % del importe de libros de texto hasta 220 € por hijo "
                "(BI ≤ 33.000 € ind. / 52.800 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("1.00"),
            max_deduction=D("220.00"),
            max_income_individual=D("33000.00"),
            max_income_joint=D("52800.00"),
            legal_ref="Art. 4 bis DL 1/2014 Baleares",
            unit_label="Gasto libros de texto (€)",
        ),
        R(
            id="bal_daycare",
            region="Islas Baleares",
            category="Familia",
            title="Gastos de conciliación y guardería (<6 años)",
            description=(
                "40 % de gastos de escuelas infantiles o custodia hasta 660 €/año "
                "(BI ≤ 33.000 € ind. / 52.800 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.40"),
            max_deduction=D("660.00"),
            max_income_individual=D("33000.00"),
            max_income_joint=D("52800.00"),
            legal_ref="Art. 4 sexies DL 1/2014 Baleares",
            unit_label="Gasto guardería (€)",
        ),
        # ---------------- CANARIAS ----------------
        R(
            id="can_rent",
            region="Canarias",
            category="Vivienda",
            title="Alquiler de vivienda habitual",
            description=(
                "24 % del alquiler anual hasta 740 € "
                "(BI ≤ 22.000 € ind. / 33.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.24"),
            max_deduction=D("740.00"),
            max_income_individual=D("22000.00"),
            max_income_joint=D("33000.00"),
            legal_ref="Art. 15 DL 1/2009 Canarias",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="can_health",
            region="Canarias",
            category="Salud y Deporte",
            title="Gastos de enfermedad (médicos, dentista, óptica)",
            description=(
                "12 % gastos médicos, dentista o gafas hasta 500 € ind. / 700 € conj. "
                "(BI ≤ 42.900 € ind. / 57.200 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.12"),
            max_deduction=D("500.00"),
            max_income_individual=D("42900.00"),
            max_income_joint=D("57200.00"),
            legal_ref="Art. 16 bis DL 1/2009 Canarias",
            unit_label="Gastos médicos/óptica (€)",
        ),
        R(
            id="can_daycare",
            region="Canarias",
            category="Familia",
            title="Gastos de guardería (<3 años)",
            description=(
                "18 % de gastos de guardería hasta 480 € por hijo < 3 años "
                "(BI ≤ 42.900 € ind. / 57.200 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.18"),
            max_deduction=D("480.00"),
            max_income_individual=D("42900.00"),
            max_income_joint=D("57200.00"),
            legal_ref="Art. 11 bis DL 1/2009 Canarias",
            unit_label="Gasto anual guardería (€)",
        ),
        # ---------------- CANTABRIA ----------------
        R(
            id="cnt_rent",
            region="Cantabria",
            category="Vivienda",
            title="Alquiler vivienda habitual (<35 años o >65 años)",
            description=(
                "10 % del alquiler anual hasta 300 € ind. / 600 € conj. "
                "(BI ≤ 22.946 € ind. / 31.485 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("300.00"),
            max_income_individual=D("22946.00"),
            max_income_joint=D("31485.00"),
            legal_ref="Art. 2.1 DL 62/2008 Cantabria",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="cnt_health",
            region="Cantabria",
            category="Salud y Deporte",
            title="Gastos de enfermedad",
            description=(
                "10 % honorarios médicos/dentales no cubiertos hasta 500 € ind. / 700 € conj. "
                "(BI ≤ 22.946 € ind.)."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("500.00"),
            max_income_individual=D("22946.00"),
            max_income_joint=D("31485.00"),
            legal_ref="Art. 2.7 DL 62/2008 Cantabria",
            unit_label="Gastos médicos (€)",
        ),
        R(
            id="cnt_daycare",
            region="Cantabria",
            category="Familia",
            title="Gastos de guardería (<3 años)",
            description=(
                "15 % de gastos de guardería hasta 300 € por hijo "
                "(BI ≤ 22.946 € ind. / 31.485 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("300.00"),
            max_income_individual=D("22946.00"),
            max_income_joint=D("31485.00"),
            legal_ref="Art. 2.11 DL 62/2008 Cantabria",
            unit_label="Gasto anual guardería (€)",
        ),
        # ---------------- CASTILLA-LA MANCHA ----------------
        R(
            id="clm_rent_young",
            region="Castilla-La Mancha",
            category="Vivienda",
            title="Alquiler vivienda habitual (<36 años)",
            description=(
                "15 % del alquiler anual hasta 450 € (20 % hasta 612 € rural), "
                "BI ≤ 12.500 € ind. / 25.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("450.00"),
            max_income_individual=D("12500.00"),
            max_income_joint=D("25000.00"),
            max_age=35,
            legal_ref="Art. 12 bis Ley 8/2013 CLM",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="clm_birth",
            region="Castilla-La Mancha",
            category="Familia",
            title="Nacimiento o adopción de hijos",
            description=(
                "100 € por 1.er hijo, 500 € por 2.º hijo, 900 € por 3.º o sucesivos "
                "(incremento en zonas despobladas)."
            ),
            input_type="count_fixed",
            fixed_amount=D("100.00"),
            max_deduction=D("1800.00"),
            max_income_individual=D("27000.00"),
            max_income_joint=D("36000.00"),
            legal_ref="Art. 1 Ley 8/2013 CLM",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="clm_books",
            region="Castilla-La Mancha",
            category="Educación",
            title="Libros de texto e idiomas",
            description=(
                "100 % en libros de texto y 15 % en idiomas "
                "(topes entre 100 € y 300 € según renta)."
            ),
            input_type="amount_pct",
            rate=D("1.00"),
            max_deduction=D("200.00"),
            max_income_individual=D("18000.00"),
            max_income_joint=D("36000.00"),
            legal_ref="Art. 8 Ley 8/2013 CLM",
            unit_label="Gasto libros/idiomas (€)",
        ),
        # ---------------- CASTILLA Y LEÓN ----------------
        R(
            id="cyl_rent_young",
            region="Castilla y León",
            category="Vivienda",
            title="Alquiler vivienda habitual (<36 años)",
            description=(
                "20 % del alquiler anual hasta 459 € (25 % hasta 612 € rural), "
                "BI ≤ 18.900 € ind. / 31.500 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.20"),
            max_deduction=D("612.00"),
            max_income_individual=D("18900.00"),
            max_income_joint=D("31500.00"),
            max_age=35,
            legal_ref="Art. 7 ter DL 1/2013 CyL",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="cyl_birth",
            region="Castilla y León",
            category="Familia",
            title="Nacimiento o adopción de hijos",
            description=(
                "Desde 1.010 € (1.er hijo), 1.475 € (2.º) o 2.351 € (3.º), +40 % rural "
                "(BI ≤ 18.900 € ind. / 31.500 € conj.)."
            ),
            input_type="count_fixed",
            fixed_amount=D("1010.00"),
            max_deduction=D("4702.00"),
            max_income_individual=D("18900.00"),
            max_income_joint=D("31500.00"),
            legal_ref="Art. 4 DL 1/2013 CyL",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="cyl_daycare",
            region="Castilla y León",
            category="Familia",
            title="Cuidado de hijos menores de 4 años",
            description=(
                "30 % empleado hogar hasta 322 € o 100 % guardería hasta 1.320 € "
                "(BI ≤ 18.900 € ind. / 31.500 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("1.00"),
            max_deduction=D("1320.00"),
            max_income_individual=D("18900.00"),
            max_income_joint=D("31500.00"),
            legal_ref="Art. 5 DL 1/2013 CyL",
            unit_label="Gasto guardería (<4 años) (€)",
        ),
        # ---------------- EXTREMADURA ----------------
        R(
            id="ext_rent",
            region="Extremadura",
            category="Vivienda",
            title="Alquiler vivienda habitual (<36 años, familia numerosa o discapacidad)",
            description=(
                "30 % del alquiler anual hasta 1.000 € (1.500 € en municipios <3.000 hab.), "
                "BI ≤ 28.000 € ind. / 45.000 € conj."
            ),
            input_type="amount_pct",
            rate=D("0.30"),
            max_deduction=D("1000.00"),
            max_income_individual=D("28000.00"),
            max_income_joint=D("45000.00"),
            legal_ref="Art. 9 quinquies DL 1/2018 Ext.",
            unit_label="Alquiler anual pagado (€)",
        ),
        R(
            id="ext_daycare",
            region="Extremadura",
            category="Familia",
            title="Cuidado de hijos menores de 14 años (o guardería)",
            description=(
                "10 % de gastos en guarderías/cuidadores hasta 400 € por unidad familiar "
                "(BI ≤ 28.000 € ind. / 45.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("400.00"),
            max_income_individual=D("28000.00"),
            max_income_joint=D("45000.00"),
            legal_ref="Art. 5 DL 1/2018 Ext.",
            unit_label="Gasto guardería/cuidado (€)",
        ),
        # ---------------- LA RIOJA ----------------
        R(
            id="rio_sport",
            region="La Rioja",
            category="Salud y Deporte",
            title="Gastos por ejercicio físico y práctica deportiva",
            description=(
                "30 % de gastos en gimnasios, clubes y actividades deportivas hasta 300 € "
                "(100 % si ≥65 años o discapacidad)."
            ),
            input_type="amount_pct",
            rate=D("0.30"),
            max_deduction=D("300.00"),
            legal_ref="Art. 32.16 Ley 10/2017 La Rioja",
            unit_label="Gasto deporte/gimnasio (€)",
        ),
        R(
            id="rio_birth",
            region="La Rioja",
            category="Familia",
            title="Nacimiento o adopción de hijos",
            description="600 € por el 1.er hijo, 750 € por el 2.º y 900 € por el 3.º o sucesivos.",
            input_type="count_fixed",
            fixed_amount=D("600.00"),
            max_deduction=D("2250.00"),
            legal_ref="Art. 32.1 Ley 10/2017 La Rioja",
            unit_label="N.º hijos nacidos/adoptados este año",
        ),
        R(
            id="rio_ev",
            region="La Rioja",
            category="Energía",
            title="Compra de vehículo eléctrico nuevo (adicional autonómica)",
            description=(
                "15 % sobre la adquisición de vehículos eléctricos puros "
                "o bicicletas eléctricas urbanas."
            ),
            input_type="amount_pct",
            rate=D("0.15"),
            max_deduction=D("4500.00"),
            legal_ref="Art. 32.13 Ley 10/2017 La Rioja",
            unit_label="Precio compra vehículo (€)",
        ),
        # ---------------- REGIÓN DE MURCIA ----------------
        R(
            id="mur_daycare",
            region="Región de Murcia",
            category="Familia",
            title="Gastos de guardería (<3 años)",
            description=(
                "20 % de los gastos educativos de primer ciclo infantil hasta 1.000 € por hijo "
                "(BI ≤ 30.000 € ind. / 50.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.20"),
            max_deduction=D("1000.00"),
            max_income_individual=D("30000.00"),
            max_income_joint=D("50000.00"),
            legal_ref="Art. 1.Uno DL 1/2010 Murcia",
            unit_label="Gasto anual guardería (€)",
        ),
        R(
            id="mur_books",
            region="Región de Murcia",
            category="Educación",
            title="Material escolar, libros de texto e idiomas",
            description=(
                "120 € por hijo en libros/material + 15 % idiomas hasta 300 € "
                "(con límite de renta)."
            ),
            input_type="amount_pct",
            rate=D("1.00"),
            max_deduction=D("300.00"),
            max_income_individual=D("20000.00"),
            max_income_joint=D("40000.00"),
            legal_ref="Art. 1.Tres DL 1/2010 Murcia",
            unit_label="Gasto escolar elegible (€)",
        ),
        R(
            id="mur_rent_young",
            region="Región de Murcia",
            category="Vivienda",
            title="Arrendamiento de vivienda habitual (<40 años / fam. numerosa)",
            description=(
                "10 % del alquiler anual hasta 300 € "
                "(BI ≤ 24.380 € ind. / 40.000 € conj.)."
            ),
            input_type="amount_pct",
            rate=D("0.10"),
            max_deduction=D("300.00"),
            max_income_individual=D("24380.00"),
            max_income_joint=D("40000.00"),
            max_age=39,
            legal_ref="Art. 1.Doce DL 1/2010 Murcia",
            unit_label="Alquiler anual pagado (€)",
        ),
    )


REGIONAL_DEDUCTIONS_CATALOG: tuple[RegionalDeductionRule, ...] = _build_regional_rules()
_RULES_BY_ID: dict[str, RegionalDeductionRule] = {r.id: r for r in REGIONAL_DEDUCTIONS_CATALOG}

FORAL_REGIONS = {
    "Navarra (Régimen Foral — ref.)",
    "País Vasco (Régimen Foral — ref.)",
}


# ==============================================================================
# Pydantic Input & Output Schemas
# ==============================================================================


class TaxDeductionsInput(BaseModel):
    """Complete per-year taxpayer relief & deduction inputs across all 6 LIRPF stages."""

    # Level 1: Work-related deductible expenses (Art. 19 LIRPF)
    union_dues_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("20000.00"))
    professional_college_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("20000.00"))
    legal_defense_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("20000.00"))
    geographic_mobility: bool = Field(default=False)
    active_worker_disability: Literal["none", "33_64", "65_plus"] = Field(default="none")

    # Level 2: Taxable Base reductions (Arts. 51-55 & 84 LIRPF)
    spouse_pension_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("10000.00"))
    joint_filing_mode: Literal["individual", "biparental", "monoparental"] = Field(
        default="individual"
    )
    compensatory_pension_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("200000.00")
    )

    # Level 3: Personal & Family Minimum extensions (Arts. 57-60 LIRPF)
    taxpayer_age: int = Field(default=30, ge=16, le=120)
    children_under_3_count: int = Field(default=0, ge=0, le=10)
    ascendants_65_count: int = Field(default=0, ge=0, le=4)
    ascendants_75_count: int = Field(default=0, ge=0, le=4)
    taxpayer_disability: Literal["none", "33_64", "65_plus"] = Field(default="none")
    taxpayer_disability_assistance: bool = Field(default=False)
    dependents_disability_33_count: int = Field(default=0, ge=0, le=10)
    dependents_disability_65_count: int = Field(default=0, ge=0, le=10)
    dependents_disability_assistance_count: int = Field(default=0, ge=0, le=10)

    # Level 4: State Quota deductions (Arts. 68-70, DA 50/58, DT 15/18, Law 49/2002)
    mortgage_pre_2013_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("100000.00"))
    rent_pre_2015_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("100000.00"))
    donations_ngo_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("200000.00"))
    donations_ngo_recurrent: bool = Field(default=False)
    political_party_dues_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("20000.00"))
    energy_efficiency_20_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("100000.00")
    )
    energy_efficiency_40_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("100000.00")
    )
    energy_efficiency_60_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("100000.00")
    )
    ev_purchase_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("200000.00"))
    ev_charger_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("50000.00"))
    startup_investment_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("500000.00"))
    ceuta_melilla_resident: bool = Field(default=False)
    child_alimony_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("200000.00"))

    # Level 5: Negative / Differential Quota deductions (Arts. 81 & 81 bis)
    maternity_children_count: int = Field(default=0, ge=0, le=10)
    maternity_daycare_eur: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("50000.00"))
    maternity_already_received_advance: bool = Field(default=False)
    large_family_category: Literal["none", "general", "especial"] = Field(default="none")
    large_family_extra_children: int = Field(default=0, ge=0, le=15)
    large_family_already_received_advance: bool = Field(default=False)
    disability_care_dependents_count: int = Field(default=0, ge=0, le=10)
    disability_care_already_received_advance: bool = Field(default=False)
    single_parent_2_children: bool = Field(default=False)
    single_parent_already_received_advance: bool = Field(default=False)

    # Level 6: Autonomous Region rules & custom fallback
    regional_items: dict[str, Decimal] = Field(default_factory=dict)
    other_autonomic_deduction_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("50000.00")
    )

    # Level 7: Base Imponible del Ahorro (Arts. 25, 49, 66 & 76 LIRPF)
    savings_interest_dividends_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("10000000.00")
    )
    savings_capital_gains_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("10000000.00")
    )
    savings_capital_losses_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("10000000.00")
    )
    savings_withholdings_eur: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("5000000.00")
    )

    def has_any_active_input(self) -> bool:
        """Return True if at least one non-default deduction/relief parameter is set."""
        defaults = TaxDeductionsInput()
        for name in type(self).model_fields:
            if getattr(self, name) != getattr(defaults, name):
                if name == "regional_items":
                    if any(v > _ZERO for v in self.regional_items.values()):
                        return True
                    continue
                return True
        return False


class AppliedDeductionLine(BaseModel):
    """Human-readable audit line for a single applied relief or deduction."""

    level: str
    label: str
    legal_ref: str
    deducted_base_or_quota: Decimal
    tax_savings_eur: Decimal
    note: str = ""


class RegionalEligibilityItem(BaseModel):
    """Catalog entry enriched with real-time eligibility check against taxpayer profile."""

    id: str
    category: str
    title: str
    description: str
    input_type: str
    rate: str
    fixed_amount: str
    max_deduction: str
    max_income_individual: str | None = None
    max_income_joint: str | None = None
    max_age: int | None = None
    legal_ref: str
    unit_label: str
    eligible: bool = True
    ineligible_reason: str = ""
    entered_value: str = "0.00"
    computed_deduction: str = "0.00"


class IrpfBracketSlice(BaseModel):
    """Single combined state + regional IRPF bracket slice for visual waterfall."""

    from_eur: Decimal
    to_eur: Decimal | None = None
    state_rate_pct: Decimal
    autonomic_rate_pct: Decimal
    combined_rate_pct: Decimal
    amount_in_bracket: Decimal
    tax_in_bracket: Decimal
    fill_pct: Decimal
    is_current_marginal: bool = False


class OptimizationTip(BaseModel):
    """Actionable year-end tax optimization suggestion with estimated EUR savings."""

    category: str
    title: str
    description: str
    estimated_savings_eur: Decimal
    priority: Literal["high", "medium", "info"] = "medium"


class JointVsIndividualResult(BaseModel):
    """Comparison between 2 separate individual Renta filings vs. 1 joint filing."""

    taxpayer_individual_irpf: Decimal
    spouse_individual_irpf: Decimal
    individual_total_irpf: Decimal
    joint_total_irpf: Decimal
    recommended_mode: Literal["joint", "individual"]
    savings_eur: Decimal
    spouse_estimated_ss: Decimal
    verdict_es: str
    verdict_en: str


class DeductionCalculationBreakdown(BaseModel):
    """Full AEAT cascade calculation output comparing baseline vs. deductions-adjusted IRPF."""

    baseline_irpf_liability: Decimal
    final_irpf_liability: Decimal
    total_tax_savings_eur: Decimal

    # Waterfall intermediates
    taxable_gross: Decimal
    annual_ss: Decimal
    work_expenses_total: Decimal
    art20_reduction: Decimal
    general_taxable_income: Decimal  # Base imponible general
    base_reductions_total: Decimal  # Pensiones + conjunta + compensatoria
    liquidable_base: Decimal  # Base liquidable general
    personal_family_minimum: Decimal

    state_gross_quota: Decimal
    autonomic_gross_quota: Decimal
    state_quota_deductions: Decimal
    autonomic_quota_deductions: Decimal
    ceuta_melilla_bonus: Decimal
    net_quota_before_negative: Decimal
    negative_deductions_total: Decimal
    savings_taxable_base: Decimal = Decimal("0.00")
    savings_base_tax: Decimal = Decimal("0.00")
    savings_withholdings_applied: Decimal = Decimal("0.00")

    is_beckham_regime: bool = False
    is_foral_region: bool = False
    warnings: list[str] = Field(default_factory=list)
    applied_items: list[AppliedDeductionLine] = Field(default_factory=list)
    regional_items_status: list[RegionalEligibilityItem] = Field(default_factory=list)
    brackets_breakdown: list[IrpfBracketSlice] = Field(default_factory=list)
    marginal_rate_pct: Decimal = Decimal("0.00")
    effective_rate_pct: Decimal = Decimal("0.00")
    next_1000_eur_net_gain: Decimal = Decimal("1000.00")
    optimization_tips: list[OptimizationTip] = Field(default_factory=list)


# ==============================================================================
# Core AEAT Waterfall Calculation
# ==============================================================================


def get_rules_for_region(region: str) -> list[RegionalDeductionRule]:
    """Return catalog rules matching an autonomous region."""
    return [r for r in REGIONAL_DEDUCTIONS_CATALOG if r.region == region]


def get_deductions_catalog(region: str = "Madrid") -> dict[str, Any]:
    """Serialize regional deduction rules + legal metadata for frontend UI."""
    rules = get_rules_for_region(region)
    return {
        "region": region,
        "is_foral": region in FORAL_REGIONS,
        "rules": [
            {
                "id": r.id,
                "category": r.category,
                "title": r.title,
                "description": r.description,
                "input_type": r.input_type,
                "rate": str(r.rate),
                "fixed_amount": str(r.fixed_amount),
                "max_deduction": str(r.max_deduction),
                "max_income_individual": (
                    str(r.max_income_individual) if r.max_income_individual is not None else None
                ),
                "max_income_joint": (
                    str(r.max_income_joint) if r.max_income_joint is not None else None
                ),
                "max_age": r.max_age,
                "legal_ref": r.legal_ref,
                "unit_label": r.unit_label,
            }
            for r in rules
        ],
    }


def _evaluate_rule_eligibility(
    rule: RegionalDeductionRule,
    *,
    general_taxable_income: Decimal,
    is_joint: bool,
    taxpayer_age: int,
) -> tuple[bool, str]:
    income_cap = rule.max_income_joint if is_joint else rule.max_income_individual
    if income_cap is not None and general_taxable_income > income_cap:
        return (
            False,
            f"Base imponible ({general_taxable_income:,.2f} €) > límite ({income_cap:,.2f} €)",
        )
    if rule.max_age is not None and taxpayer_age > rule.max_age:
        return (False, f"Edad ({taxpayer_age} años) > límite autonómico ({rule.max_age} años)")
    return (True, "")


def _compute_quotas(
    *,
    liquidable_base: Decimal,
    personal_family_minimum: Decimal,
    child_alimony_eur: Decimal,
    state_brackets: tuple[tuple[Decimal | None, Decimal], ...],
    autonomic_brackets: tuple[tuple[Decimal | None, Decimal], ...],
    progressive_fn: Any,
) -> tuple[Decimal, Decimal]:
    """Compute state & autonomic gross quota with optional Art. 64/75 child alimony split."""
    if liquidable_base <= _ZERO:
        return _ZERO, _ZERO

    apply_alimony_split = (
        child_alimony_eur > _ZERO and child_alimony_eur < liquidable_base
    )
    if apply_alimony_split:
        remainder_base = liquidable_base - child_alimony_eur
        alimony_base = child_alimony_eur
        eff_min = personal_family_minimum + ALIMONY_MIN_INCREMENT_EUR
        state_gross = progressive_fn(remainder_base, state_brackets) + progressive_fn(
            alimony_base, state_brackets
        )
        auto_gross = progressive_fn(remainder_base, autonomic_brackets) + progressive_fn(
            alimony_base, autonomic_brackets
        )
        min_state = progressive_fn(min(liquidable_base, eff_min), state_brackets)
        min_auto = progressive_fn(min(liquidable_base, eff_min), autonomic_brackets)
    else:
        eff_min = min(liquidable_base, personal_family_minimum)
        state_gross = progressive_fn(liquidable_base, state_brackets)
        auto_gross = progressive_fn(liquidable_base, autonomic_brackets)
        min_state = progressive_fn(eff_min, state_brackets)
        min_auto = progressive_fn(eff_min, autonomic_brackets)

    return (
        _q(max(_ZERO, state_gross - min_state)),
        _q(max(_ZERO, auto_gross - min_auto)),
    )


def _lookup_rate(
    midpoint: Decimal,
    brackets: tuple[tuple[Decimal | None, Decimal], ...],
) -> Decimal:
    """Return marginal tax rate from a progressive bracket tuple for a slice midpoint."""
    for upper, rate in brackets:
        if upper is None or midpoint <= upper:
            return rate
    return brackets[-1][1] if brackets else _ZERO


def compute_irpf_brackets_breakdown(
    *,
    liquidable_base: Decimal,
    autonomous_region: str,
    is_beckham_regime: bool,
    final_irpf_liability: Decimal,
    taxable_gross: Decimal,
) -> tuple[list[IrpfBracketSlice], Decimal, Decimal, Decimal]:
    """Build combined state+regional IRPF bracket bars + marginal/effective summary."""
    from src.engine import (
        AUTONOMIC_IRPF_BRACKETS,
        BECKHAM_LOWER_RATE,
        BECKHAM_THRESHOLD,
        BECKHAM_UPPER_RATE,
        STATE_IRPF_BRACKETS,
    )

    if taxable_gross <= _ZERO:
        return [], _ZERO, _ZERO, Decimal("1000.00")

    effective_rate = max(
        _ZERO, _q((final_irpf_liability / taxable_gross) * Decimal("100"))
    )

    if is_beckham_regime:
        slices = [
            IrpfBracketSlice(
                from_eur=_ZERO,
                to_eur=BECKHAM_THRESHOLD,
                state_rate_pct=_q(BECKHAM_LOWER_RATE * Decimal("100")),
                autonomic_rate_pct=_ZERO,
                combined_rate_pct=_q(BECKHAM_LOWER_RATE * Decimal("100")),
                amount_in_bracket=_q(min(taxable_gross, BECKHAM_THRESHOLD)),
                tax_in_bracket=_q(min(taxable_gross, BECKHAM_THRESHOLD) * BECKHAM_LOWER_RATE),
                fill_pct=_q(
                    min(Decimal("100"), (taxable_gross / BECKHAM_THRESHOLD) * Decimal("100"))
                ),
                is_current_marginal=taxable_gross <= BECKHAM_THRESHOLD,
            ),
            IrpfBracketSlice(
                from_eur=BECKHAM_THRESHOLD,
                to_eur=None,
                state_rate_pct=_q(BECKHAM_UPPER_RATE * Decimal("100")),
                autonomic_rate_pct=_ZERO,
                combined_rate_pct=_q(BECKHAM_UPPER_RATE * Decimal("100")),
                amount_in_bracket=_q(max(_ZERO, taxable_gross - BECKHAM_THRESHOLD)),
                tax_in_bracket=_q(
                    max(_ZERO, taxable_gross - BECKHAM_THRESHOLD) * BECKHAM_UPPER_RATE
                ),
                fill_pct=Decimal("100.00") if taxable_gross > BECKHAM_THRESHOLD else _ZERO,
                is_current_marginal=taxable_gross > BECKHAM_THRESHOLD,
            ),
        ]
        marginal_rate = (
            Decimal("47.00") if taxable_gross > BECKHAM_THRESHOLD else Decimal("24.00")
        )
        next_1000 = _q(Decimal("1000") * (Decimal("1") - (marginal_rate / Decimal("100"))))
        return slices, marginal_rate, effective_rate, next_1000

    auto_brackets = AUTONOMIC_IRPF_BRACKETS.get(
        autonomous_region, AUTONOMIC_IRPF_BRACKETS["Estatal (Referencia)"]
    )
    boundaries = sorted(
        {
            b
            for table in (STATE_IRPF_BRACKETS, auto_brackets)
            for b, _ in table
            if b is not None
        }
    )
    intervals: list[tuple[Decimal, Decimal | None]] = []
    prev = _ZERO
    for bound in boundaries:
        if bound > prev:
            intervals.append((prev, bound))
            prev = bound
    intervals.append((prev, None))

    slices = []
    marginal_rate = _ZERO
    marginal_assigned = False
    for idx, (low, high) in enumerate(intervals):
        mid = ((low + high) / Decimal("2")) if high is not None else (low + Decimal("1000"))
        st_rate = _lookup_rate(mid, STATE_IRPF_BRACKETS)
        au_rate = _lookup_rate(mid, auto_brackets)
        comb_rate = st_rate + au_rate

        if high is None:
            amt = max(_ZERO, liquidable_base - low)
            fill = Decimal("100.00") if amt > _ZERO else _ZERO
            is_marg = (liquidable_base > low) or (not marginal_assigned)
        else:
            width = high - low
            amt = max(_ZERO, min(liquidable_base, high) - low)
            fill = _q((amt / width) * Decimal("100")) if width > _ZERO else _ZERO
            is_marg = (not marginal_assigned) and (
                (liquidable_base <= high and liquidable_base > low)
                or (idx == 0 and liquidable_base <= _ZERO)
            )
        if is_marg:
            marginal_assigned = True
            marginal_rate = _q(comb_rate * Decimal("100"))

        slices.append(
            IrpfBracketSlice(
                from_eur=_q(low),
                to_eur=_q(high) if high is not None else None,
                state_rate_pct=_q(st_rate * Decimal("100")),
                autonomic_rate_pct=_q(au_rate * Decimal("100")),
                combined_rate_pct=_q(comb_rate * Decimal("100")),
                amount_in_bracket=_q(amt),
                tax_in_bracket=_q(amt * comb_rate),
                fill_pct=fill,
                is_current_marginal=is_marg,
            )
        )

    next_1000 = _q(Decimal("1000") * (Decimal("1") - (marginal_rate / Decimal("100"))))
    return slices, marginal_rate, effective_rate, next_1000


def build_optimization_tips(
    *,
    is_beckham_regime: bool,
    taxable_gross: Decimal,
    flexible_exempt_total: Decimal,
    marginal_rate_pct: Decimal,
    net_quota_before_negative: Decimal,
    remaining_pension_margin: Decimal,
    inp: TaxDeductionsInput,
    regional_status: list[RegionalEligibilityItem],
) -> list[OptimizationTip]:
    """Generate personalized year-end IRPF tax optimization tips with EUR savings."""
    if taxable_gross <= _ZERO or is_beckham_regime:
        return []

    tips: list[OptimizationTip] = []
    marginal_dec = marginal_rate_pct / Decimal("100")

    if remaining_pension_margin > Decimal("50.00") and marginal_dec > _ZERO:
        est_pen_save = _q(remaining_pension_margin * marginal_dec)
        tips.append(
            OptimizationTip(
                category="Previsión",
                title="Aprovecha tu margen en Plan de Pensiones antes del 31/12",
                description=(
                    f"Aún puedes aportar {remaining_pension_margin:,.2f} € deducibles a tu plan "
                    f"individual; a tu tipo marginal ({marginal_rate_pct:.1f}%) reduciría tu "
                    "factura IRPF."
                ),
                estimated_savings_eur=est_pen_save,
                priority="high",
            )
        )

    if inp.donations_ngo_eur < DONATION_TIER1_EUR and net_quota_before_negative >= Decimal("200"):
        gap = DONATION_TIER1_EUR - inp.donations_ngo_eur
        est_don_save = _q(gap * DONATION_TIER1_RATE)
        tips.append(
            OptimizationTip(
                category="Mecenazgo",
                title="Donativos a ONGs con devolución del 80% (Ley 49/2002)",
                description=(
                    f"Los primeros 250 € donados desgravan el 80%. Aportando {gap:,.2f} € más, "
                    f"Hacienda te devuelve {est_don_save:,.2f} € (coste real neto muy reducido)."
                ),
                estimated_savings_eur=est_don_save,
                priority="medium",
            )
        )

    unused_reg = [
        r for r in regional_status if r.eligible and Decimal(r.entered_value or "0") == _ZERO
    ]
    if unused_reg:
        names = ", ".join(r.category for r in unused_reg[:3])
        max_potential = sum((Decimal(r.max_deduction) for r in unused_reg[:2]), _ZERO)
        tips.append(
            OptimizationTip(
                category="CCAA",
                title=f"Cumples los límites de {len(unused_reg)} ayudas en tu comunidad",
                description=(
                    f"Tu renta actual te permite aplicar deducciones de {names} si tienes "
                    "facturas o contratos elegibles este año."
                ),
                estimated_savings_eur=_q(min(max_potential, net_quota_before_negative)),
                priority="high",
            )
        )

    if flexible_exempt_total == _ZERO and taxable_gross > Decimal("22000.00"):
        flex_sample = Decimal("2000.00")
        est_flex_save = _q(flex_sample * marginal_dec)
        tips.append(
            OptimizationTip(
                category="Empresa",
                title="Valora Retribución Flexible (Ticket Restaurante / Transporte / Seguro)",
                description=(
                    f"Destinar 2.000 €/año de tu bruto a retribución flexible exenta (Art. 42) "
                    f"ahorraría ~{est_flex_save:,.2f} €/año en IRPF."
                ),
                estimated_savings_eur=est_flex_save,
                priority="info",
            )
        )

    return tips


def compare_individual_vs_joint(
    *,
    taxpayer_gross: Decimal,
    taxpayer_ss: Decimal,
    spouse_gross: Decimal,
    spouse_ss: Decimal | None = None,
    autonomous_region: str = "Madrid",
    dependents_count: int = 0,
    flexible_exempt_total: Decimal = Decimal("0.00"),
    pension_deduction: Decimal = Decimal("0.00"),
    deductions: TaxDeductionsInput | None = None,
) -> JointVsIndividualResult:
    """Compare 2 individual filings vs. 1 biparental joint filing under LIRPF Art. 84."""
    from src.engine import (
        AUTONOMIC_IRPF_BRACKETS,
        GENERAL_WORK_EXPENSES_DEDUCTION,
        PERSONAL_MINIMUM_ALLOWANCE,
        STATE_IRPF_BRACKETS,
        compute_art20_work_reduction,
        compute_personal_and_family_minimum,
        compute_progressive_irpf_quota,
    )

    inp = deductions or TaxDeductionsInput()
    eff_spouse_ss = (
        _q(min(spouse_gross, Decimal("58914.00")) * Decimal("0.0645"))
        if spouse_ss is None
        else _q(max(_ZERO, spouse_ss))
    )

    # 1. Taxpayer individual filing
    taxpayer_ind_inp = inp.model_copy(update={"joint_filing_mode": "individual"})
    dep_split_min = _ZERO
    dep_full_bonus = max(
        _ZERO,
        compute_personal_and_family_minimum(dependents_count) - PERSONAL_MINIMUM_ALLOWANCE,
    )
    split_children = spouse_gross > Decimal("1800.00") and dependents_count > 0

    tp_bd = calculate_irpf_with_deductions(
        annual_gross=taxpayer_gross,
        annual_ss=taxpayer_ss,
        autonomous_region=autonomous_region,
        is_beckham_regime=False,
        dependents_count=0 if split_children else dependents_count,
        flexible_exempt_total=flexible_exempt_total,
        pension_deduction=pension_deduction,
        deductions=taxpayer_ind_inp,
    )
    tp_ind_quota = tp_bd.final_irpf_liability

    # 2. Spouse individual filing (standard Art.19 + Art.20 + personal min + 50% children if split)
    autonomic_brackets = AUTONOMIC_IRPF_BRACKETS.get(
        autonomous_region, AUTONOMIC_IRPF_BRACKETS["Estatal (Referencia)"]
    )
    if split_children:
        dep_split_min = _q(dep_full_bonus / Decimal("2"))
        # Adjust taxpayer quota downward for their 50% share of dependents allowance
        tp_base_min = tp_bd.personal_family_minimum + dep_split_min
        st_q, au_q = _compute_quotas(
            liquidable_base=tp_bd.liquidable_base,
            personal_family_minimum=tp_base_min,
            child_alimony_eur=inp.child_alimony_eur,
            state_brackets=STATE_IRPF_BRACKETS,
            autonomic_brackets=autonomic_brackets,
            progressive_fn=compute_progressive_irpf_quota,
        )
        tp_ind_quota = _q(
            max(_ZERO, st_q - tp_bd.state_quota_deductions)
            + max(_ZERO, au_q - tp_bd.autonomic_quota_deductions)
            - tp_bd.ceuta_melilla_bonus
            - tp_bd.negative_deductions_total
        )

    sp_previo = max(_ZERO, spouse_gross - eff_spouse_ss)
    sp_rn = max(_ZERO, sp_previo - GENERAL_WORK_EXPENSES_DEDUCTION)
    sp_art20 = compute_art20_work_reduction(sp_rn)
    sp_liq = max(_ZERO, sp_rn - sp_art20 - min(inp.spouse_pension_eur, SPOUSE_PENSION_MAX_EUR))
    sp_min = PERSONAL_MINIMUM_ALLOWANCE + (dep_split_min if split_children else _ZERO)
    sp_st, sp_au = _compute_quotas(
        liquidable_base=sp_liq,
        personal_family_minimum=sp_min,
        child_alimony_eur=_ZERO,
        state_brackets=STATE_IRPF_BRACKETS,
        autonomic_brackets=autonomic_brackets,
        progressive_fn=compute_progressive_irpf_quota,
    )
    sp_ind_quota = _q(sp_st + sp_au) if spouse_gross > _ZERO else _ZERO
    ind_total = _q(tp_ind_quota + sp_ind_quota)

    # 3. Joint biparental filing (combined income, 1x Art.19 + 3,400€ joint reduction, Art.84)
    joint_inp = inp.model_copy(
        update={"joint_filing_mode": "biparental", "spouse_pension_eur": _ZERO}
    )
    joint_bd = calculate_irpf_with_deductions(
        annual_gross=taxpayer_gross + spouse_gross,
        annual_ss=taxpayer_ss + eff_spouse_ss,
        autonomous_region=autonomous_region,
        is_beckham_regime=False,
        dependents_count=dependents_count,
        flexible_exempt_total=flexible_exempt_total,
        pension_deduction=pension_deduction + min(inp.spouse_pension_eur, SPOUSE_PENSION_MAX_EUR),
        deductions=joint_inp,
    )
    joint_total = joint_bd.final_irpf_liability

    if joint_total < ind_total:
        rec: Literal["joint", "individual"] = "joint"
        savings = _q(ind_total - joint_total)
        v_es = f"Te conviene Declaración Conjunta: ahorras {savings:,.2f} € frente a Individual."
        v_en = f"Joint Filing wins: you save {savings:,.2f} € compared to two separate returns."
    else:
        rec = "individual"
        savings = _q(joint_total - ind_total)
        v_es = (
            f"Te conviene Declaración Individual: ahorras {savings:,.2f} € frente a Conjunta."
        )
        v_en = f"Individual Filing wins: you save {savings:,.2f} € compared to Joint Filing."

    return JointVsIndividualResult(
        taxpayer_individual_irpf=tp_ind_quota,
        spouse_individual_irpf=sp_ind_quota,
        individual_total_irpf=ind_total,
        joint_total_irpf=joint_total,
        recommended_mode=rec,
        savings_eur=savings,
        spouse_estimated_ss=eff_spouse_ss,
        verdict_es=v_es,
        verdict_en=v_en,
    )


def calculate_irpf_with_deductions(
    *,
    annual_gross: Decimal,
    annual_ss: Decimal,
    autonomous_region: str = "Estatal (Referencia)",
    is_beckham_regime: bool = False,
    dependents_count: int = 0,
    flexible_exempt_total: Decimal = Decimal("0.00"),
    pension_deduction: Decimal = Decimal("0.00"),
    remaining_pension_margin: Decimal = Decimal("0.00"),
    deductions: TaxDeductionsInput | None = None,
) -> DeductionCalculationBreakdown:
    """Compute exact Spanish IRPF liability before & after all LIRPF + regional deductions."""
    from src.engine import (
        AUTONOMIC_IRPF_BRACKETS,
        BECKHAM_LOWER_RATE,
        BECKHAM_THRESHOLD,
        BECKHAM_UPPER_RATE,
        GENERAL_WORK_EXPENSES_DEDUCTION,
        STATE_IRPF_BRACKETS,
        compute_art20_work_reduction,
        compute_personal_and_family_minimum,
        compute_progressive_irpf_quota,
    )

    inp = deductions or TaxDeductionsInput()
    autonomic_brackets = AUTONOMIC_IRPF_BRACKETS.get(
        autonomous_region, AUTONOMIC_IRPF_BRACKETS["Estatal (Referencia)"]
    )
    is_foral = autonomous_region in FORAL_REGIONS
    warnings: list[str] = []
    if is_foral:
        warnings.append(
            f"{autonomous_region}: territorio de Régimen Foral con normativa propia; "
            "cálculo orientativo bajo escala común."
        )

    # Zero gross fast-path
    if annual_gross <= _ZERO:
        return DeductionCalculationBreakdown(
            baseline_irpf_liability=_ZERO,
            final_irpf_liability=_ZERO,
            total_tax_savings_eur=_ZERO,
            taxable_gross=_ZERO,
            annual_ss=_ZERO,
            work_expenses_total=_ZERO,
            art20_reduction=_ZERO,
            general_taxable_income=_ZERO,
            base_reductions_total=_ZERO,
            liquidable_base=_ZERO,
            personal_family_minimum=_ZERO,
            state_gross_quota=_ZERO,
            autonomic_gross_quota=_ZERO,
            state_quota_deductions=_ZERO,
            autonomic_quota_deductions=_ZERO,
            ceuta_melilla_bonus=_ZERO,
            net_quota_before_negative=_ZERO,
            negative_deductions_total=_ZERO,
            is_beckham_regime=is_beckham_regime,
            is_foral_region=is_foral,
            warnings=warnings,
        )

    # Beckham special regime bypasses general LIRPF deductions (except informational notice)
    if is_beckham_regime:
        lower_slice = min(annual_gross, BECKHAM_THRESHOLD)
        upper_slice = max(_ZERO, annual_gross - BECKHAM_THRESHOLD)
        beckham_quota = _q(
            (lower_slice * BECKHAM_LOWER_RATE) + (upper_slice * BECKHAM_UPPER_RATE)
        )
        if inp.has_any_active_input():
            warnings.append(
                "Régimen Especial Ley Beckham (Art. 93 LIRPF): tributa al tipo fijo del 24% "
                "sin aplicación de mínimos personales ni deducciones del régimen general."
            )
        beckham_slices, beckham_marg, beckham_eff, beckham_next1000 = (
            compute_irpf_brackets_breakdown(
                liquidable_base=annual_gross,
                autonomous_region=autonomous_region,
                is_beckham_regime=True,
                final_irpf_liability=beckham_quota,
                taxable_gross=annual_gross,
            )
        )
        return DeductionCalculationBreakdown(
            baseline_irpf_liability=beckham_quota,
            final_irpf_liability=beckham_quota,
            total_tax_savings_eur=_ZERO,
            taxable_gross=annual_gross,
            annual_ss=annual_ss,
            work_expenses_total=_ZERO,
            art20_reduction=_ZERO,
            general_taxable_income=annual_gross,
            base_reductions_total=_ZERO,
            liquidable_base=annual_gross,
            personal_family_minimum=_ZERO,
            state_gross_quota=beckham_quota,
            autonomic_gross_quota=_ZERO,
            state_quota_deductions=_ZERO,
            autonomic_quota_deductions=_ZERO,
            ceuta_melilla_bonus=_ZERO,
            net_quota_before_negative=beckham_quota,
            negative_deductions_total=_ZERO,
            is_beckham_regime=True,
            is_foral_region=is_foral,
            warnings=warnings,
            brackets_breakdown=beckham_slices,
            marginal_rate_pct=beckham_marg,
            effective_rate_pct=beckham_eff,
            next_1000_eur_net_gain=beckham_next1000,
        )

    taxable_gross = max(_ZERO, annual_gross - flexible_exempt_total)
    rendimiento_previo = max(_ZERO, taxable_gross - annual_ss)

    # ------------------------------------------------------------------
    # Baseline liability (without extra deductions beyond Art.19 base, Art.20, dependents & pension)
    # ------------------------------------------------------------------
    base_rn = max(_ZERO, rendimiento_previo - GENERAL_WORK_EXPENSES_DEDUCTION)
    base_art20 = compute_art20_work_reduction(base_rn)
    base_liq = max(_ZERO, base_rn - base_art20 - max(_ZERO, pension_deduction))
    base_min = compute_personal_and_family_minimum(dependents_count)
    b_state, b_auto = _compute_quotas(
        liquidable_base=base_liq,
        personal_family_minimum=base_min,
        child_alimony_eur=_ZERO,
        state_brackets=STATE_IRPF_BRACKETS,
        autonomic_brackets=autonomic_brackets,
        progressive_fn=compute_progressive_irpf_quota,
    )
    baseline_liability = _q(b_state + b_auto)

    # ------------------------------------------------------------------
    # Level 1: Work-related expenses (Art. 19 LIRPF)
    # ------------------------------------------------------------------
    applied: list[AppliedDeductionLine] = []
    extra_work_expenses = _ZERO
    union_ded = _q(inp.union_dues_eur)
    if union_ded > _ZERO:
        extra_work_expenses += union_ded
        applied.append(
            AppliedDeductionLine(
                level="1. Gastos Trabajo",
                label="Cuotas sindicales",
                legal_ref="Art. 19.2.d LIRPF",
                deducted_base_or_quota=union_ded,
                tax_savings_eur=_ZERO,
            )
        )
    college_ded = _q(min(inp.professional_college_eur, MAX_PROFESSIONAL_COLLEGE_EUR))
    if college_ded > _ZERO:
        extra_work_expenses += college_ded
        applied.append(
            AppliedDeductionLine(
                level="1. Gastos Trabajo",
                label="Colegio profesional obligatorio",
                legal_ref="Art. 19.2.d LIRPF (máx. 500 €)",
                deducted_base_or_quota=college_ded,
                tax_savings_eur=_ZERO,
            )
        )
    legal_ded = _q(min(inp.legal_defense_eur, MAX_LEGAL_DEFENSE_EUR))
    if legal_ded > _ZERO:
        extra_work_expenses += legal_ded
        applied.append(
            AppliedDeductionLine(
                level="1. Gastos Trabajo",
                label="Defensa jurídica laboral",
                legal_ref="Art. 19.2.e LIRPF (máx. 300 €)",
                deducted_base_or_quota=legal_ded,
                tax_savings_eur=_ZERO,
            )
        )
    if inp.geographic_mobility:
        extra_work_expenses += GEOGRAPHIC_MOBILITY_BONUS_EUR
        applied.append(
            AppliedDeductionLine(
                level="1. Gastos Trabajo",
                label="Movilidad geográfica",
                legal_ref="Art. 19.2.f LIRPF (+2.000 €)",
                deducted_base_or_quota=GEOGRAPHIC_MOBILITY_BONUS_EUR,
                tax_savings_eur=_ZERO,
            )
        )
    if inp.active_worker_disability == "33_64":
        extra_work_expenses += ACTIVE_DISABILITY_33_EUR
        applied.append(
            AppliedDeductionLine(
                level="1. Gastos Trabajo",
                label="Trabajador activo con discapacidad (33%-64%)",
                legal_ref="Art. 19.2.f LIRPF",
                deducted_base_or_quota=ACTIVE_DISABILITY_33_EUR,
                tax_savings_eur=_ZERO,
            )
        )
    elif inp.active_worker_disability == "65_plus":
        extra_work_expenses += ACTIVE_DISABILITY_65_EUR
        applied.append(
            AppliedDeductionLine(
                level="1. Gastos Trabajo",
                label="Trabajador activo con discapacidad (≥65%)",
                legal_ref="Art. 19.2.f LIRPF",
                deducted_base_or_quota=ACTIVE_DISABILITY_65_EUR,
                tax_savings_eur=_ZERO,
            )
        )

    total_work_expenses = _q(GENERAL_WORK_EXPENSES_DEDUCTION + extra_work_expenses)
    rendimiento_neto = max(_ZERO, rendimiento_previo - total_work_expenses)
    art20_reduction = compute_art20_work_reduction(rendimiento_neto)
    general_taxable_income = _q(max(_ZERO, rendimiento_neto - art20_reduction))

    # ------------------------------------------------------------------
    # Level 2: Taxable Base Reductions (Arts. 51-55 & 84 LIRPF)
    # ------------------------------------------------------------------
    spouse_pension_red = _q(min(inp.spouse_pension_eur, SPOUSE_PENSION_MAX_EUR))
    joint_red = (
        JOINT_FILING_BIPARENTAL_EUR
        if inp.joint_filing_mode == "biparental"
        else JOINT_FILING_MONOPARENTAL_EUR
        if inp.joint_filing_mode == "monoparental"
        else _ZERO
    )
    comp_pension_red = _q(inp.compensatory_pension_eur)
    extra_base_reductions = _q(spouse_pension_red + joint_red + comp_pension_red)
    total_base_reductions = _q(max(_ZERO, pension_deduction) + extra_base_reductions)
    liquidable_base = _q(max(_ZERO, general_taxable_income - total_base_reductions))

    if spouse_pension_red > _ZERO:
        applied.append(
            AppliedDeductionLine(
                level="2. Reducciones BI",
                label="Plan pensiones del cónyuge",
                legal_ref="Art. 51.7 LIRPF (máx. 1.000 €)",
                deducted_base_or_quota=spouse_pension_red,
                tax_savings_eur=_ZERO,
            )
        )
    if joint_red > _ZERO:
        applied.append(
            AppliedDeductionLine(
                level="2. Reducciones BI",
                label=f"Tributación conjunta ({inp.joint_filing_mode})",
                legal_ref="Art. 84 LIRPF",
                deducted_base_or_quota=joint_red,
                tax_savings_eur=_ZERO,
            )
        )
    if comp_pension_red > _ZERO:
        applied.append(
            AppliedDeductionLine(
                level="2. Reducciones BI",
                label="Pensión compensatoria al cónyuge",
                legal_ref="Art. 55 LIRPF",
                deducted_base_or_quota=comp_pension_red,
                tax_savings_eur=_ZERO,
            )
        )

    # ------------------------------------------------------------------
    # Level 3: Personal & Family Minimum Extensions (Arts. 57-60 LIRPF)
    # ------------------------------------------------------------------
    extra_min = _ZERO
    if inp.taxpayer_age >= 75:
        extra_min += AGE_65_INCREMENT_EUR + AGE_75_INCREMENT_EUR
    elif inp.taxpayer_age >= 65:
        extra_min += AGE_65_INCREMENT_EUR

    if inp.children_under_3_count > 0:
        extra_min += CHILD_UNDER_3_INCREMENT_EUR * Decimal(inp.children_under_3_count)
    if inp.ascendants_65_count > 0:
        extra_min += ASCENDANT_65_EUR * Decimal(inp.ascendants_65_count)
    if inp.ascendants_75_count > 0:
        extra_min += (ASCENDANT_65_EUR + ASCENDANT_75_EXTRA_EUR) * Decimal(inp.ascendants_75_count)

    if inp.taxpayer_disability == "33_64":
        extra_min += DISABILITY_33_MIN_EUR
    elif inp.taxpayer_disability == "65_plus":
        extra_min += DISABILITY_65_MIN_EUR
    if inp.taxpayer_disability != "none" and inp.taxpayer_disability_assistance:
        extra_min += DISABILITY_ASSISTANCE_EUR

    extra_min += DISABILITY_33_MIN_EUR * Decimal(inp.dependents_disability_33_count)
    extra_min += DISABILITY_65_MIN_EUR * Decimal(inp.dependents_disability_65_count)
    extra_min += DISABILITY_ASSISTANCE_EUR * Decimal(inp.dependents_disability_assistance_count)

    personal_family_minimum = _q(base_min + extra_min)
    if extra_min > _ZERO:
        applied.append(
            AppliedDeductionLine(
                level="3. Mínimo Personal/Familiar",
                label="Incrementos por edad, <3 años, ascendientes y discapacidad",
                legal_ref="Arts. 57-60 LIRPF",
                deducted_base_or_quota=extra_min,
                tax_savings_eur=_ZERO,
            )
        )

    state_gross_quota, autonomic_gross_quota = _compute_quotas(
        liquidable_base=liquidable_base,
        personal_family_minimum=personal_family_minimum,
        child_alimony_eur=inp.child_alimony_eur,
        state_brackets=STATE_IRPF_BRACKETS,
        autonomic_brackets=autonomic_brackets,
        progressive_fn=compute_progressive_irpf_quota,
    )
    if inp.child_alimony_eur > _ZERO:
        if inp.child_alimony_eur < liquidable_base:
            applied.append(
                AppliedDeductionLine(
                    level="3. Escala Separada",
                    label="Anualidades por alimentos a hijos",
                    legal_ref="Arts. 64 y 75 LIRPF",
                    deducted_base_or_quota=_q(inp.child_alimony_eur),
                    tax_savings_eur=_ZERO,
                )
            )
        else:
            warnings.append(
                "Anualidades por alimentos ≥ Base liquidable: no aplica la separación de escala."
            )

    # ------------------------------------------------------------------
    # Level 4: State & Split Quota Deductions (Arts. 68-70, DA 50/58, DT 15/18)
    # ------------------------------------------------------------------
    state_ded = _ZERO
    auto_ded = _ZERO

    # 4.1 Mortgage pre-2013 (15% of up to 9,040€, split 50/50 state/autonomic)
    if inp.mortgage_pre_2013_eur > _ZERO:
        m_base = min(inp.mortgage_pre_2013_eur, MORTGAGE_PRE2013_BASE_CAP)
        m_total = _q(m_base * MORTGAGE_PRE2013_RATE)
        half = _q(m_total / Decimal("2"))
        state_ded += half
        auto_ded += m_total - half
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Hipoteca vivienda habitual (compra pre-2013)",
                legal_ref="DT 18.ª LIRPF (15% hasta 9.040 €)",
                deducted_base_or_quota=m_total,
                tax_savings_eur=m_total,
            )
        )

    # 4.2 Rent pre-2015 (10.05% state quota if BI < 24,107.20€)
    if inp.rent_pre_2015_eur > _ZERO:
        if general_taxable_income >= RENT_PRE2015_UPPER_BI:
            warnings.append(
                f"Alquiler pre-2015: tu base imponible ({general_taxable_income:,.2f} €) "
                "supera el límite estatal de 24.107,20 €."
            )
        else:
            if general_taxable_income <= RENT_PRE2015_LOWER_BI:
                rent_cap = RENT_PRE2015_BASE_CAP
            else:
                rent_cap = max(
                    _ZERO,
                    RENT_PRE2015_BASE_CAP
                    - (RENT_PRE2015_SLOPE * (general_taxable_income - RENT_PRE2015_LOWER_BI)),
                )
            r_base = min(inp.rent_pre_2015_eur, rent_cap)
            r_ded = _q(r_base * RENT_PRE2015_RATE)
            state_ded += r_ded
            applied.append(
                AppliedDeductionLine(
                    level="4. Deducción Cuota",
                    label="Alquiler vivienda habitual (contrato pre-2015)",
                    legal_ref="DT 15.ª LIRPF (10,05%)",
                    deducted_base_or_quota=r_ded,
                    tax_savings_eur=r_ded,
                )
            )

    # 4.3 Donations NGOs (Law 49/2002 updated: 80% first 250€ + 40%/45% rest, max base 10% BL)
    if inp.donations_ngo_eur > _ZERO:
        max_don_base = _q(liquidable_base * DONATION_BASE_MAX_PCT)
        eff_don_base = min(inp.donations_ngo_eur, max_don_base)
        if inp.donations_ngo_eur > max_don_base:
            warnings.append(
                f"Donativos ONG: la base deducible se ha limitado al 10% de tu base "
                f"liquidable ({max_don_base:,.2f} €)."
            )
        tier1 = min(eff_don_base, DONATION_TIER1_EUR)
        tier2 = max(_ZERO, eff_don_base - DONATION_TIER1_EUR)
        tier2_rate = DONATION_RECURRENT_RATE if inp.donations_ngo_recurrent else DONATION_TIER2_RATE
        don_ded = _q((tier1 * DONATION_TIER1_RATE) + (tier2 * tier2_rate))
        half_don = _q(don_ded / Decimal("2"))
        state_ded += half_don
        auto_ded += don_ded - half_don
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Donativos a ONGs / Ley de Mecenazgo",
                legal_ref="Ley 49/2002 (80% hasta 250 € + 40%/45%)",
                deducted_base_or_quota=don_ded,
                tax_savings_eur=don_ded,
            )
        )

    # 4.4 Political parties (20% up to 600€ -> max 120€)
    if inp.political_party_dues_eur > _ZERO:
        p_ded = _q(min(inp.political_party_dues_eur, POLITICAL_DUES_BASE_CAP) * POLITICAL_DUES_RATE)
        half_p = _q(p_ded / Decimal("2"))
        state_ded += half_p
        auto_ded += p_ded - half_p
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Cuotas a partidos políticos",
                legal_ref="Art. 68.3.c LIRPF (20% máx. 120 €)",
                deducted_base_or_quota=p_ded,
                tax_savings_eur=p_ded,
            )
        )

    # 4.5 Energy Efficiency works (DA 50ª: 20% / 40% / 60% — state quota)
    if inp.energy_efficiency_20_eur > _ZERO:
        e20 = _q(min(inp.energy_efficiency_20_eur, ENERGY_20_BASE_CAP) * Decimal("0.20"))
        state_ded += e20
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Obra eficiencia energética (reducción ≥7%)",
                legal_ref="DA 50.ª.1 LIRPF (20% máx. 1.000 €)",
                deducted_base_or_quota=e20,
                tax_savings_eur=e20,
            )
        )
    if inp.energy_efficiency_40_eur > _ZERO:
        e40 = _q(min(inp.energy_efficiency_40_eur, ENERGY_40_BASE_CAP) * Decimal("0.40"))
        state_ded += e40
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Obra eficiencia energética (≥30% o letra A/B)",
                legal_ref="DA 50.ª.2 LIRPF (40% máx. 3.000 €)",
                deducted_base_or_quota=e40,
                tax_savings_eur=e40,
            )
        )
    if inp.energy_efficiency_60_eur > _ZERO:
        e60 = _q(min(inp.energy_efficiency_60_eur, ENERGY_60_BASE_CAP) * Decimal("0.60"))
        state_ded += e60
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Rehabilitación energética de edificio",
                legal_ref="DA 50.ª.3 LIRPF (60% máx. 3.000 €/año)",
                deducted_base_or_quota=e60,
                tax_savings_eur=e60,
            )
        )

    # 4.6 Electric Vehicle & Charger (DA 58ª: 15% state quota)
    if inp.ev_purchase_eur > _ZERO:
        ev_d = _q(min(inp.ev_purchase_eur, EV_PURCHASE_BASE_CAP) * EV_RATE)
        state_ded += ev_d
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Compra de vehículo eléctrico enchufable",
                legal_ref="DA 58.ª LIRPF (15% máx. 3.000 €)",
                deducted_base_or_quota=ev_d,
                tax_savings_eur=ev_d,
            )
        )
    if inp.ev_charger_eur > _ZERO:
        chg_d = _q(min(inp.ev_charger_eur, EV_CHARGER_BASE_CAP) * EV_RATE)
        state_ded += chg_d
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Instalación punto de recarga vehículo eléctrico",
                legal_ref="DA 58.ª LIRPF (15% máx. 600 €)",
                deducted_base_or_quota=chg_d,
                tax_savings_eur=chg_d,
            )
        )

    # 4.7 Startups investment (Art. 68.1: 50% up to 100k -> state quota only)
    if inp.startup_investment_eur > _ZERO:
        st_d = _q(min(inp.startup_investment_eur, STARTUP_BASE_CAP) * STARTUP_RATE)
        state_ded += st_d
        applied.append(
            AppliedDeductionLine(
                level="4. Deducción Cuota",
                label="Inversión en empresas de nueva creación (Startups)",
                legal_ref="Art. 68.1 LIRPF (50% máx. 50.000 €)",
                deducted_base_or_quota=st_d,
                tax_savings_eur=st_d,
            )
        )

    # ------------------------------------------------------------------
    # Level 6: Autonomous Region Deductions (validated by BI & Age)
    # ------------------------------------------------------------------
    is_joint = inp.joint_filing_mode != "individual"
    regional_status_list: list[RegionalEligibilityItem] = []
    for rule in get_rules_for_region(autonomous_region):
        raw_val = _q(max(_ZERO, inp.regional_items.get(rule.id, _ZERO)))
        eligible, reason = _evaluate_rule_eligibility(
            rule,
            general_taxable_income=general_taxable_income,
            is_joint=is_joint,
            taxpayer_age=inp.taxpayer_age,
        )
        computed = _ZERO
        if raw_val > _ZERO and eligible:
            if rule.input_type == "amount_pct":
                computed = _q(min(raw_val * rule.rate, rule.max_deduction))
            elif rule.input_type == "count_fixed":
                computed = _q(min(raw_val * rule.fixed_amount, rule.max_deduction))
            else:
                computed = _q(min(rule.fixed_amount, rule.max_deduction))
            auto_ded += computed
            applied.append(
                AppliedDeductionLine(
                    level=f"6. Autonómica ({autonomous_region})",
                    label=rule.title,
                    legal_ref=rule.legal_ref,
                    deducted_base_or_quota=computed,
                    tax_savings_eur=computed,
                )
            )
        elif raw_val > _ZERO and not eligible:
            warnings.append(f"{rule.title}: no aplicable ({reason}).")

        regional_status_list.append(
            RegionalEligibilityItem(
                id=rule.id,
                category=rule.category,
                title=rule.title,
                description=rule.description,
                input_type=rule.input_type,
                rate=str(rule.rate),
                fixed_amount=str(rule.fixed_amount),
                max_deduction=str(rule.max_deduction),
                max_income_individual=(
                    str(rule.max_income_individual)
                    if rule.max_income_individual is not None
                    else None
                ),
                max_income_joint=(
                    str(rule.max_income_joint) if rule.max_income_joint is not None else None
                ),
                max_age=rule.max_age,
                legal_ref=rule.legal_ref,
                unit_label=rule.unit_label,
                eligible=eligible,
                ineligible_reason=reason,
                entered_value=f"{raw_val:.2f}",
                computed_deduction=f"{computed:.2f}",
            )
        )

    if inp.other_autonomic_deduction_eur > _ZERO:
        other_auto = _q(inp.other_autonomic_deduction_eur)
        auto_ded += other_auto
        applied.append(
            AppliedDeductionLine(
                level=f"6. Autonómica ({autonomous_region})",
                label="Otras deducciones autonómicas",
                legal_ref="Normativa Autonómica IRPF",
                deducted_base_or_quota=other_auto,
                tax_savings_eur=other_auto,
            )
        )

    # Net liquid quota (floored at 0 per tranche, then optional 60% Ceuta/Melilla bonus)
    state_net = max(_ZERO, state_gross_quota - state_ded)
    auto_net = max(_ZERO, autonomic_gross_quota - auto_ded)
    applied_state_ded = _q(state_gross_quota - state_net)
    applied_auto_ded = _q(autonomic_gross_quota - auto_net)

    ceuta_bonus = _ZERO
    if inp.ceuta_melilla_resident:
        ceuta_bonus = _q((state_net + auto_net) * Decimal("0.60"))
        state_net = _q(state_net * Decimal("0.40"))
        auto_net = _q(auto_net * Decimal("0.40"))
        applied.append(
            AppliedDeductionLine(
                level="4. Bonificación Territorial",
                label="Residencia habitual en Ceuta o Melilla (60%)",
                legal_ref="Art. 68.4 LIRPF",
                deducted_base_or_quota=ceuta_bonus,
                tax_savings_eur=ceuta_bonus,
            )
        )

    net_quota_before_negative = _q(state_net + auto_net)

    # ------------------------------------------------------------------
    # Level 5: Negative / Differential Quota Deductions (Arts. 81 & 81 bis)
    # ------------------------------------------------------------------
    neg_ded = _ZERO
    if inp.maternity_children_count > 0:
        if not inp.maternity_already_received_advance:
            mat = _q(MATERNITY_PER_CHILD_EUR * Decimal(inp.maternity_children_count))
            neg_ded += mat
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label=f"Maternidad ({inp.maternity_children_count} hijo/s < 3 años)",
                    legal_ref="Art. 81 LIRPF (1.200 €/año)",
                    deducted_base_or_quota=mat,
                    tax_savings_eur=mat,
                )
            )
        else:
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label="Maternidad (ya percibida por abono anticipado mensual)",
                    legal_ref="Art. 81 LIRPF (0 € adicional en Renta)",
                    deducted_base_or_quota=_ZERO,
                    tax_savings_eur=_ZERO,
                    note="Ya cobrado en nómina mensual (100 €/mes).",
                )
            )
        if inp.maternity_daycare_eur > _ZERO:
            dc_cap = MATERNITY_DAYCARE_MAX_PER_CHILD_EUR * Decimal(inp.maternity_children_count)
            dc_ded = _q(min(inp.maternity_daycare_eur, dc_cap))
            neg_ded += dc_ded
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label="Incremento gastos de guardería autorizada",
                    legal_ref="Art. 81.2 LIRPF (hasta 1.000 €/hijo)",
                    deducted_base_or_quota=dc_ded,
                    tax_savings_eur=dc_ded,
                )
            )

    if inp.large_family_category != "none":
        if not inp.large_family_already_received_advance:
            lf_base = (
                LARGE_FAMILY_SPECIAL_EUR
                if inp.large_family_category == "especial"
                else LARGE_FAMILY_GENERAL_EUR
            )
            lf_total = _q(
                lf_base + (LARGE_FAMILY_EXTRA_CHILD_EUR * Decimal(inp.large_family_extra_children))
            )
            neg_ded += lf_total
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label=f"Familia numerosa ({inp.large_family_category})",
                    legal_ref="Art. 81 bis LIRPF",
                    deducted_base_or_quota=lf_total,
                    tax_savings_eur=lf_total,
                )
            )
        else:
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label=f"Familia numerosa ({inp.large_family_category} - abono anticipado)",
                    legal_ref="Art. 81 bis LIRPF (0 € adicional)",
                    deducted_base_or_quota=_ZERO,
                    tax_savings_eur=_ZERO,
                )
            )

    if inp.disability_care_dependents_count > 0:
        if not inp.disability_care_already_received_advance:
            dc_care = _q(
                DISABILITY_CARE_PER_PERSON_EUR * Decimal(inp.disability_care_dependents_count)
            )
            neg_ded += dc_care
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label=(
                        f"Discapacidad a cargo ({inp.disability_care_dependents_count} pers.)"
                    ),
                    legal_ref="Art. 81 bis LIRPF (1.200 €/persona)",
                    deducted_base_or_quota=dc_care,
                    tax_savings_eur=dc_care,
                )
            )
        else:
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label="Discapacidad a cargo (ya cobrada por abono anticipado)",
                    legal_ref="Art. 81 bis LIRPF (0 € adicional)",
                    deducted_base_or_quota=_ZERO,
                    tax_savings_eur=_ZERO,
                )
            )

    if inp.single_parent_2_children:
        if not inp.single_parent_already_received_advance:
            neg_ded += SINGLE_PARENT_2KIDS_EUR
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label="Ascendiente separado/monoparental con 2 hijos",
                    legal_ref="Art. 81 bis.1.d LIRPF (1.200 €)",
                    deducted_base_or_quota=SINGLE_PARENT_2KIDS_EUR,
                    tax_savings_eur=SINGLE_PARENT_2KIDS_EUR,
                )
            )
        else:
            applied.append(
                AppliedDeductionLine(
                    level="5. Cuota Diferencial",
                    label="Familia monoparental 2 hijos (ya cobrada por abono anticipado)",
                    legal_ref="Art. 81 bis LIRPF (0 € adicional)",
                    deducted_base_or_quota=_ZERO,
                    tax_savings_eur=_ZERO,
                )
            )

    # Final IRPF liability after negative tax credits (CAN be negative -> AEAT pays taxpayer!)
    general_final_liability = _q(net_quota_before_negative - neg_ded)
    total_tax_savings = _q(max(_ZERO, baseline_liability - general_final_liability))

    # ------------------------------------------------------------------
    # Level 7: Base Imponible del Ahorro (19% - 30%, Arts. 49 & 66 LIRPF)
    # ------------------------------------------------------------------
    net_cap_gains = inp.savings_capital_gains_eur - inp.savings_capital_losses_eur
    if net_cap_gains >= _ZERO:
        savings_taxable_base = _q(inp.savings_interest_dividends_eur + net_cap_gains)
    else:
        max_yield_offset = _q(
            inp.savings_interest_dividends_eur * SAVINGS_LOSS_OFFSET_YIELD_CAP_PCT
        )
        loss_offset = min(-net_cap_gains, max_yield_offset)
        savings_taxable_base = _q(max(_ZERO, inp.savings_interest_dividends_eur - loss_offset))

    savings_base_tax = (
        compute_progressive_irpf_quota(savings_taxable_base, SAVINGS_IRPF_BRACKETS)
        if savings_taxable_base > _ZERO
        else _ZERO
    )
    savings_withholdings_applied = _q(inp.savings_withholdings_eur)

    if savings_taxable_base > _ZERO or savings_withholdings_applied > _ZERO:
        applied.append(
            AppliedDeductionLine(
                level="7. Base del Ahorro",
                label=(
                    f"Ahorro e inversiones ({savings_taxable_base:,.2f} € · retenciones "
                    f"{savings_withholdings_applied:,.2f} €)"
                ),
                legal_ref="Arts. 49 y 66 LIRPF (19%-30%)",
                deducted_base_or_quota=savings_base_tax,
                tax_savings_eur=_q(savings_withholdings_applied - savings_base_tax),
            )
        )

    final_liability = _q(general_final_liability + savings_base_tax - savings_withholdings_applied)
    slices, marg_rate, eff_rate, next_1000 = compute_irpf_brackets_breakdown(
        liquidable_base=liquidable_base,
        autonomous_region=autonomous_region,
        is_beckham_regime=False,
        final_irpf_liability=general_final_liability,
        taxable_gross=taxable_gross,
    )
    tips = build_optimization_tips(
        is_beckham_regime=False,
        taxable_gross=taxable_gross,
        flexible_exempt_total=flexible_exempt_total,
        marginal_rate_pct=marg_rate,
        net_quota_before_negative=net_quota_before_negative,
        remaining_pension_margin=remaining_pension_margin,
        inp=inp,
        regional_status=regional_status_list,
    )

    return DeductionCalculationBreakdown(
        baseline_irpf_liability=baseline_liability,
        final_irpf_liability=final_liability,
        total_tax_savings_eur=total_tax_savings,
        taxable_gross=_q(taxable_gross),
        annual_ss=_q(annual_ss),
        work_expenses_total=total_work_expenses,
        art20_reduction=art20_reduction,
        general_taxable_income=general_taxable_income,
        base_reductions_total=total_base_reductions,
        liquidable_base=liquidable_base,
        personal_family_minimum=personal_family_minimum,
        state_gross_quota=state_gross_quota,
        autonomic_gross_quota=autonomic_gross_quota,
        state_quota_deductions=applied_state_ded,
        autonomic_quota_deductions=applied_auto_ded,
        ceuta_melilla_bonus=ceuta_bonus,
        net_quota_before_negative=net_quota_before_negative,
        negative_deductions_total=_q(neg_ded),
        savings_taxable_base=savings_taxable_base,
        savings_base_tax=savings_base_tax,
        savings_withholdings_applied=savings_withholdings_applied,
        is_beckham_regime=False,
        is_foral_region=is_foral,
        warnings=warnings,
        applied_items=applied,
        regional_items_status=regional_status_list,
        brackets_breakdown=slices,
        marginal_rate_pct=marg_rate,
        effective_rate_pct=eff_rate,
        next_1000_eur_net_gain=next_1000,
        optimization_tips=tips,
    )
