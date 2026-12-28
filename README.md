# 💼 FiscalTracker

[![Landing](https://img.shields.io/badge/Landing-fiscaltracker.es-059669?logo=cloudflare&logoColor=white)](https://fiscaltracker.es)
[![App](https://img.shields.io/badge/App-app.fiscaltracker.es-10B981?logo=vercel&logoColor=white)](https://app.fiscaltracker.es)
[![CI](https://github.com/DaniLinares99/fiscal-payroll-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/DaniLinares99/fiscal-payroll-tracker/actions/workflows/ci.yml)
[![Typing](https://img.shields.io/badge/mypy-strict-blue)](pyproject.toml)
[![Linting](https://img.shields.io/badge/linter-ruff-D7FF64?logo=ruff&logoColor=black)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Plataforma **SaaS multi-tenant** para el análisis seguro de **nóminas españolas en PDF**: cálculo de IRPF y Seguridad Social, control de guardias y horas extra, plan de pensiones y preparación de la Renta.

> 🚀 **[Probar Demo Interactiva en 1 clic (sin registro)](https://app.fiscaltracker.es/?demo=1)** — Sesión sandbox en memoria precargada con nóminas (2 pagadores), guardias con discrepancia y plan de pensiones. Activa el botón **👁️ Modo Privacidad** en la esquina superior derecha para difuminar importes al instante.

---

## 📸 Capturas de Pantalla *(Escritorio & Móvil PWA)*

### 💻 Vista Escritorio (Dashboard · Guardias Pro · Nóminas)

| Dashboard & Semáforo IRPF | Auditor de Guardias (Desglose Día a Día) | Historial de Nóminas |
| :---: | :---: | :---: |
| ![Dashboard Escritorio](docs/screenshots/desktop-dashboard.png) | ![Guardias Escritorio](docs/screenshots/desktop-oncall.png) | ![Nóminas Escritorio](docs/screenshots/desktop-payrolls.png) |

### 📱 Vista Móvil PWA (`100dvh` + Barra Inferior + Modo Privacidad `👁️`)

| Dashboard Móvil | Guardias & Reclamación RRHH | Nóminas Móvil |
| :---: | :---: | :---: |
| <img src="docs/screenshots/mobile-dashboard.jpg" alt="Dashboard Móvil" width="240" /> | <img src="docs/screenshots/mobile-oncall.jpg" alt="Guardias Móvil" width="240" /> | <img src="docs/screenshots/mobile-payrolls.jpg" alt="Nóminas Móvil" width="240" /> |

---

## ✨ Capacidades

| Módulo | Funcionalidad |
| :--- | :--- |
| **📊 Centro de Control + IA** | KPIs YTD y medias mensuales, desglose mensual, donut YTD, comparativa interanual, Semáforo IRPF, **Explicación de Renta con IA Zero-PII**, **Auditor Automático de Nóminas** (base máxima SS, anomalías MEI, saltos de IRPF), Ajuste Modelo 145, simulador «Qué pasa si…», puente hipotecario hacia **HomeTracker** y visita guiada de 5 pasos. |
| **📄 Nóminas PDF** | Subida masiva drag & drop con `pdfplumber` (Sage, A3Nom, Meta4, SAP/Sorigué, Workday…) + **fallback híbrido Gemini Zero-PII** para formatos desconocidos (100 % en RAM, aviso automático para PDFs con contraseña), importación opcional desde Google Drive (`drive.file`), visor modal, edición y Paga Extra. |
| **🧮 Motor fiscal & Renta** | Reglas fiscales anuales versionadas (`data/tax_rules/2025–2027.json`), **Radar semanal automático del BOE** (GitHub Actions), escala estatal + 19 CCAA, Base del Ahorro (19 %–30 % + Art. 49), deducciones estatales/autonómicas, Ley Beckham, mínimos familiares, Art. 96 (2 pagadores) y comparador de ofertas. |
| **⏱️ Guardias y horas extra** | Tarifa horaria y diaria por día y **festivo autonómico BOE / local**, desglose día a día, semana completa con selector de hora de inicio, importación `.ics`, horas extra/intervenciones, conciliación frente a nómina y copia 1-clic de reclamación RRHH. |
| **📅 Calendario Laboral** | Festivos oficiales BOE (**2026–2027**) para las 19 CCAA, días laborables del mes/año, puentes detectados, **2 festivos locales opcionales** sincronizados con Guardias y exportación `.ics`. |
| **🏦 Plan de pensiones** | Aportaciones por ejercicio (alta, edición, borrado e importación masiva CSV bancaria drag & drop), límites legales y ahorro fiscal estimado. |
| **📑 Informes & Guía** | PDF con casillas del Modelo 100 (incl. Base del Ahorro), Excel `.xlsx` multi-hoja y vista integrada **📚 Guía y Ayuda** con acordeones fiscales. |
| **🔐 Seguridad A+ y Acceso** | Google OAuth 2.0, Magic Link, email/contraseña; cifrado MultiFernet en reposo, índice ciego HMAC para NIF, sesiones revocables, cookies `HttpOnly`, 2FA TOTP, **alertas de seguridad por email**, rate limiting persistente, magic-bytes PDF/`.ics`, RLS forzado (`0` warnings en Supabase), cabeceras **A+** (`landing/_headers`) y `pip-audit` + Dependabot. |
| **🛡️ RGPD y Tracker Suite** | Exportación portable JSON (Art. 20), derecho al olvido (Art. 17), panel admin sin PII, modo privacidad persistente (`P`), enlace cruzado **FiscalTracker ↔ HomeTracker** y soporte en `soporte@fiscaltracker.es`. |
| **💳 Monetización** | Webhook de LemonSqueezy y `FeatureGate` preparados; desactivados con `BILLING_ENABLED=false`. |

---

## 🏗️ Arquitectura

```mermaid
flowchart TB
    subgraph Client["PWA (pwa/) · ES/EN · sin build"]
        UI["HTML + CSS + ES modules + Service Worker"]
    end

    subgraph API["FastAPI (src/api/)"]
        Routes["REST /api/v1 · cookies HttpOnly · cabeceras de seguridad"]
    end

    subgraph Core["Dominio (src/)"]
        Sec["security.py · crypto.py"]
        Parser["parser.py"]
        Engine["engine.py · holidays.py · pensions.py · oncall.py"]
        Report["report.py"]
        Billing["billing.py"]
        DB["database.py · models.py"]
    end

    subgraph Data["Persistencia"]
        PG["PostgreSQL / Supabase (RLS)"]
        SQLite["SQLite (desarrollo y CI)"]
    end

    UI --> Routes
    Routes --> Sec
    Routes --> Parser
    Routes --> Engine
    Routes --> Report
    Routes --> Billing
    Sec --> DB
    Engine --> DB
    DB --> PG
    DB --> SQLite
```

- **Frontend:** `pwa/` se sirve como archivos estáticos desde FastAPI siguiendo el Design System oficial de la **Tracker FinTech Suite** (100 % alineado con [HomeTracker](https://hometracker.es)); no requiere Node ni compilación.
- **Hosting (0 €/mes):** landing SEO estática (`landing/` + `wrangler.jsonc` + `landing/_headers`) en **Cloudflare Workers Static Assets** (`fiscaltracker.es`), API + PWA en **Vercel Free Serverless** (`app.fiscaltracker.es`, región europea `fra1` Frankfurt, `api/index.py` + `vercel.json`) y PostgreSQL + RLS en **Supabase EU**.
- **Automatizaciones:** `.github/workflows/ci.yml` (`pip-audit`, Ruff, Mypy strict, Pytest), `boe-radar.yml` (radar semanal BOE), `supabase-keepalive.yml` (keep-alive SQL cada 3 días) y `dependabot.yml`.

---

## 📁 Estructura

```text
.
├── .github/             # ci.yml (pip-audit + Ruff + Mypy + Pytest), boe-radar.yml, supabase-keepalive.yml, dependabot.yml
├── api/                 # index.py (entrypoint FastAPI Serverless para Vercel)
├── data/tax_rules/      # Parámetros fiscales anuales versionados (2025.json, 2026.json, 2027.json)
├── docker/              # Dockerfile (multi-stage, no-root, con Tesseract OCR) y docker-compose.yml
├── landing/             # Landing SEO estática bilingüe (Cloudflare Workers) + _headers A+
├── migrations/          # 001–011: esquema, RGPD, RLS completo, Beckham, comercial, OAuth, festivos, deducciones
├── pwa/                 # Frontend PWA (index.html, css/, js/, sw.js, manifest, iconos SVG/PNG)
├── scripts/             # generate_seo_pages.py y boe_radar.py (API Datos Abiertos BOE)
├── src/
│   ├── api/             # FastAPI: main.py (rutas) y deps.py (auth/repos)
│   ├── ai_advisor.py    # Explicador de Renta IA Zero-PII (caché SHA-256 + fallback local)
│   ├── ai_parser.py     # Fallback híbrido Gemini Zero-PII para nóminas PDF desconocidas
│   ├── ocr.py           # OCR local Zero-PII en RAM (activo en despliegues Docker con Tesseract)
│   ├── tax_rules.py     # Cargador tipado de reglas fiscales anuales (data/tax_rules/)
│   ├── deductions.py    # Deducciones estatales/autonómicas + Base del Ahorro + tramos IRPF
│   ├── config.py        # Ajustes (.env)
│   ├── security.py      # NIF/NIE, scrypt, JWT, validación de PDF
│   ├── crypto.py        # Cifrado de campos, índice ciego, TOTP
│   ├── models.py        # SQLAlchemy 2.0 + Pydantic v2
│   ├── database.py      # Repositorios multi-tenant (NullPool automático en Vercel Serverless)
│   ├── parser.py        # Extractor local de nóminas PDF
│   ├── engine.py        # Motor fiscal + Auditor Automático de Nóminas
│   ├── holidays.py      # Calendario laboral BOE (2026-2027) y festivos locales
│   ├── oncall.py        # Guardias y horas extra
│   ├── pensions.py      # Plan de pensiones
│   ├── report.py        # PDF Modelo 100 y Excel (.xlsx)
│   ├── billing.py       # LemonSqueezy + feature flags
│   └── mailer.py        # Email transaccional y alertas de seguridad (Resend / SMTP)
├── tests/
├── vercel.json          # Despliegue Vercel FastAPI Serverless (app.fiscaltracker.es, fra1)
├── wrangler.jsonc       # Despliegue Cloudflare Workers Static Assets (fiscaltracker.es)
├── .env.example
├── pyproject.toml
├── requirements.txt
└── requirements-dev.txt
```

---

## ⚠️ Aviso Legal

*FiscalTracker* es una herramienta de análisis fiscal orientativo basada en la escala general estatal + autonómica de referencia de la LIRPF. Las estimaciones no sustituyen al borrador oficial de **Renta Web (AEAT)** ni al asesoramiento de un gestor fiscal colegiado.
