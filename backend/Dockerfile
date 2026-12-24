FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --require-hashes -r requirements.txt

COPY src .
RUN python -m compileall -q . && useradd --uid 10001 --no-create-home app
USER app

EXPOSE 8000
# Only the web server can reach this port, so its forwarded addresses can be trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", \
     "--timeout-graceful-shutdown", "10", "--no-access-log", "--no-server-header"]
