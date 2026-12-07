-- Migration 006: Add standby_hourly_rate to oncall_rate_configs
ALTER TABLE public.oncall_rate_configs
    ADD COLUMN IF NOT EXISTS standby_hourly_rate NUMERIC(10, 2) NOT NULL DEFAULT 0.00;
