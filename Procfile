# Prepare the database, bootstrap admin, and static assets before accepting HTTP traffic.
web: python manage.py migrate --noinput && python manage.py ensure_superuser && python manage.py collectstatic --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2
