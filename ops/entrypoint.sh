#!/bin/sh
# all: web ve worker tek kapta (kalıcı disk tek servise bağlanan sunucular ve deneme ortamı için).
# web: migration + statik dosyalar + Gunicorn. worker: iş kuyruğu. Diğer her şey manage.py'a gider.
set -eu
# Render adresi kendisi verir; elle yazılan ayar önceliklidir.
if [ -n "${RENDER_EXTERNAL_URL:-}" ]; then
  export PUBLIC_ORIGIN="${PUBLIC_ORIGIN:-$RENDER_EXTERNAL_URL}" ALLOWED_HOSTS="${ALLOWED_HOSTS:-$RENDER_EXTERNAL_HOSTNAME}"
fi
case "${1:-web}" in
  web|all)
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput -v 0
    if [ "${1:-web}" = all ]; then
      if [ "${DEMO_ENABLED:-0}" = 1 ]; then python manage.py demo; fi
      (while :; do python manage.py worker || true; sleep 5; done) &
    fi
    exec gunicorn config.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers "${WEB_WORKERS:-3}" --timeout 120 --access-logfile - --access-logformat '%(t)s %(m)s %(U)s %(s)s %(L)ss'
    ;;
  worker)
    exec python manage.py worker
    ;;
  *)
    exec python manage.py "$@"
    ;;
esac
