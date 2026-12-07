# Superset with the Postgres driver. The official image is "lean" (no database drivers),
# so add psycopg2 into its virtualenv, as the Superset Docker docs describe.
ARG SUPERSET_VERSION=6.1.0
FROM apache/superset:${SUPERSET_VERSION}
USER root
RUN . /app/.venv/bin/activate && \
    (uv pip install --no-cache psycopg2-binary || \
     (python -m ensurepip && python -m pip install --no-cache-dir psycopg2-binary))
USER superset
