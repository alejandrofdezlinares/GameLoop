#!/bin/sh
set -e

python manage.py migrate --noinput

# Datos de demostración (solo si la base de datos está vacía)
if [ "${SEED_DEMO:-1}" = "1" ]; then
    python manage.py seed
fi

# Superusuario opcional para /admin/ (DJANGO_SUPERUSER_USERNAME, _EMAIL y _PASSWORD)
if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ]; then
    python manage.py createsuperuser --noinput || true
fi

# 1 worker + hilos: SQLite escribe mejor así y el límite de intentos de login es coherente
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 1 --threads 8 --timeout 60
