FROM python:3.11-slim

WORKDIR /app

COPY server.py ./
COPY public/ ./public/
RUN mkdir -p /app/data

ENV PYTHONUNBUFFERED=1

EXPOSE 8318

CMD ["python3", "server.py"]
