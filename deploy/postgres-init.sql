-- Local database only. Creates a NON-superuser owner, like Neon's role, so that
-- Row Level Security applies to the app exactly as it does in production.
CREATE ROLE getmatics LOGIN PASSWORD 'getmatics' NOSUPERUSER NOBYPASSRLS;
CREATE DATABASE getmatics OWNER getmatics;
CREATE DATABASE getmatics_test OWNER getmatics;
