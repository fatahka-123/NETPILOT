FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home netpilot && mkdir -p /app/media /app/staticfiles && chown -R netpilot /app
USER netpilot
RUN DJANGO_SECRET_KEY=build-only-collectstatic-key-not-used-at-runtime-0000 python manage.py collectstatic --noinput
EXPOSE 8000
# ASGI (HTTP + WebSockets via Channels)
CMD ["sh", "-c", "python manage.py migrate --noinput && uvicorn config.asgi:application --host 0.0.0.0 --port 8000 --workers ${WEB_WORKERS:-3} --proxy-headers"]
