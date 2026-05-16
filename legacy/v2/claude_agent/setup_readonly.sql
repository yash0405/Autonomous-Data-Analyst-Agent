-- Create a read-only DB role for the agent.
-- Run once:
--   docker exec -it ada_postgres psql -U ada -d ada_db -f /tmp/setup_readonly.sql
-- Then set PG_RO_PASSWORD in .env to the same password used here.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analyst_ro') THEN
        CREATE ROLE analyst_ro LOGIN PASSWORD 'analyst_ro_pw';
    END IF;
END $$;

-- Read-only access to the public schema (catalog + all current and future tables).
GRANT pg_read_all_data TO analyst_ro;
GRANT USAGE ON SCHEMA public TO analyst_ro;

-- Server-enforced safety: every transaction is read-only and any query that
-- runs longer than 5 seconds is killed automatically.
ALTER ROLE analyst_ro SET default_transaction_read_only = on;
ALTER ROLE analyst_ro SET statement_timeout = '5s';

\echo 'analyst_ro role ready. Set PG_RO_PASSWORD=analyst_ro_pw in .env to use it.'
