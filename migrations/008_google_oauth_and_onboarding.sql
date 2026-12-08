-- Migration 008: Google OAuth 2.0 support (oauth_provider & google_sub)
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS oauth_provider VARCHAR(32) NOT NULL DEFAULT 'local',
    ADD COLUMN IF NOT EXISTS google_sub VARCHAR(128) UNIQUE DEFAULT NULL;
