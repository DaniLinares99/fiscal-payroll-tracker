-- =============================================================================
-- Fiscal Payroll Tracker — Migration 004:
-- Beckham Law (Art. 93 LIRPF) & Family Dependents (Mínimo por descendientes)
-- =============================================================================

ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS is_beckham_regime BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS dependents_count SMALLINT NOT NULL DEFAULT 0;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_user_dependents_count'
    ) THEN
        ALTER TABLE public.user_profiles
            ADD CONSTRAINT ck_user_dependents_count
            CHECK (dependents_count >= 0 AND dependents_count <= 10);
    END IF;
END
$$;
