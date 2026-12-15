-- =============================================================================
-- Fiscal Payroll Tracker — Migration 011:
-- Explicit Deny-All PostgREST RLS Policy on public.login_attempts
-- Resolves Supabase Security Advisor lint 0008_rls_enabled_no_policy while
-- keeping backend postgres (BYPASSRLS) rate-limiting fully functional.
-- =============================================================================

ALTER TABLE public.login_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.login_attempts FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS login_attempts_deny_public_api ON public.login_attempts;
CREATE POLICY login_attempts_deny_public_api
    ON public.login_attempts
    FOR ALL
    TO anon, authenticated
    USING (false)
    WITH CHECK (false);

REVOKE ALL ON TABLE public.login_attempts FROM PUBLIC, anon, authenticated;
