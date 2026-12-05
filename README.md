# 💼 Fiscal Payroll Tracker

[![Landing SEO](https://img.shields.io/badge/Landing-FiscalTracker-059669?logo=cloudflare&logoColor=white)](https://fiscaltracker-landing.onrender.com)
[![Live Demo](https://img.shields.io/badge/Live%20App-Render%20(EU)-10B981?logo=render&logoColor=white)](https://fiscal-payroll-tracker.onrender.com)
[![CI](https://github.com/DaniLinares99/fiscal-payroll-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/DaniLinares99/fiscal-payroll-tracker/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Typing](https://img.shields.io/badge/mypy-strict-blue)](pyproject.toml)
[![Linting](https://img.shields.io/badge/linter-ruff-D7FF64?logo=ruff&logoColor=black)](pyproject.toml)
[![Security](https://img.shields.io/badge/Security-PostgreSQL%20RLS%20%2B%20JWT-10B981)](migrations/001_initial_schema.sql)
[![Docker](https://img.shields.io/badge/Docker-Multi--Stage%20Non--Root-2496ED?logo=docker&logoColor=white)](docker/Dockerfile)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> **🚀 Demo en Vivo:** [https://fiscal-payroll-tracker.onrender.com](https://fiscal-payroll-tracker.onrender.com) *(desplegada en Europa/Frankfurt con Supabase PostgreSQL + RLS; el primer arranque en el tier gratuito de Render puede tardar ~30–50 s)*.  
> Para probarla en 30 segundos: regístrate con un NIF de prueba (p. ej. `12345678Z`), abre **Subir Nómina (PDF)** y usa el generador integrado de PDFs de muestra (válido y con NIF ajeno para ver el bloqueo antierror en acción).

Plataforma **SaaS multi-tenant** diseñada con estándares de ingeniería de producción para el procesamiento seguro de **nóminas españolas en PDF** y el cálculo de liquidaciones fiscales (**IRPF y Seguridad Social**).

Construida bajo principios de **arquitectura limpia**, **tipado estricto (`mypy --strict`)**, **seguridad por diseño (Row Level Security + validación cruzada de NIF/NIE)**, **CI/CD automatizado** y empaquetado **Docker multi-stage** listo para producción por **10–15 €/mes**.

---

## ✨ Capacidades Principales

| Módulo | Funcionalidad |
| :--- | :--- |
| **🔒 Aislamiento Multi-Tenant (RLS)** | Cada entidad (`user_profiles`, `payrolls`, `audit_logs`, `login_attempts`) queda vinculada a `user_id` UUID inmutable. PostgreSQL aplica **Row Level Security (`FORCE ROW LEVEL SECURITY`)**, triggers inmutables y **Data API pública revocada** (0 alertas en Supabase Security Advisor). |
| **🛡️ Validación Cruzada Antierror y Auth** | Algoritmo oficial **módulo 23** para NIF/NIE (bloqueando PDFs ajenos), verificación de email por enlace JWT de propósito único, recuperación de contraseña stateless de **un solo uso** (`pwd_fp`) y **rate limiter persistente en PostgreSQL** (`DatabaseLoginRateLimiter`, SHA-256 sin PII). |
| **🏛️ Administración y Derechos RGPD (Arts. 5, 17, 20 y 25)** | Panel de administración con **minimización estricta**, buscador y filtros de auditoría (cero acceso a salarios/PDFs), **exportación portable JSON (Art. 20)** y **Derecho al Olvido en cascada (Art. 17)**. |
| **📄 Extractor Multi-ERP + Alta Manual (`parser.py`)** | Motor `pdfplumber` + regex compatible con **Sage**, **A3Nom**, **Meta4**, **Workday**, plantillas corporativas tabulares multipágina (incluyendo retribución en especie e ingresos a cuenta), **subida masiva por lotes**, **edición de nóminas** y **registro manual** para PDFs escaneados. |
| **📊 Motor Fiscal LIRPF + Comparativa YoY (`engine.py`)** | Acumulados **YTD**, medias mensuales, carga fiscal total, 18 escalas estatal + autonómicas, **alerta multi-pagador (Art. 96)**, cálculo de **% IRPF para meses restantes**, **Semáforo de Retención**, **comparativa interanual** y simulador interactivo «Qué pasa si…». |
| **📑 UI FinTech Oscura + Landing SEO + PDF (`app.py`, `landing/`)** | Tema oscuro FinTech, gráficas Plotly transparentes, **Landing Page SEO estática** (Open Graph, JSON-LD, `sitemap.xml`), exportación CSV/JSON y **descarga en 1 clic de Informe Fiscal Anual en PDF**. |

---

## 🏗️ Arquitectura del Sistema

```mermaid
flowchart TB
    subgraph Client["Frontend SaaS (Streamlit Multi-User)"]
        AuthUI["Login / Registro (NIF Módulo 23)"]
        UploadUI["Subida PDF + Generador Demo"]
        DashUI["Dashboard YTD · Plotly · Semáforo IRPF"]
    end

    subgraph Core["Capa de Dominio y Seguridad (src/)"]
        Config["config.py (Pydantic Settings)"]
        Sec["security.py (scrypt · PyJWT · NIF Cross-Check)"]
        Parser["parser.py (pdfplumber · Regex ES · Decimal)"]
        Engine["engine.py (YTD · Escala LIRPF · Proyección)"]
        Models["models.py (SQLAlchemy 2.0 · Pydantic v2)"]
        DB["database.py (Tenant Session · RLS Context)"]
    end

    subgraph Data["Persistencia Multi-Tenant"]
        PG["PostgreSQL 16 / Supabase (RLS + Triggers)"]
        SQLite["SQLite (Dev Local / CI)"]
    end

    AuthUI --> Sec
    Sec --> DB
    UploadUI --> Parser
    Parser --> Sec
    Sec -- "NIF Match OK" --> DB
    Sec -. "NIF Mismatch -> Bloqueo" .-> UploadUI
    DashUI --> Engine
    Engine --> DB
    Models --> DB
    Config --> Core
    DB --> PG
    DB --> SQLite
```

---

## 🔐 Seguridad por Diseño (Defense in Depth)

1. **Row Level Security en PostgreSQL / Supabase** (`migrations/001_initial_schema.sql`):
   ```sql
   ALTER TABLE public.payrolls ENABLE ROW LEVEL SECURITY;
   ALTER TABLE public.payrolls FORCE ROW LEVEL SECURITY;

   CREATE POLICY user_isolation_policy
       ON public.payrolls
       FOR ALL
       USING (auth.uid() = user_id)
       WITH CHECK (auth.uid() = user_id);
   ```
   - Cada transacción en PostgreSQL inyecta `SET LOCAL request.jwt.claim.sub = <user_id>`, garantizando aislamiento incluso a nivel de motor de base de datos.
   - Los triggers `prevent_user_id_mutation` bloquean cualquier intento de reasignar una nómina a otro `user_id`.
2. **Aislamiento en Capa de Repositorio**: Todas las consultas (`list_for_user`, `get_for_user`, `delete_for_user`) exigen explícitamente `user_id: UUID` como parámetro obligatorio.
3. **Validación Cruzada Antierror de NIF/NIE**: Antes de persistir, `verify_document_nif_ownership()` compara en tiempo constante (`hmac.compare_digest`) el NIF/NIE del perfil autenticado con el extraído del PDF y enmascara el identificador en logs y alertas (`12*****8Z`).
4. **Criptografía Moderna**: Contraseñas derivadas con `hashlib.scrypt` (`N=16384, r=8, p=1` + salt de 128 bits) y sesiones stateless firmadas con **PyJWT** con expiración estricta.
5. **Contenedor Hardened**: Imagen multi-stage sobre `python:3.12-slim` ejecutándose bajo usuario no-root (`appuser`, UID `10001`).

---

## 📁 Estructura del Proyecto

```text
fiscal-payroll-tracker/
├── .github/
│   └── workflows/
│       └── ci.yml               # GitHub Actions (Ruff + Mypy Strict + Pytest + Coverage)
├── docker/
│   ├── Dockerfile               # Build multi-stage slim con usuario no-root + healthcheck
│   └── docker-compose.yml       # Orquestación local App + PostgreSQL 16 + migración RLS
├── migrations/
│   └── 001_initial_schema.sql   # DDL PostgreSQL / Supabase con políticas RLS y triggers
├── src/
│   ├── __init__.py
│   ├── config.py                # Pydantic BaseSettings (.env)
│   ├── security.py              # Validación NIF/NIE, antierror, scrypt, JWT y adaptador Supabase
│   ├── models.py                # Modelos SQLAlchemy 2.0 y esquemas Pydantic v2
│   ├── database.py              # Conexión SQLite/PostgreSQL y repositorios multi-tenant
│   ├── parser.py                # Extractor pdfplumber + regex para nóminas españolas
│   ├── engine.py                # Motor de agregación YTD, tipo efectivo y semáforo IRPF
│   └── app.py                   # Frontend multi-usuario Streamlit + Plotly
├── tests/
│   ├── test_parser.py           # Tests de sanitización ES, formatos ERP y PDF end-to-end
│   ├── test_engine.py           # Tests de YTD, escala progresiva LIRPF y semáforo
│   └── test_security.py         # Tests de NIF/NIE, bloqueo antierror, JWT y aislamiento tenant
├── .env.example
├── .gitignore
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## 🚀 Inicio Rápido (Windows 11 / PowerShell)

### 1. Desarrollo Local con SQLite

```powershell
# 1. Crear y activar entorno virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Configurar variables de entorno
Copy-Item .env.example .env

# 4. Arrancar la aplicación
streamlit run src/app.py
```

Abre `http://localhost:8501`, regístrate con un NIF/NIE válido (por ejemplo `12345678Z` en local) y utiliza el botón integrado **«Generar PDFs de demostración»** en la pestaña *Subir Nómina* para probar tanto el flujo válido como el bloqueo de seguridad por NIF ajeno.

### 2. Stack Completo Local con Docker + PostgreSQL 16 (RLS Activo)

```powershell
docker compose -f docker/docker-compose.yml up --build
```

El contenedor de PostgreSQL ejecuta automáticamente `migrations/001_initial_schema.sql` al inicializarse, dejando creadas las tablas, triggers de inmutabilidad y políticas RLS.

---

## 🧪 Calidad, Tipado y Tests

```powershell
# Linting (estilo, imports y análisis de seguridad Bandit vía Ruff)
ruff check src tests

# Tipado estricto (mypy --strict + plugin Pydantic)
mypy src tests

# Suite completa de tests con cobertura mínima exigida (80%+)
pytest -v
```

---

## ☁️ Guía de Despliegue en Producción (10–15 €/mes)

Diseñada para mantener **cumplimiento RGPD (servidores en la UE)**, HTTPS automático y aislamiento de datos a un coste mensual reducido:

### Comparativa de Costes Estimados

| Arquitectura | Componentes | Región UE | Coste Estimado / mes |
| :--- | :--- | :--- | :--- |
| **Opción A — Managed PaaS (Recomendada)** | **Render Starter** (7 $/mes) o **Fly.io** (~6 €/mes) + **Supabase Free / Pro** (0–25 $) | Frankfurt (`eu-central-1`) | **~7 – 12 €/mes** |
| **Opción B — VPS Soberano** | **Hetzner Cloud CX22** (2 vCPU, 4 GB RAM, 4,51 €/mes) + **Supabase Free** (0 €) + **Caddy TLS** | Falkenstein / Nuremberg | **~5 – 10 €/mes** |

### Paso a Paso: Despliegue en Fly.io o Render + Supabase

#### 1. Configurar Base de Datos y RLS en Supabase
1. Crea un proyecto en [Supabase](https://supabase.com) seleccionando región **EU Central (Frankfurt)**.
2. Abre **SQL Editor** y ejecuta el contenido completo de [`migrations/001_initial_schema.sql`](migrations/001_initial_schema.sql).
3. Verifica en **Authentication → Policies** que tanto `public.user_profiles` como `public.payrolls` muestran **RLS Enabled** con la política `user_isolation_policy`.
4. Copia la cadena de conexión desde **Project Settings → Database → Connection String (URI)** (modo Session Pooler o Direct) y el `JWT Secret` en **Settings → API**.

#### 2. Desplegar el Contenedor en Render (o Fly.io)

**En Render (1 clic con Blueprint `render.yaml`):**
1. En Render, selecciona **New + → Blueprint** y conecta `DaniLinares99/fiscal-payroll-tracker`.
2. Render detectará automáticamente [`render.yaml`](render.yaml) (Docker, región **Frankfurt UE**, healthcheck `/_stcore/health` y generación automática de `JWT_SECRET_KEY`).
3. Cuando solicite `DATABASE_URL`, pega la cadena **Session Pooler (IPv4)** de Supabase (`postgresql+psycopg://postgres.<PROJECT_REF>:<PASSWORD>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres?sslmode=require`).
4. Pulsa **Apply** y en ~3 minutos tendrás tu SaaS pública en HTTPS. *(Para 0 cold-starts en producción, cambia `plan: free` a `plan: starter` — 7 $/mes).*

**Alternativa en Fly.io (CLI):**
```powershell
fly launch --dockerfile docker/Dockerfile --region mad --no-deploy
fly secrets set `
  APP_ENV=production `
  DATABASE_URL="postgresql+psycopg://postgres:<PASSWORD>@db.<PROJECT_REF>.supabase.co:5432/postgres?sslmode=require" `
  JWT_SECRET_KEY="<64-char-random-secret>"
fly deploy
```

**Alternativa en Hetzner Cloud (Ubuntu 24.04 + Docker + Caddy):**
1. Provisiona una instancia **CX22** en Nuremberg/Falkenstein (~4,51 €/mes) con firewall permitiendo únicamente `80/tcp`, `443/tcp` y `22/tcp`.
2. Clona el repositorio, crea `.env` con credenciales seguras y ejecuta `docker compose -f docker/docker-compose.yml up -d --build`.
3. Coloca **Caddy** como reverse proxy hacia `localhost:8501` para certificados Let's Encrypt automáticos con renovación sin mantenimiento.

---

## ⚠️ Aviso Legal

*Fiscal Payroll Tracker* es una herramienta de ingeniería y análisis fiscal orientativo basada en la escala general estatal + autonómica de referencia de la LIRPF. Las estimaciones de cuota anual no sustituyen al borrador oficial de **Renta Web (AEAT)** ni al asesoramiento de un gestor fiscal colegiado, ya que cada contribuyente puede aplicar deducciones autonómicas, mínimos familiares o reducciones específicas adicionales.
