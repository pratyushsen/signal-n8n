FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/signal
RUN pip install --no-cache-dir lxml==6.1.1 pypdfium2==5.13.0
COPY app/ ./
RUN useradd -u 10001 -m signal && mkdir /data && chown -R signal:signal /opt/signal /data
USER signal
ENV BIND=0.0.0.0 HISTORY=/data/history N8N_WEBHOOK=http://n8n:5678/webhook/signal
CMD ["python","-u","server.py"]
