# 💼 FiscalTracker

[![Landing](https://img.shields.io/badge/Landing-fiscaltracker.es-059669?logo=cloudflare&logoColor=white)](https://fiscaltracker.es)
[![App](https://img.shields.io/badge/App-app.fiscaltracker.es-10B981?logo=render&logoColor=white)](https://app.fiscaltracker.es)
[![CI](https://github.com/DaniLinares99/fiscal-payroll-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/DaniLinares99/fiscal-payroll-tracker/actions/workflows/ci.yml)
[![Typing](https://img.shields.io/badge/mypy-strict-blue)](pyproject.toml)
[![Linting](https://img.shields.io/badge/linter-ruff-D7FF64?logo=ruff&logoColor=black)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Plataforma **SaaS multi-tenant** para el análisis seguro de **nóminas españolas en PDF**: cálculo de IRPF y Seguridad Social, control de guardias y horas extra, plan de pensiones y preparación de la Renta.

> **Probar sin registro:** abre [app.fiscaltracker.es](https://app.fiscaltracker.es) y pulsa el botón de **Demo** (sesión de solo lectura con datos sintéticos).

---

## ✨ Capacidades

| Módulo | Funcionalidad |
| :--- | :--- |
| **📊 Dashboard** | KPIs YTD, desglose mensual (neto, IRPF, SS), distribución acumulada, comparativa interanual y tabla mes a mes. |
| **📄 Nóminas** | Extracción con `pdfplumber` (Sage, A3Nom, Meta4, Workday…), subida masiva, edición y alta manual. Extrae CIF de empresa y conceptos exentos/variables. |
| **🧮 Motor fiscal** | Escala estatal + autonómica, Ley Beckham, mínimos familiares, retribución flexible (Art. 42), alerta de segundo pagador por CIF, simulador y comparador de ofertas. |
| **⏱️ Guardias y horas extra** | Tarifas por usuario, turnos con corte de medianoche, festivos nacionales/autonómicos, importación `.ics`, conciliación contra la nómina y borrador de reclamación a RRHH. |
| **🏦 Plan de pensiones** | Aportaciones por ejercicio (alta, edición y borrado), límites legales y ahorro fiscal estimado. |
| **📑 Informes** | PDF con casillas del Modelo 100 y Excel `.xlsx` multi-hoja «listo para la Renta». |
| **🔐 Seguridad** | Cifrado de campos en reposo (MultiFernet), índice ciego HMAC para el NIF, sesiones revocables, cookies `HttpOnly`, 2FA TOTP, Passkeys (WebAuthn), cabeceras HTTP de seguridad, validación de PDF y RLS forzado en PostgreSQL. |
| **🛡️ RGPD** | Exportación portable JSON (Art. 20), derecho al olvido (Art. 17) y panel de administración con datos minimizados. |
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
        Engine["engine.py · pensions.py · oncall.py"]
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

- **Frontend:** `pwa/` se sirve como archivos estáticos desde FastAPI; no requiere Node ni compilación.
- **Hosting:** landing estática (`landing/`) en `fiscaltracker.es` y API + PWA en `app.fiscaltracker.es` (Render, contenedor Docker). Base de datos en Supabase (UE).
- **Keep-alive:** `.github/workflows/keepalive.yml` evita el arranque en frío del plan gratuito.

---

## 📁 Estructura

```text
.
├── .github/workflows/   # ci.yml (Ruff + Mypy strict + Pytest) · keepalive.yml
├── docker/              # Dockerfile (multi-stage, no-root) y docker-compose.yml
├── landing/             # Landing SEO estática bilingüe + páginas de privacidad
├── migrations/          # 001–005: esquema, RGPD, RLS, Beckham, plataforma comercial
├── pwa/                 # Frontend PWA (index.html, css/, js/, sw.js, manifest)
├── src/
│   ├── api/             # FastAPI: main.py (rutas) y deps.py (auth/repos)
│   ├── config.py        # Ajustes (.env)
│   ├── security.py      # NIF/NIE, scrypt, JWT, validación de PDF
│   ├── crypto.py        # Cifrado de campos, índice ciego, TOTP
│   ├── models.py        # SQLAlchemy 2.0 + Pydantic v2
│   ├── database.py      # Repositorios multi-tenant
│   ├── parser.py        # Extractor de nóminas
│   ├── engine.py        # Motor fiscal
│   ├── oncall.py        # Guardias y horas extra
│   ├── pensions.py      # Plan de pensiones
│   ├── report.py        # PDF y Excel
│   ├── billing.py       # LemonSqueezy + feature flags
│   ├── mailer.py        # Email (Resend / SMTP)
│   ├── i18n.py          # Textos ES/EN
│   └── app.py           # Frontend Streamlit heredado (ya no se despliega)
├── tests/
├── .env.example
├── pyproject.toml
└── requirements.txt
```

---

## ⚠️ Aviso Legal

*FiscalTracker* es una herramienta de análisis fiscal orientativo basada en la escala general estatal + autonómica de referencia de la LIRPF. Las estimaciones no sustituyen al borrador oficial de **Renta Web (AEAT)** ni al asesoramiento de un gestor fiscal colegiado.
