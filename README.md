# HOMEFIX

HOMEFIX is a Django application for booking home services. Customers can browse the catalogue, manage appointments and save favourites. Administrators manage the catalogue and allocate workers from a shared pool; duration-based scheduling checks prevent overlapping assignments.

## Features

- Public catalogue with category navigation, live search and expandable service details.
- Customer registration, login, profile photos, favourites and recently viewed services.
- Booking creation, viewing, editing and deletion, with ownership checks and optional attachments.
- Administrator booking filters, worker assignment and status history. Worker records do not have logins.
- A custom HOMEFIX dashboard and a separate Django administration panel at `/admin/`.

## Stack

Python 3.14, Django 5.2, SQLite, Pillow, HTML, CSS and vanilla JavaScript. Production static assets use WhiteNoise; the documented Linux deployment uses Gunicorn.

## Local setup

From the repository root, create and activate a virtual environment, then install the pinned dependencies:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS/Linux, use `python3.14 -m venv .venv`, `source .venv/bin/activate` and `cp .env.example .env` instead. Generate your own key with `python -c "import secrets; print(secrets.token_urlsafe(64))"` and put it in `DJANGO_SECRET_KEY` in `.env`. Keep the local `DJANGO_DEBUG=True` and localhost settings for HTTP development. Never publish the `.env` file. If you already have a `.env`, edit it rather than overwriting it. Changing a key signs out existing sessions and invalidates previously signed cookies.

```text
cd djangosite
python manage.py migrate
python manage.py check
```

**For a fresh database only**, optionally load the public demo catalogue. Do not load the fixture into a database that already has catalogue records you want to preserve. No customer accounts, workers, bookings or sessions are included in the fixture.

```text
python manage.py loaddata initial_data
python manage.py seed_catalogue_images
python manage.py createsuperuser
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. On an existing installation, preserve its database and skip the catalogue fixture; use the existing administrator account. Run tests with `python manage.py test djangoapp` from `djangosite/`.

## Public catalogue photos and private uploads

Public service images in `djangosite/media/services/` are eligible for Git. The separate seed photos under `djangosite/djangoapp/fixtures/service_images/` are used by `seed_catalogue_images` when setting up a fresh media directory; the command does not overwrite existing files. All other live media, including profile photos and booking attachments, stays out of Git, as do SQLite databases, backups and local secrets. Keep private files out of the public catalogue directory.

Service pictures are public. Profile photos are only served to their signed-in owner, and booking documents use the existing authorized download endpoint. Do not configure a host or reverse proxy to serve the entire media directory publicly. Before publishing, confirm redistribution rights for the photos and other brand assets, review any embedded metadata in the live service images, and review any academic attribution already displayed on the site.

## Deployment checklist (Linux, HTTPS)

1. Use Python 3.14 and install `requirements.txt`. Set `DJANGO_SECRET_KEY` to a stable production secret, `DJANGO_DEBUG=False`, and `DJANGO_ALLOWED_HOSTS` to the exact public hostname(s), comma separated. Hostnames do not include schemes or paths. Use `DJANGO_CSRF_TRUSTED_ORIGINS` only for explicitly trusted cross-origin POSTs, with schemes (for example, `https://www.example.com`).
2. Use persistent storage for SQLite and uploads. Set `DJANGO_SQLITE_PATH` to an absolute file path and `DJANGO_MEDIA_ROOT` to an absolute directory path on that volume. Create the SQLite parent directory and give the app account appropriate write access. Keep SQLite on one application instance with local persistent storage; do not deploy it on an ephemeral filesystem or share it across replicas. Use a fresh public demo database instead of transferring local customer data.
3. Terminate TLS at the hosting proxy. Set `DJANGO_TRUST_PROXY_PROTO=True` **only** if the trusted proxy strips client-supplied `X-Forwarded-Proto` and sets it itself. Otherwise configure the upstream connection so Django can recognize HTTPS. Production enables HTTPS redirects and secure cookies. After verifying HTTPS, set `DJANGO_HSTS_SECONDS` (for example, `31536000`).
4. Run the release commands below. Run `loaddata initial_data` only on initial setup if you want the demo catalogue. `seed_catalogue_images` is safe to rerun.

```sh
cd djangosite
python manage.py migrate --noinput
python manage.py seed_catalogue_images
python manage.py collectstatic --noinput
python manage.py check --deploy
gunicorn djangosite.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 1
```

Use `/health` for an HTTPS readiness check. It returns `200` when the booking table is reachable and `503` when it is unavailable. Back up persistent data and review the host’s TLS and storage configuration before going live.
