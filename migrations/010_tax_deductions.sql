-- Migration 010: Spanish IRPF Tax Reliefs & Deductions per User/Year with Forced RLS
CREATE TABLE IF NOT EXISTS public.user_tax_deductions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    fiscal_year     SMALLINT NOT NULL CHECK (fiscal_year >= 2000 AND fiscal_year <= 2100),
    deductions_json TEXT NOT NULL DEFAULT '{}',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_user_tax_deductions_year UNIQUE (user_id, fiscal_year)
);

CREATE INDEX IF NOT EXISTS idx_tax_deductions_user_year
    ON public.user_tax_deductions (user_id, fiscal_year);

ALTER TABLE public.user_tax_deductions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_tax_deductions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tax_deductions_isolation_policy ON public.user_tax_deductions;
CREATE POLICY tax_deductions_isolation_policy
    ON public.user_tax_deductions FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

REVOKE ALL ON public.user_tax_deductions FROM anon, authenticated;
