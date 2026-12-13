FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN python manage.py collectstatic --noinput \
    && useradd --system --uid 1000 app \
    && mkdir /data && chown app /data

USER app
VOLUME /data
EXPOSE 8000

# `sh entrypoint.sh` (y no ./entrypoint.sh) evita problemas de permisos/CRLF en Windows
CMD ["sh", "entrypoint.sh"]
