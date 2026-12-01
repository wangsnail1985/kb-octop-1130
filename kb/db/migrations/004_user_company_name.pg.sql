-- Schema v4 (PostgreSQL): company display name on the identity mirror.

ALTER TABLE users ADD COLUMN IF NOT EXISTS company_name TEXT NOT NULL DEFAULT '';

UPDATE _schema_version SET version = 4;
