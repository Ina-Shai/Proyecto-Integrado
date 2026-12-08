#!/bin/sh
# Aplica las migraciones pendientes y levanta el servidor.
set -e
python manage.py migrate --noinput
exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2
