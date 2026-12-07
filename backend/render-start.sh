#!/bin/sh
set -e

python manage.py migrate --noinput
python manage.py seed_initial_data
python manage.py run_interlock_ticker --interval-ms 200 &
exec gunicorn config.asgi:application -k uvicorn_worker.UvicornWorker --workers 2 --bind "0.0.0.0:${PORT:-8000}" --timeout 120
