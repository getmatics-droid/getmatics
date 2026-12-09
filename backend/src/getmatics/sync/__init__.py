"""Sync engine: a job queue in Postgres, drained by a worker that pulls Google Ads
reports into our own tables.

- ``planner`` decides what to fetch (backfill, scheduled re-fetch for late conversions).
- ``worker`` claims jobs, calls Google, writes rows, updates coverage.
- ``reports`` defines each Google Ads report: GAQL, row mapping, target table.
- ``python -m getmatics.sync run|loop`` runs it (Cloud Run job or local service).
"""
