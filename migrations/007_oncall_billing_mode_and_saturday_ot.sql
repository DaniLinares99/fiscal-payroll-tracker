-- Migration 007: On-call hourly-by-day billing mode & split Saturday overtime multiplier
ALTER TABLE public.oncall_rate_configs
    ADD COLUMN IF NOT EXISTS standby_billing_mode VARCHAR(16) NOT NULL DEFAULT 'daily',
    ADD COLUMN IF NOT EXISTS overtime_saturday_multiplier NUMERIC(4, 2) NOT NULL DEFAULT 1.75;
