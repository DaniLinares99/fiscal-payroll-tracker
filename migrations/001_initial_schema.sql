-- =============================================================================
-- Fiscal Payroll Tracker — Initial PostgreSQL / Supabase Migration
-- Multi-tenant schema with strict Row Level Security (RLS) & immutability guards
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Helper shim so this migration works both on Supabase (where auth.uid() already exists)
-- and on standalone PostgreSQL (e.g., local Docker Compose / Hetzner Cloud).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
        CREATE SCHEMA auth;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'auth' AND p.proname = 'uid'
    ) THEN
        CREATE FUNCTION auth.uid() RETURNS uuid
        LANGUAGE sql
        STABLE
        AS $func$
            SELECT NULLIF(current_setting('request.jwt.claim.sub', true), '')::uuid;
        $func$;
    END IF;
END
$$;

-- =============================================================================
-- 1. User Profiles Table (1:1 with authenticated user_id)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.user_profiles (
    user_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email              VARCHAR(255) NOT NULL UNIQUE,
    password_hash      VARCHAR(255) NOT NULL,
    full_name          VARCHAR(150) NOT NULL,
    nif                VARCHAR(16)  NOT NULL UNIQUE,
    role               VARCHAR(16)  NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    is_email_verified  BOOLEAN      NOT NULL DEFAULT FALSE,
    email_verified_at  TIMESTAMPTZ  NULL,
    annual_payments    SMALLINT     NOT NULL DEFAULT 12 CHECK (annual_payments IN (12, 14)),
    autonomous_region  VARCHAR(64)  NOT NULL DEFAULT 'Estatal (Referencia)',
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_profiles_email ON public.user_profiles (email);
CREATE INDEX IF NOT EXISTS idx_user_profiles_nif   ON public.user_profiles (nif);

-- =============================================================================
-- 2. Payrolls Table (Strictly scoped to immutable user_id)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.payrolls (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID           NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    company_name       VARCHAR(200)   NOT NULL,
    employee_nif       VARCHAR(16)    NOT NULL,
    year               SMALLINT       NOT NULL CHECK (year >= 2000 AND year <= 2100),
    month              SMALLINT       NOT NULL CHECK (month >= 1 AND month <= 12),
    is_extra_pay       BOOLEAN        NOT NULL DEFAULT FALSE,
    gross_salary       NUMERIC(12, 2) NOT NULL CHECK (gross_salary >= 0),
    ss_contribution    NUMERIC(12, 2) NOT NULL CHECK (ss_contribution >= 0),
    irpf_rate          NUMERIC(5, 2)  NOT NULL CHECK (irpf_rate >= 0 AND irpf_rate <= 60),
    irpf_amount        NUMERIC(12, 2) NOT NULL CHECK (irpf_amount >= 0),
    net_salary         NUMERIC(12, 2) NOT NULL CHECK (net_salary >= 0),
    source_filename    VARCHAR(255)   NOT NULL DEFAULT '',
    document_sha256    VARCHAR(64)    NOT NULL DEFAULT '',
    created_at         TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_payroll_tenant_period_company
        UNIQUE (user_id, year, month, company_name, is_extra_pay)
);

CREATE INDEX IF NOT EXISTS idx_payrolls_user_year_month
    ON public.payrolls (user_id, year, month);
CREATE INDEX IF NOT EXISTS idx_payrolls_user_sha256
    ON public.payrolls (user_id, document_sha256);

-- =============================================================================
-- 3. Immutability & Audit Triggers
-- =============================================================================
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.prevent_user_id_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.user_id IS DISTINCT FROM OLD.user_id THEN
        RAISE EXCEPTION 'user_id is immutable and cannot be modified';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_user_profiles_updated_at ON public.user_profiles;
CREATE TRIGGER trg_user_profiles_updated_at
    BEFORE UPDATE ON public.user_profiles
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_payrolls_updated_at ON public.payrolls;
CREATE TRIGGER trg_payrolls_updated_at
    BEFORE UPDATE ON public.payrolls
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_user_profiles_immutable_uid ON public.user_profiles;
CREATE TRIGGER trg_user_profiles_immutable_uid
    BEFORE UPDATE ON public.user_profiles
    FOR EACH ROW EXECUTE FUNCTION public.prevent_user_id_mutation();

DROP TRIGGER IF EXISTS trg_payrolls_immutable_uid ON public.payrolls;
CREATE TRIGGER trg_payrolls_immutable_uid
    BEFORE UPDATE ON public.payrolls
    FOR EACH ROW EXECUTE FUNCTION public.prevent_user_id_mutation();

-- =============================================================================
-- 4. Row Level Security (RLS) Policies — Tenant Isolation by Design
-- =============================================================================
ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_profiles FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS user_profile_isolation_policy ON public.user_profiles;
CREATE POLICY user_profile_isolation_policy
    ON public.user_profiles
    FOR ALL
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

ALTER TABLE public.payrolls ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.payrolls FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS user_isolation_policy ON public.payrolls;
CREATE POLICY user_isolation_policy
    ON public.payrolls
    FOR ALL
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);
