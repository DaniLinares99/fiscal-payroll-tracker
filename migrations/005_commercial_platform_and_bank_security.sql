-- =============================================================================
-- Fiscal Payroll Tracker — Migration 005:
-- Bank-Grade Encryption, Revocable Sessions, 2FA TOTP, WebAuthn Passkeys,
-- On-Call & Overtime Auditor, Pension Contributions, Flexible Pay & Billing Prep
-- =============================================================================

-- 1. Extend user_profiles for Encryption at Rest, Blind Index & 2FA TOTP
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS nif_ciphertext TEXT NULL,
    ADD COLUMN IF NOT EXISTS nif_blind_index VARCHAR(64) NULL,
    ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS totp_secret_ciphertext TEXT NULL,
    ADD COLUMN IF NOT EXISTS totp_recovery_hashes TEXT NOT NULL DEFAULT '[]';

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_profiles_nif_blind_index
    ON public.user_profiles (nif_blind_index)
    WHERE nif_blind_index IS NOT NULL;

-- 2. Extend payrolls with Company CIF & Flexible Remuneration (Art. 42 LIRPF) + Variable Concepts
ALTER TABLE public.payrolls
    ADD COLUMN IF NOT EXISTS company_cif VARCHAR(16) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS flexible_exempt_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS variable_concepts_json TEXT NOT NULL DEFAULT '[]';

