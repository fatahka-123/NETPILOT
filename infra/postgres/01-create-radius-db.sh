#!/bin/bash
# Creates the separate FreeRADIUS database + least-privilege users on first Postgres start.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
  CREATE USER radius WITH PASSWORD '${RADIUS_DB_PASSWORD}';
  CREATE DATABASE radius OWNER radius;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname radius -f /docker-entrypoint-initdb.d/radius-schema.sql.tpl
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname radius <<-SQL
  GRANT ALL ON ALL TABLES IN SCHEMA public TO radius;
  GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO radius;
SQL
