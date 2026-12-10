# Setup

The DLCDB runs as a [container image](#container-podman), as a [pip
installation](#pip-installation) or [from a source checkout](#from-source).
Each way keeps all data in `data/` (of a pip installation: inside its instance
directory) and needs a second process next to the web server, the [task
runner](#task-runner).

## Container (podman)

```sh
         .--"--.
       / -     - \
      / (O)   (O) \
   ~~~| -=(,Y,)=- |
    .---. /`  \   |~~
 ~/  o  o \~~~~.----. ~~
  | =(X)= |~  / (O (O) \
   ~~~~~~~  ~| =(Y_)=-  |
  ~~~~    ~~~|   U      |~~
```

### Try it and develop

From a checkout, with rootless podman:

```bash
podman build \
    --build-arg REQUIREMENTS=dev \
    --tag dlcdb-dev \
    --file container/Containerfile .

# The anonymous volumes keep the image's frontend assets and handbook,
# which the mounted checkout would hide.
podman run \
    --name dlcdb-dev \
    --rm --tty --interactive \
    --publish 8000:8000 \
    --env DJANGO_DEBUG=true \
    --volume .:/app \
    --volume /app/dlcdb/static/dist \
    --volume /app/dlcdb/theme/static/theme/dist \
    --volume /app/dlcdb/inventory/static/inventory/dist \
    --volume /app/run/docs/html \
    dlcdb-dev dev

# In a second terminal: the task runner and a first user
podman run \
    --name dlcdb-dev-huey \
    --rm --detach \
    --volume .:/app \
    dlcdb-dev huey
podman exec -it dlcdb-dev python3 manage.py createsuperuser
```

Then open <http://127.0.0.1:8000>. The image carries the development
requirements (debug toolbar, django-extensions, pytest). The checkout is mounted
at `/app`: the development server reloads on every code change, the data lives
in the checkout's `data/`, and an `.env` there is read (`--env` wins). Rootless
podman maps the container's root to your user, so whatever the containers write
into the checkout stays yours.

* The task runner does not reload: `podman restart dlcdb-dev-huey` after changing
  a task; its log: `podman logs --follow dlcdb-dev-huey`.
* After changing SCSS, JavaScript or the requirements, build the image again.

The image builds the frontend assets, ships the compiled message catalog and
bundles the rendered handbook, so **running it needs neither npm nor gettext
nor Sphinx** — only a container runtime.

The same image serves production (see `container/Containerfile` and
`container/entrypoint.sh`). It understands three commands:

| Command | Does |
|---|---|
| `dev` | `migrate`, `collectstatic`, then Django's development server |
| `serve` | `migrate`, `collectstatic`, then gunicorn (the default `CMD`) |
| `huey` | the background task runner, nothing else; waits until `serve` or `dev` has applied all migrations |

Anything else is executed verbatim, e.g. `podman run --rm dlcdb python3 manage.py createsuperuser`.

### Production

Build the image without the development requirements, mount an `.env` and the
data directory, and run the task runner as a second container against the same
volume:

```bash
podman build \
    --tag dlcdb \
    --file container/Containerfile .

podman run \
    --name dlcdb \
    --detach \
    --publish 8000:8000 \
    --volume ./data:/app/data \
    --volume ./.env:/app/.env:ro \
    dlcdb serve

podman run \
    --name dlcdb-huey \
    --detach \
    --volume ./data:/app/data \
    --volume ./.env:/app/.env:ro \
    dlcdb huey
```

Without the second container, background tasks silently never run.
`INTERNAL_SERVER_PORT` (default 8000) and `GUNICORN_WORKERS` (default 3) are
honoured as environment variables.

Put a TLS-terminating reverse proxy in front of gunicorn; it is not meant to
face the internet directly.

For a rootless pod run by systemd, with backups and the Apache vhost, see
[depp](https://github.com/tombreit/depp): it deploys a container image with a
kube file.

### Update

Build the new image, then stop and remove the old task runner container before
starting the new `dlcdb serve` container, which runs the migrations. The new
task runner container can be started right away: it waits until all migrations
are applied.

```bash
podman rm --force dlcdb-huey dlcdb
podman run --name dlcdb ... dlcdb serve
podman run --name dlcdb-huey ... dlcdb huey
```

## Pip installation

Each [GitHub release](https://github.com/tombreit/django-dlcdb/releases)
carries a wheel. Like the container image it contains the frontend assets, the
compiled message catalog and the rendered handbook, so **installing it needs
neither npm nor gettext nor Sphinx**, only Python and what pip needs to build
`python-ldap` (the LDAP login): `libldap-dev libsasl2-dev python3-dev gcc`.
The static files come collected, so there is no `collectstatic` step either.

A pip installation keeps its `.env` and `data/` (database, media files) in one
directory, the instance directory. The management command `dlcdb_init` writes a
`manage.py` and a `wsgi.py` there, which run DLCDB for that directory: from then
on you work with `./manage.py` as in any Django project.

### Try a release

In a throwaway podman container, with the wheel of a [GitHub
release](https://github.com/tombreit/django-dlcdb/releases):

```bash
podman run --rm -it --publish 8000:8000 --env DEBIAN_FRONTEND=noninteractive \
    docker.io/library/debian:trixie-slim bash
```

In the container:

```bash
apt-get update && apt-get install -y --no-install-recommends python3 python3-venv \
    libldap-dev libsasl2-dev python3-dev gcc
mkdir /srv/dlcdb && cd /srv/dlcdb
python3 -m venv venv
venv/bin/pip install "dlcdb @ https://github.com/tombreit/django-dlcdb/releases/download/vX.Y.Z/dlcdb-X.Y.Z-py3-none-any.whl"
venv/bin/python -m dlcdb dlcdb_init
./manage.py migrate
./manage.py createsuperuser
./manage.py runserver 0.0.0.0:8000
```

Then open <http://127.0.0.1:8000>; the generated `.env` allows `127.0.0.1`,
not `localhost`. `--rm` discards the container and its data on exit.

### Install

The instance directory must be empty: a new directory, owned by the user that
runs DLCDB (the web server's daemon process, the task runner), without a clone
of the repository, another venv or other files. Run the commands as that user:
`.env` is readable only by its owner.

```bash
cd /srv/dlcdb
python3 -m venv venv
venv/bin/pip install "dlcdb @ https://github.com/tombreit/django-dlcdb/releases/download/vX.Y.Z/dlcdb-X.Y.Z-py3-none-any.whl"
venv/bin/python -m dlcdb dlcdb_init  # writes .env (with a fresh secret key), manage.py, wsgi.py, README.md
# edit .env
./manage.py migrate
./manage.py createsuperuser
```

Then log in as that superuser and follow [Erste Schritte](../guides/erste_schritte.md): tenants, groups and users are set up in DLCDB itself.

### Production

**Task runner:** the [task runner unit](#task-runner-unit) of the source
installation, with `ExecStart=/srv/dlcdb/manage.py run_huey`.

**Apache and mod_wsgi:** the [Apache configuration](#apache-and-mod_wsgi) of the
source installation, with `/srv/dlcdb/wsgi.py` (written by `dlcdb_init`) as
`WSGIScriptAlias` and in `<Directory /srv/dlcdb>`, and
`python-home=/srv/dlcdb/venv` without `python-path`.

### Update

```bash
cd /srv/dlcdb
venv/bin/pip install "dlcdb @ https://github.com/tombreit/django-dlcdb/releases/download/vX.Y.Z/dlcdb-X.Y.Z-py3-none-any.whl"
./manage.py dlcdb_init  # adds files that are new in this release
# The task runner writes to the database every minute; stop it while the
# migrations run, so they don't compete for the write lock.
systemctl --user stop dlcdb_huey.service
./manage.py migrate --noinput
systemctl --user start dlcdb_huey.service
touch wsgi.py
```

## From source

### Prerequisites

- (assuming) Debian 13
- Python >= 3.12 (see `pyproject.toml`)
- Django 6.x (installed via the requirements files)
- npm
- libldap-dev libsasl2-dev python3-dev gcc, to build python-ldap

### Development setup

**Python**

*Assuming local development environment in a virtual python environment*

```bash
git clone https://github.com/tombreit/django-dlcdb.git
cd django-dlcdb
python3 -m venv .venv  # Create a virtual environment
source .venv/bin/activate  # Activate the virtual environment
pip install --upgrade pip setuptools wheel  # Update virtual environment
pip install -r requirements/dev.txt  # Install development requirements
```

**Build frontend assets**

```bash
npm install
npm run build
```

**Set environment for project**

```bash
./manage.py dlcdb_init  # writes .env with a fresh secret key
# edit .env, for development set DJANGO_DEBUG=true
```

LDAP and the mail server are set up in DLCDB itself, not in `.env`: see [LDAP](#ldap)
and [Mail server](#mail-server).

**Run this project**

```bash
./manage.py migrate
./manage.py createsuperuser
./manage.py runserver
# or, runserver+https (dev requirements only, django-extensions):
./manage.py runserver_plus --cert /tmp/cert
```

The superuser is the only account after a fresh install. Continue with
[Erste Schritte](../guides/erste_schritte.md). Dependencies, lock files and
releases are described in [Development](development.md).

### Production

:::{warning}
Be sure to use the production requirements file, `requirements/prod.txt`.
:::

#### Task runner unit

Add a systemd user service unit for the [task runner](#task-runner) (modify paths etc.):

```ini
# /etc/systemd/user/dlcdb_huey.service

[Unit]
Description=DLCDB huey workers

[Service]
WorkingDirectory=/home/USERNAME/dlcdb
ExecStart=/path/to/venv/bin/python3 /path/to/manage.py run_huey

[Install]
WantedBy=default.target
```

Enable the task runner as a systemd service unit for a given system user:

```bash
sudo loginctl enable-linger USERNAME
sudo systemctl daemon-reload
sudo loginctl user-status USERNAME
# *login via USERNAME*
export XDG_RUNTIME_DIR="/run/user/$UID"
export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
systemctl --user daemon-reload
systemctl --user enable dlcdb_huey.service
systemctl --user restart dlcdb_huey.service
systemctl --user status dlcdb_huey.service
```

#### Deployment steps

```bash
npm install
npm run build
source /path/to/dlcdb/venv/bin/activate
pip install --upgrade pip setuptools wheel
pip install -r requirements/prod.txt
python manage.py collectstatic --noinput
# The task runner writes to the database every minute; stop it while the
# migrations run, so they don't compete for the write lock.
systemctl --user stop dlcdb_huey.service
python manage.py migrate --noinput
systemctl --user start dlcdb_huey.service
touch dlcdb/wsgi.py
make docs
```

#### Apache and mod_wsgi

```apacheconf
<VirtualHost *:443>
    ServerName dlcdb.fqdn

    <Directory /path/to/dlcdb>
        <Files wsgi.py>
            Require all granted
        </Files>
    </Directory>

    WSGIPassAuthorization On
    WSGIScriptAlias / /path/to/dlcdb/wsgi.py process-group=dlcdb
    WSGIDaemonProcess dlcdb \
        user=dlcdb \
        group=dlcdb \
        python-path=/path/to/dlcdb \
        python-home=/path/to/venv \
        lang=en_US.UTF-8 \
        locale=en_US.UTF-8
</VirtualHost>
```

Django serves the uploaded files under `/media/` itself, behind the login; only
the regulation files linked from the lent sheet are public. Do not let Apache
serve the data directory: an `Alias /media` would bypass the login.

## Operations

### Task runner

Background work runs in [huey](https://github.com/coleifer/huey): notifications,
the HR sync and the nightly database snapshot for [backups](#backup). In a
container it is the `dlcdb huey` container, from source the systemd unit above.
Its queue lives in `data/db/huey_task_queue.sqlite3` and holds only transient
data (tasks waiting to run and locks; results are not stored), so the file stays
at a few MB.

A lock keeps a periodic task, such as the HR sync, from running twice at once. A
run that is interrupted (a hard stop, a crash) leaves its lock behind, and the
lock never expires. So the task runner clears all locks when it starts
(`HUEY["consumer"]["flush_locks"]` in the settings); otherwise such a lock would
skip its task for good. This is also why only one task runner may run per
instance.

### Mail server

A superuser sets the SMTP server on *Settings › Email*: host, port, STARTTLS or
SSL/TLS, and a username and password if the server wants a login. A change
applies to the next mail, without a restart. *Send a test mail to me* sends
Django's test mail through the saved server to the superuser's address. Until
the page is saved, mail goes to `localhost:25`, Django's default. With
`DJANGO_DEBUG=true`, mails are only printed to the console, whatever the page
says.

The sender (`DEFAULT_FROM_EMAIL`), the subject prefix of the error mails
(`EMAIL_SUBJECT_PREFIX`) and `ADMINS` stay in `.env`.

* A copy of the production database carries the mail server: on a test
  instance without `DJANGO_DEBUG=true`, change the host, or it mails real
  people.
* Links in mails, the password reset link among them, use the domain of the
  *Web address* card on *Settings › Organization*: a superuser sets it to the
  instance's host name, and a hint says so while it is `example.com`. After a
  change, restart DLCDB and its task runner: Django keeps the old domain in
  each running process. The links start with `https://`, also with
  `DJANGO_DEBUG=true`; only the reset link takes the scheme of the request
  that asked for it.

### Error mails

With `DJANGO_DEBUG=false`, Django mails unhandled errors through the
[mail server](#mail-server) to the `ADMINS` in `.env`: comma-separated, each an
address or `Name <address>`, no commas in names. *Settings › Email* lists them.

* `./manage.py sendtestemail --admins` checks the mail server and the addresses.
* `/_500/`, opened as a superuser, raises a test error and checks the whole way
  from the error to the mail.

While the mail server, or the database that holds its settings, is unreachable,
the error mail fails, and with it the request that logged the error (500):
Django's default since 6.1.

### LDAP

A superuser sets up the login through LDAP on *Settings › LDAP*; nothing about
it is in `.env`, and a change applies at the next login, without a restart.
The page's *Test* checks the values in the form before they are saved: the
bind, the group search and, given a user, what their login would get. Which
LDAP groups DLCDB mirrors is ticked on *Settings › Groups and permissions ›
LDAP groups*; what the groups do is described in
[Berechtigungen › LDAP](../guides/berechtigungen.md#ldap).

* *Directory type*: Active Directory, or OpenLDAP for OpenLDAP-based directories
  such as Univention Corporate Server. On a Univention server that runs Samba
  AD, ports 389/636 belong to Samba, which answers like Active Directory;
  Univention's OpenLDAP listens on 7389/7636, the ports Univention recommends for
  integrations.
* *Groups DN* and *Group filter* say where the groups are: for Active Directory
  usually the users DN and `(objectClass=group)`, for Univention
  `cn=groups,<LDAP base>` and `(objectClass=posixGroup)`. A narrow filter, such
  as `(&(objectClass=group)(cn=dlcdb-*))`, keeps the LDAP groups list short:
  Active Directory returns at most 1000 groups to it.

Local accounts are checked first, so a broken LDAP setup locks no superuser
out: `./manage.py changepassword <email>` gives an account a local password
(`./manage.py createsuperuser` a new account), which logs in past LDAP. Its
first login through LDAP removes that password again.

### Secret key

`SECRET_KEY` in `.env` also encrypts the secrets DLCDB stores: the HR API token,
the LDAP bind password and the mail server's password. To change the key, put
the old one into `SECRET_KEY_FALLBACKS` (comma-separated, if several) and keep
it there until *Settings › HR API sync configuration*, *Settings › LDAP* and
*Settings › Email* have each been saved once, which encrypts the secrets with
the new key. Without the old key, and in a database copied to an instance with
another key, the secrets count as not set (the journal warns): the HR sync, the
LDAP logins and mail through a server that wants a login fail until they are
entered again.

### SQLite

The settings tune SQLite for several writers on one file (web server, task
runner, `migrate` during a deploy), see `DATABASES` in `dlcdb/settings/base.py`:

* [Write Ahead Logging (WAL)](https://www.sqlite.org/wal.html), switched on at the
  first connect: readers keep working while a writer holds the lock.
* `transaction_mode=IMMEDIATE` and a 20 s busy timeout: a writer waits for the
  lock instead of failing with "database is locked".
* Larger caches, memory-mapped reads and a capped WAL file.

WAL adds the files `db.sqlite3-wal` and `db.sqlite3-shm` next to the database.
All processes must run on the same host, with the database on a local disk (no
network filesystem).

### Backup

Die DLCDB nutzt als Datenbank SQLite. Sämtliche Betriebsdaten der DLCDB inkl. der Datenbankdatei sind im Verzeichnis `data/` gespeichert. Für ein vollständiges Backup sind das Verzeichnis `data/` sowie - falls vorhanden - die Datei `.env` zu sichern.

Die Datenbank läuft im WAL-Modus: Zuletzt gespeicherte Änderungen stehen zunächst in `db.sqlite3-wal`. Eine einfache Kopie von `db.sqlite3` im laufenden Betrieb kann sie verpassen oder inkonsistent sein.

Deshalb schreibt der Task Runner jede Nacht um 00:30 UTC einen Snapshot der Datenbank: `data/db/db.sqlite3.snapshot`. Er ist vollständig, konsistent und kompakt (`VACUUM INTO`, ohne die freien Seiten der laufenden Datenbank), eine einzelne Datei, und kann jederzeit kopiert werden, denn er wird erst fertig geschrieben und dann ausgetauscht. Ein Backup-Skript sichert also diese Datei und lässt die laufende Datenbank (`db.sqlite3`, `db.sqlite3-wal`, `db.sqlite3-shm`) aus, ebenso die Warteschlange des Task Runners (`huey_task_queue.sqlite3` samt `-wal`/`-shm`), die nur kurzlebige Daten enthält. Ohne laufenden Task Runner entsteht kein neuer Snapshot; das Backup-Skript sollte deshalb das Alter der Datei prüfen. Der Snapshot entsteht nur, wenn die DLCDB mit einer SQLite-Datei läuft. Komprimieren übernimmt das Backup-Skript: Mit `zstd` oder `gzip` schrumpft der Snapshot auf etwa ein Zehntel. Backup-Werkzeuge mit Deduplizierung (z. B. borg, restic) komprimieren selbst und sollten den unkomprimierten Snapshot bekommen.

Für einen aktuelleren Stand als den nächtlichen Snapshot sichert `sqlite3` die Datenbank auch im laufenden Betrieb in eine einzelne Datei:

```bash
sqlite3 data/db/db.sqlite3 ".backup 'data/db/db.sqlite3.backup-$(date +%Y%m%d-%H%M%S)'"
```

Wiederherstellen: DLCDB stoppen (Webserver und Task Runner), den Snapshot nach `data/db/db.sqlite3` kopieren, `db.sqlite3-wal` und `db.sqlite3-shm` löschen, DLCDB starten.

### Documentation

Build (this) Documentation:

```bash
make docs
```

The built documentation lands in `run/docs` and is served by the
application itself at `/docs/` (via WhiteNoise, see
`MoreWhiteNoiseMiddleware`) — that is why `make docs` is part of the
deployment steps above. A pip installation gets them with the wheel.
Every push to `main` on GitHub also publishes them at
<https://tombreit.github.io/django-dlcdb/> (`.github/workflows/docs.yml`).

### Localization

Source strings are English and wrapped in `gettext_lazy`; German is supplied
by the catalog in `dlcdb/locale/de/`. There is deliberately **no `en`
catalog** — an empty `msgstr` falls back to the msgid, and the msgids already
are the English source.

Extract and compile with:

```bash
make messages
poedit dlcdb/locale/de/LC_MESSAGES/django.po
make compilemessages
```

Both targets skip `.venv/`, `run/` and `node_modules/`. Running the bare
`manage.py` commands from the repository root would scan them too, and a build
left in `run/release/` by `make wheel` carries a second copy of the package and a
whole site-packages: hundreds of Django's own strings would land in the catalog.

The compiled catalog `dlcdb/locale/de/LC_MESSAGES/django.mo` is **committed**.
gettext reads only the `.mo`, never the `.po`, so shipping it means a
deployment needs neither `compilemessages` nor gettext on the target machine —
which is why that step is absent from the deployment steps above.
