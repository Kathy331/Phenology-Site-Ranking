#!/bin/sh
set -eu
python -m app.prepare_data
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
