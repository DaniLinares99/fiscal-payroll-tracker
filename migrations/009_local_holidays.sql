-- Migration 009: User Optional Local Holidays (up to 2 per year/municipality) with Forced RLS
CREATE TABLE IF NOT EXISTS public.user_local_holidays (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    fiscal_year  SMALLINT NOT NULL CHECK (fiscal_year >= 2000 AND fiscal_year <= 2100),
    holiday_date DATE NOT NULL,
    name         VARCHAR(120) NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_user_local_holiday UNIQUE (user_id, fiscal_year, holiday_date)
);

CREATE INDEX IF NOT EXISTS idx_local_holidays_user_year
    ON public.user_local_holidays (user_id, fiscal_year);

ALTER TABLE public.user_local_holidays ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_local_holidays FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS local_holidays_isolation_policy ON public.user_local_holidays;
CREATE POLICY local_holidays_isolation_policy
    ON public.user_local_holidays FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

REVOKE ALL ON public.user_local_holidays FROM anon, authenticated;
