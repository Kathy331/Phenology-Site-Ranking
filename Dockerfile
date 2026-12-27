FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

ENV SHOWCASE=1 \
    DATA_DIR=/data \
    PORT=8000 \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["sh", "scripts/start.sh"]