-- 3. Revocable Sessions (Bank-grade session management)
CREATE TABLE IF NOT EXISTS public.active_sessions (
    jti              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    user_agent_hash  VARCHAR(64) NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at       TIMESTAMPTZ NOT NULL,
    revoked_at       TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_active_sessions_user ON public.active_sessions (user_id, revoked_at);

ALTER TABLE public.active_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.active_sessions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS active_sessions_isolation_policy ON public.active_sessions;
CREATE POLICY active_sessions_isolation_policy
    ON public.active_sessions FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 4. WebAuthn / Passkeys (FaceID / TouchID / Windows Hello)
CREATE TABLE IF NOT EXISTS public.webauthn_credentials (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    credential_id    TEXT NOT NULL UNIQUE,
    public_key       TEXT NOT NULL,
    sign_count       INTEGER NOT NULL DEFAULT 0,
    transports       VARCHAR(128) NOT NULL DEFAULT '',
    device_name      VARCHAR(100) NOT NULL DEFAULT 'Passkey',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at     TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_webauthn_user ON public.webauthn_credentials (user_id);

ALTER TABLE public.webauthn_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.webauthn_credentials FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS webauthn_isolation_policy ON public.webauthn_credentials;
CREATE POLICY webauthn_isolation_policy
    ON public.webauthn_credentials FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 5. On-Call & Overtime Rate Config, Shifts, and Callouts
CREATE TABLE IF NOT EXISTS public.oncall_rate_configs (
    user_id                     UUID PRIMARY KEY REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    base_annual_salary          NUMERIC(12, 2) NOT NULL DEFAULT 36000.00,
    annual_convention_hours     NUMERIC(7, 2)  NOT NULL DEFAULT 1760.00,
    overtime_weekday_multiplier NUMERIC(4, 2)  NOT NULL DEFAULT 1.75,
    overtime_holiday_multiplier NUMERIC(4, 2)  NOT NULL DEFAULT 2.00,
    standby_weekday_rate        NUMERIC(8, 2)  NOT NULL DEFAULT 30.00,
    standby_saturday_rate       NUMERIC(8, 2)  NOT NULL DEFAULT 45.00,
    standby_sunday_holiday_rate NUMERIC(8, 2)  NOT NULL DEFAULT 60.00,
    standby_special_holiday_rate NUMERIC(8, 2) NOT NULL DEFAULT 90.00,
    payroll_lag_months          SMALLINT       NOT NULL DEFAULT 0 CHECK (payroll_lag_months IN (0, 1)),
    updated_at                  TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

ALTER TABLE public.oncall_rate_configs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.oncall_rate_configs FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS oncall_rate_configs_isolation_policy ON public.oncall_rate_configs;
CREATE POLICY oncall_rate_configs_isolation_policy
    ON public.oncall_rate_configs FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

CREATE TABLE IF NOT EXISTS public.oncall_shifts (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    starts_at     TIMESTAMPTZ NOT NULL,
    ends_at       TIMESTAMPTZ NOT NULL,
    shift_type    VARCHAR(32) NOT NULL DEFAULT 'standby' CHECK (shift_type IN ('standby', 'scheduled_overtime')),
    source        VARCHAR(24) NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ics_import')),
    external_uid  VARCHAR(255) NOT NULL DEFAULT '',
    notes         VARCHAR(255) NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_oncall_shifts_user_time ON public.oncall_shifts (user_id, starts_at DESC);

ALTER TABLE public.oncall_shifts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.oncall_shifts FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS oncall_shifts_isolation_policy ON public.oncall_shifts;
CREATE POLICY oncall_shifts_isolation_policy
    ON public.oncall_shifts FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

CREATE TABLE IF NOT EXISTS public.oncall_callouts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    shift_id            UUID NULL REFERENCES public.oncall_shifts(id) ON DELETE SET NULL,
    starts_at           TIMESTAMPTZ NOT NULL,
    ends_at             TIMESTAMPTZ NOT NULL,
    is_billable_overtime BOOLEAN NOT NULL DEFAULT TRUE,
    resolution_notes    VARCHAR(255) NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_oncall_callouts_user_time ON public.oncall_callouts (user_id, starts_at DESC);

ALTER TABLE public.oncall_callouts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.oncall_callouts FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS oncall_callouts_isolation_policy ON public.oncall_callouts;
CREATE POLICY oncall_callouts_isolation_policy
    ON public.oncall_callouts FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 6. Pension Plan Contributions per Fiscal Year (Arts. 51-52 LIRPF)
CREATE TABLE IF NOT EXISTS public.pension_contributions (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           UUID NOT NULL REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    fiscal_year       SMALLINT NOT NULL CHECK (fiscal_year >= 2000 AND fiscal_year <= 2100),
    contribution_date DATE NOT NULL,
    plan_type         VARCHAR(32) NOT NULL DEFAULT 'individual' CHECK (plan_type IN ('individual', 'employer_promoted')),
    amount            NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    provider_name     VARCHAR(150) NOT NULL DEFAULT '',
    notes             VARCHAR(255) NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pension_user_year ON public.pension_contributions (user_id, fiscal_year);

ALTER TABLE public.pension_contributions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pension_contributions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS pension_isolation_policy ON public.pension_contributions;
CREATE POLICY pension_isolation_policy
    ON public.pension_contributions FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 7. Monetization / Subscriptions Prep (inactive while BILLING_ENABLED=false)
CREATE TABLE IF NOT EXISTS public.user_subscriptions (
    user_id                  UUID PRIMARY KEY REFERENCES public.user_profiles(user_id) ON DELETE CASCADE,
    plan_tier                VARCHAR(16) NOT NULL DEFAULT 'free' CHECK (plan_tier IN ('free', 'pro')),
    provider                 VARCHAR(24) NOT NULL DEFAULT 'lemonsqueezy',
    external_customer_id     VARCHAR(128) NOT NULL DEFAULT '',
    external_subscription_id VARCHAR(128) NOT NULL DEFAULT '',
    status                   VARCHAR(24) NOT NULL DEFAULT 'active',
    current_period_end       TIMESTAMPTZ NULL,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.user_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_subscriptions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS subscriptions_isolation_policy ON public.user_subscriptions;
CREATE POLICY subscriptions_isolation_policy
    ON public.user_subscriptions FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 8. Revoke public PostgREST Data API access on all new tables
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'active_sessions',
        'webauthn_credentials',
        'oncall_rate_configs',
        'oncall_shifts',
        'oncall_callouts',
        'pension_contributions',
        'user_subscriptions'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon', tbl);
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE format('REVOKE ALL ON TABLE public.%I FROM authenticated', tbl);
        END IF;
    END LOOP;
END
$$;
