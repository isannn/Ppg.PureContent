-- FR-010: read-only role for downstream consumers
-- (InterviewGrocker, CurriculumNova).
-- Apply once as superuser:
--   docker exec postgres-central-srv psql -U pgadmin -d db_purecontent -f readonly_role.sql
-- Connection string for consumers:
--   host=localhost port=5433 dbname=db_purecontent user=purecontent_ro password=CHANGEME

CREATE ROLE purecontent_ro LOGIN PASSWORD 'CHANGEME';
COMMENT ON ROLE purecontent_ro IS 'PureContent read-only consumer role (InterviewGrocker, CurriculumNova)';

GRANT CONNECT ON DATABASE db_purecontent TO purecontent_ro;
GRANT USAGE ON SCHEMA public TO purecontent_ro;
GRANT SELECT ON sources, items, chunks, media, summaries, runs TO purecontent_ro;

-- future tables created by owner `purecontent` stay readable
ALTER DEFAULT PRIVILEGES FOR ROLE purecontent IN SCHEMA public
    GRANT SELECT ON TABLES TO purecontent_ro;
