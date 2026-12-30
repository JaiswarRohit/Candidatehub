FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BEHIND_PROXY=true
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

RUN useradd --create-home appuser && mkdir -p data uploads && chown appuser data uploads
USER appuser

# One worker: login lockout counts live in memory. --proxy-headers lets the app see the visitor's https
# scheme (Google sign-in callback URL); the lockout IP comes from BEHIND_PROXY (see auth_routes._client_ip).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
