FROM python:3.12-alpine

RUN addgroup -g 10001 -S app \
    && adduser -u 10001 -S -G app -H -D app

WORKDIR /app
COPY server.py /app/server.py

USER 10001:10001
EXPOSE 8318

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8318/healthz', timeout=2).read()"]

CMD ["python3", "-u", "/app/server.py"]
