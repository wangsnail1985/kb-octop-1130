-- Schema v3: personal-base sharing audience (design: 本部门/所有人/管理层/普通员工).
-- '' = owner-only; shared=1 rows keep working via the company-admin compat branch.

ALTER TABLE knowledge_bases ADD COLUMN share_scope TEXT NOT NULL DEFAULT '';

UPDATE _schema_version SET version = 3;
