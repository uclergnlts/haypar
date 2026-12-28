#!/bin/sh
# web: migration + statik dosyalar + Gunicorn. worker: iş kuyruğu. Diğer her şey manage.py'a gider.
set -eu
case "${1:-web}" in
  web)
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput -v 0
    exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-3}" --timeout 120 --access-logfile - --access-logformat '%(t)s %(m)s %(U)s %(s)s %(L)ss'
    ;;
  worker)
    exec python manage.py worker
    ;;
  *)
    exec python manage.py "$@"
    ;;
esac
