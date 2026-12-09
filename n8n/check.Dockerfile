# DD-009 (DEC-68 A): the check service n8n calls. The repo itself is mounted read-only at /app
# (n8n/docker-compose.yml), so the image holds only Python and the two libraries the pipeline imports.
FROM python:3.12-slim
RUN pip install --no-cache-dir "jsonschema>=4.22" "pydantic>=2.7" "python-dotenv>=1.0"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
CMD ["python", "-m", "dealdesk.pipeline", "--host", "0.0.0.0", "--port", "8765"]
