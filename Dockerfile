# Mera uygulama imajı. Aynı imaj web ve worker için kullanılır.
FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# PostgreSQL 16 istemcisi (yedek için sunucuyla aynı ana sürüm) ve FFmpeg
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl openssl ffmpeg \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 mera
WORKDIR /app
COPY requirements/base.txt requirements/base.txt
RUN pip install --require-hashes -r requirements/base.txt
COPY --chown=mera:mera manage.py pyproject.toml ./
COPY --chown=mera:mera config config
COPY --chown=mera:mera apps apps
COPY --chown=mera:mera templates templates
COPY --chown=mera:mera static static
COPY --chown=mera:mera ops/entrypoint.sh /entrypoint.sh
RUN mkdir -p /data/media /data/static /data/backups && chown -R mera:mera /data /app
ENV MEDIA_ROOT=/data/media STATIC_ROOT=/data/static BACKUP_DIR=/data/backups
USER mera
EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["web"]

# Test imajı: geliştirme bağımlılıkları ve Playwright tarayıcıları
FROM base AS dev
USER root
COPY requirements/dev.txt requirements/dev.txt
RUN pip install --require-hashes -r requirements/dev.txt && PLAYWRIGHT_BROWSERS_PATH=/ms-playwright playwright install --with-deps chromium webkit && chmod -R a+rX /ms-playwright
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY --chown=mera:mera tests tests
USER mera
