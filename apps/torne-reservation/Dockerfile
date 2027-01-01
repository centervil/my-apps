# Pinned by digest (security.md: image digest fixed). Update monthly with
# the base-image refresh procedure in DEPLOY.md.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app
COPY server.py relay.py ./
COPY public/ ./public/

RUN useradd --system --no-create-home torne \
    && mkdir -p /app/data \
    && chown -R torne:torne /app/data
USER torne

ENV PYTHONUNBUFFERED=1 BIND_HOST=0.0.0.0 PORT=8318
EXPOSE 8318
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8318/healthz', timeout=4)"
CMD ["python3", "server.py"]
