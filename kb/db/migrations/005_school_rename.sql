-- Schema v5: rebrand the org tier "company" → "school" (校级知识库 wording).
-- Renames the mirror/base/api-key columns and migrates stored enum values.
-- SQLite's ALTER TABLE RENAME COLUMN updates referencing indexes automatically.

ALTER TABLE users RENAME COLUMN company_id TO school_id;
ALTER TABLE users RENAME COLUMN company_name TO school_name;
ALTER TABLE knowledge_bases RENAME COLUMN company_id TO school_id;
ALTER TABLE mcp_api_keys RENAME COLUMN company_id TO school_id;

UPDATE users SET role = 'school_admin' WHERE role = 'company_admin';
UPDATE knowledge_bases SET scope = 'school' WHERE scope = 'company';
UPDATE knowledge_bases SET share_scope = 'school' WHERE share_scope = 'company';
UPDATE mcp_api_keys SET bound_type = 'school' WHERE bound_type = 'company';

UPDATE _schema_version SET version = 5;
