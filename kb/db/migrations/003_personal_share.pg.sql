-- Schema v3 (PostgreSQL): personal-base sharing audience.

ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS share_scope TEXT NOT NULL DEFAULT '';

UPDATE _schema_version SET version = 3;
