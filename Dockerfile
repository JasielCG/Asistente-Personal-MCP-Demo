FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/asistente

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system asistente \
    && useradd --system --gid asistente --no-create-home asistente

COPY --chown=asistente:asistente app ./app
COPY --chown=asistente:asistente alembic ./alembic
COPY --chown=asistente:asistente alembic.ini ./

USER asistente

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8000') + '/health', timeout=3).close()"]
CMD ["python", "-m", "app.serve"]
