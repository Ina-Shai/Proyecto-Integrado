#!/usr/bin/env bash
# Comandos de construcción para Render: instala dependencias, junta los archivos estáticos y aplica migraciones.
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
