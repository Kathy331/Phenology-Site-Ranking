FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

ARG DATA_ARCHIVE_URL=https://github.com/Kathy331/Phenology-Site-Ranking/releases/download/showcase-data/showcase-data.tar.gz
RUN mkdir -p /data \
    && curl -fsSL "$DATA_ARCHIVE_URL" -o /tmp/showcase-data.tar.gz \
    && tar -xzf /tmp/showcase-data.tar.gz -C /data \
    && rm /tmp/showcase-data.tar.gz \
    && test -f /data/golden/saved.json

ENV SHOWCASE=1 \
    DATA_DIR=/data \
    PORT=8000 \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["sh", "scripts/start.sh"]
