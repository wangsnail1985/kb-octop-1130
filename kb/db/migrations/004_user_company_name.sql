-- Schema v4: company display name on the identity mirror (company admins
-- carry no departments, so the name must live on the row itself).

ALTER TABLE users ADD COLUMN company_name TEXT NOT NULL DEFAULT '';

UPDATE _schema_version SET version = 4;
