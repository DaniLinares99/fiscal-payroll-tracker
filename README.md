# 💼 FiscalTracker

[![Landing](https://img.shields.io/badge/Landing-fiscaltracker.es-059669?logo=cloudflare&logoColor=white)](https://fiscaltracker.es)
[![App](https://img.shields.io/badge/App-app.fiscaltracker.es-10B981?logo=render&logoColor=white)](https://app.fiscaltracker.es)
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
| **📊 Dashboard** | KPIs YTD y medias mensuales, desglose mensual, donut YTD, comparativa interanual, Semáforo IRPF, Ajuste Modelo 145, simulador «Qué pasa si…» (con copia de resumen), visita guiada interactiva de 5 pasos y tabla mes a mes. |
| **📄 Nóminas** | Subida masiva drag & drop con `pdfplumber` (Sage, A3Nom, Meta4, Workday…), importación opcional desde Google Drive (`drive.file`), visor rápido modal, edición, borrado, alta manual con cálculo automático, muestra 1-clic e interruptor de Paga Extra. |
| **🧮 Motor fiscal** | Escala estatal + las 19 autonomías/ciudades autónomas, Ley Beckham, mínimos familiares, retribución flexible (Art. 42), alerta de segundo pagador por CIF y comparador de ofertas con copia de resumen. |
| **⏱️ Guardias y horas extra** | Tarifa horaria y diaria por día y **festivo autonómico BOE / local**, desglose día a día, botón rápido de semana completa (7 días), importación `.ics` con validación, horas extra/intervenciones, conciliación frente a nómina y copia 1-clic de reclamación RRHH. |
| **📅 Calendario Laboral** | Festivos oficiales BOE (**2026–2027**) para las 19 CCAA, días laborables del mes/año, puentes detectados, **2 festivos locales opcionales** sincronizados con Guardias y exportación `.ics`. |
| **🏦 Plan de pensiones** | Aportaciones por ejercicio (alta, edición, borrado e importación masiva CSV bancaria drag & drop), límites legales y ahorro fiscal estimado. |
| **📑 Informes** | PDF con casillas del Modelo 100 y Excel `.xlsx` multi-hoja «listo para la Renta». |
| **🔐 Seguridad y Acceso** | Acceso con Google OAuth 2.0, Magic Link sin contraseña, Passkeys (WebAuthn) o email/contraseña; cifrado MultiFernet en reposo, índice ciego HMAC para el NIF, sesiones revocables, cookies `HttpOnly`, 2FA TOTP, rate limiting persistente, magic-bytes PDF/`.ics` y RLS forzado. |
| **🛡️ RGPD y Soporte** | Exportación portable JSON (Art. 20), derecho al olvido (Art. 17), panel admin sin PII, modo privacidad persistente (`P`) y canal oficial `soporte@fiscaltracker.es`. |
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
├── migrations/          # 001–009: esquema, RGPD, RLS, Beckham, comercial, OAuth, festivos locales
├── pwa/                 # Frontend PWA (index.html, css/, js/, sw.js, manifest, iconos SVG/PNG)
├── src/
│   ├── api/             # FastAPI: main.py (rutas) y deps.py (auth/repos)
│   ├── config.py        # Ajustes (.env)
│   ├── security.py      # NIF/NIE, scrypt, JWT, validación de PDF
│   ├── crypto.py        # Cifrado de campos, índice ciego, TOTP
│   ├── models.py        # SQLAlchemy 2.0 + Pydantic v2
│   ├── database.py      # Repositorios multi-tenant
│   ├── parser.py        # Extractor de nóminas
│   ├── engine.py        # Motor fiscal
│   ├── holidays.py      # Calendario laboral BOE (2026-2027) y festivos locales
│   ├── oncall.py        # Guardias y horas extra
│   ├── pensions.py      # Plan de pensiones
│   ├── report.py        # PDF y Excel
│   ├── billing.py       # LemonSqueezy + feature flags
│   └── mailer.py        # Email (Resend / SMTP)
├── tests/
├── .env.example
├── pyproject.toml
└── requirements.txt
```

---

## ⚠️ Aviso Legal

*FiscalTracker* es una herramienta de análisis fiscal orientativo basada en la escala general estatal + autonómica de referencia de la LIRPF. Las estimaciones no sustituyen al borrador oficial de **Renta Web (AEAT)** ni al asesoramiento de un gestor fiscal colegiado.
