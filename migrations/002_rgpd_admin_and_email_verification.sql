-- =============================================================================
-- Fiscal Payroll Tracker — Migration 002: RGPD Admin Role, Email Verification & Audit Logs
-- Safe idempotent migration for existing Supabase / PostgreSQL deployments
-- =============================================================================

-- 1. Extend user_profiles with role and email verification state
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS role VARCHAR(16) NOT NULL DEFAULT 'user';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_user_profiles_role'
    ) THEN
        ALTER TABLE public.user_profiles
            ADD CONSTRAINT ck_user_profiles_role CHECK (role IN ('user', 'admin'));
    END IF;
END
$$;

ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS is_email_verified BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ NULL;

-- 2. Privacy-compliant Audit Log table (stores UUIDs & action codes only — zero PII/salaries)
CREATE TABLE IF NOT EXISTS public.audit_logs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_user_id   UUID NULL,
    action          VARCHAR(64)  NOT NULL,
    target_user_id  UUID NULL,
    details         VARCHAR(255) NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at
    ON public.audit_logs (created_at DESC);

ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS audit_logs_admin_policy ON public.audit_logs;
CREATE POLICY audit_logs_admin_policy
    ON public.audit_logs
    FOR SELECT
    USING (
        EXISTS (
            SELECT 1
            FROM public.user_profiles up
            WHERE up.user_id = (SELECT auth.uid()) AND up.role = 'admin'
        )
    );

-- 3. Harden trigger function search_path and optimize RLS policies (Supabase Advisor lints)
ALTER FUNCTION public.set_updated_at() SET search_path = '';
ALTER FUNCTION public.prevent_user_id_mutation() SET search_path = '';

DROP POLICY IF EXISTS user_profile_isolation_policy ON public.user_profiles;
CREATE POLICY user_profile_isolation_policy
    ON public.user_profiles
    FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS user_isolation_policy ON public.payrolls;
CREATE POLICY user_isolation_policy
    ON public.payrolls
    FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);
