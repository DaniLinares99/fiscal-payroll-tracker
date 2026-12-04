-- =============================================================================
-- Fiscal Payroll Tracker — Migration 003:
-- Persistent Brute-Force Rate Limiter & Supabase Data API (PostgREST) Lockdown
-- =============================================================================

-- 1. Privacy-safe persistent brute-force login attempts (stores SHA-256 hash only — zero PII)
CREATE TABLE IF NOT EXISTS public.login_attempts (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email_hash    VARCHAR(64) NOT NULL,
    attempted_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_login_attempts_hash_time
    ON public.login_attempts (email_hash, attempted_at DESC);

ALTER TABLE public.login_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.login_attempts FORCE ROW LEVEL SECURITY;

-- 2. Defense-in-depth: revoke public PostgREST Data API access for anon/authenticated roles
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE public.user_profiles FROM anon;
        REVOKE ALL ON TABLE public.payrolls FROM anon;
        REVOKE ALL ON TABLE public.audit_logs FROM anon;
        REVOKE ALL ON TABLE public.login_attempts FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE public.user_profiles FROM authenticated;
        REVOKE ALL ON TABLE public.payrolls FROM authenticated;
        REVOKE ALL ON TABLE public.audit_logs FROM authenticated;
        REVOKE ALL ON TABLE public.login_attempts FROM authenticated;
    END IF;
END
$$;

-- 3. Restrict SECURITY DEFINER helper from public API invocation (Advisor lints 0028/0029)
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.proname = 'rls_auto_enable'
    ) THEN
        REVOKE EXECUTE ON FUNCTION public.rls_auto_enable() FROM PUBLIC, anon, authenticated;
    END IF;
END
$$;
