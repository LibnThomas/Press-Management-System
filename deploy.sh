#!/usr/bin/env bash
# =====================================================================================================
#  Press Management System - set up (or update) this computer in one go
#
#    git clone <repo> pressmanagementsystem && cd pressmanagementsystem && ./deploy.sh
#
#  macOS and Linux: in a terminal.  Windows: in "Git Bash" (it comes with Git for Windows).
#
#  1. finds Python 3.10+                     5. creates the PostgreSQL database if it is missing
#  2. makes the virtual environment          6. migrate (tables, starting values, the master login)
#  3. installs requirements.txt              7. collectstatic
#  4. writes .env if there is none           8. an Admin login (asked once), then checks
#     (asks a few questions; an existing .env is never changed)
#
#  Run it again after every `git pull`: it only does what is needed (new packages, new migrations ...).
#
#  Options:
#    --venv DIR   use / create the virtual environment in DIR (default: .venv in the project, or the one
#                 you used last time, or the one that is active now). Remembered in .deploy.local
#    --prod       the live system: DEBUG off, its web address, gunicorn (Windows: waitress)
#                 (asked when .env is written)
#    --run        start the app at the end (runserver; gunicorn / waitress with --prod)
#    --yes        don't ask anything: defaults and environment variables only (e.g. for a script)
#    -h, --help   this text
#  Environment variables used when .env is written without questions: DB_ENGINE (postgres / sqlite),
#  DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT, PRESS_DOMAIN, MASTER_USERNAME, MASTER_PASSWORD,
#  SUBSCRIPTION_EXPIRES, RENEWAL_SECRET
# =====================================================================================================
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

# ---------------------------------------------------------------------------------------------- options
VENV_ARG="" PROD=0 RUN=0 YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --venv) VENV_ARG="${2:?--venv needs a folder}"; shift 2 ;;
    --venv=*) VENV_ARG="${1#*=}"; shift ;;
    --prod) PROD=1; shift ;;
    --run) RUN=1; shift ;;
    --yes|-y) YES=1; shift ;;
    -h|--help) sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (see ./deploy.sh --help)"; exit 2 ;;
  esac
done
[ -t 0 ] || YES=1   # no keyboard (cron, CI): no questions
case "$(uname -s 2>/dev/null)" in MINGW*|MSYS*|CYGWIN*) WIN=1 ;; *) WIN=0 ;; esac

if [ -t 1 ]; then B=$'\033[1m' G=$'\033[32m' Y=$'\033[33m' R=$'\033[31m' N=$'\033[0m'; else B="" G="" Y="" R="" N=""; fi
step() { printf "\n${B}==> %s${N}\n" "$*"; }
ok()   { printf "${G}  ✓ %s${N}\n" "$*"; }
warn() { printf "${Y}  ! %s${N}\n" "$*"; }
die()  { printf "${R}  ✗ %s${N}\n" "$*" >&2; exit 1; }
ask() {  # ask "Question" default  -> answer (the default with --yes)
  local reply
  if [ "$YES" = 1 ]; then printf '%s' "$2"; return; fi
  read -r -p "  $1 [$2]: " reply </dev/tty || true
  printf '%s' "${reply:-$2}"
}
ask_secret() {  # hidden typing
  local reply
  if [ "$YES" = 1 ]; then printf '%s' "$2"; return; fi
  read -r -s -p "  $1${2:+ [keep default]}: " reply </dev/tty || true
  echo >/dev/tty
  printf '%s' "${reply:-$2}"
}
yes_no() {  # yes_no "Question" y|n
  local a
  a="$(ask "$1 (y/n)" "$2")"
  case "$a" in y|Y|yes|Yes|YES) return 0 ;; *) return 1 ;; esac
}
unix_path() {  # Windows paths (C:\...) as Git Bash understands them
  if [ "$WIN" = 1 ] && command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s' "$1"; fi
}

# ---------------------------------------------------------------------------------------------- 1. Python
step "Python"
PY=""
for cand in "${PYTHON:-}" python3.13 python3.12 python3.11 python3.10 python3 python "py -3"; do
  [ -n "$cand" ] || continue
  command -v "${cand%% *}" >/dev/null 2>&1 || continue
  # shellcheck disable=SC2086  # "py -3" is a command and its argument
  exe="$($cand -c 'import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(1)' 2>/dev/null | tr -d '\r')" || continue
  if [ -n "$exe" ]; then PY="$(unix_path "$exe")"; break; fi
done
[ -n "$PY" ] || die "Python 3.10 or newer is needed. macOS: brew install python@3.13 · Ubuntu: sudo apt install python3.12 python3.12-venv · Windows: python.org (tick \"Add to PATH\")"
ok "$("$PY" --version 2>&1) ($PY)"

# ---------------------------------------------------------------------------------------------- 2. virtual env
step "Virtual environment"
venv_python() {  # the venv's python: bin/python (macOS, Linux) or Scripts/python.exe (Windows)
  if [ -x "$1/Scripts/python.exe" ]; then printf '%s' "$1/Scripts/python.exe"; else printf '%s' "$1/bin/python"; fi
}
LAST=""
[ -f .deploy.local ] && LAST="$(sed -n 's/^VENV=//p' .deploy.local | head -1)"
VENV="${VENV_ARG:-${PRESS_VENV:-${LAST:-${VIRTUAL_ENV:-$ROOT/.venv}}}}"
VENV="$(unix_path "$VENV")"
case "$VENV" in "~"*) VENV="$HOME${VENV#\~}" ;; esac
case "$VENV" in /*) ;; *) VENV="$ROOT/$VENV" ;; esac
VPY="$(venv_python "$VENV")"
if [ -x "$VPY" ] && "$VPY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  ok "using $VENV"
else
  if [ -e "$VENV" ]; then
    warn "$VENV doesn't work here (made on another computer or an old Python): making it again"
    rm -rf "$VENV"
  fi
  "$PY" -m venv "$VENV" || die "Could not make the virtual environment (Ubuntu: sudo apt install python3-venv)"
  VPY="$(venv_python "$VENV")"
  ok "made $VENV"
fi
printf 'VENV=%s\n' "$VENV" > .deploy.local
VBIN="$(dirname "$VPY")"

# ---------------------------------------------------------------------------------------------- 3. packages
step "Packages (requirements.txt)"
"$VPY" -m pip install --quiet --disable-pip-version-check --upgrade pip wheel
"$VPY" -m pip install --quiet --disable-pip-version-check -r requirements.txt
ok "installed"

# ---------------------------------------------------------------------------------------------- 4. .env
step "Settings (.env)"
if [ -f .env ]; then
  ok ".env is there - not changed"
else
  echo "  No .env yet: a few questions (Enter keeps the value in [brackets])."
  if [ "$PROD" = 0 ] && [ "$YES" = 0 ] && yes_no "Is this the live system people will use (over the internet or the office network)?" n; then PROD=1; fi
  ENGINE="$(ask "Database: postgres or sqlite (sqlite = quick try only, no PostgreSQL needed)" "${DB_ENGINE:-postgres}")"
  case "$ENGINE" in sqlite|SQLite|SQLITE) ENGINE=sqlite ;; *) ENGINE=postgres ;; esac
  if [ "$ENGINE" = postgres ]; then
    E_DB_NAME="$(ask "Database name" "${DB_NAME:-press_db}")"
    E_DB_USER="$(ask "Database user" "${DB_USER:-postgres}")"
    E_DB_PASSWORD="$(ask_secret "Database password" "${DB_PASSWORD:-postgres}")"
    E_DB_HOST="$(ask "Database server" "${DB_HOST:-localhost}")"
    E_DB_PORT="$(ask "Database port" "${DB_PORT:-5432}")"
  fi
  E_HOSTS="localhost,127.0.0.1" E_ORIGINS="" E_DEBUG=true E_COOKIES=""
  if [ "$PROD" = 1 ]; then
    E_DEBUG=false
    DOMAIN="$(ask "Web address people will open (e.g. press.mentorssofttech.win; empty = only http://localhost on this computer)" "${PRESS_DOMAIN:-}")"
    DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN%%/*}"
    if [ -n "$DOMAIN" ]; then
      E_HOSTS="$DOMAIN,localhost,127.0.0.1"; E_ORIGINS="https://$DOMAIN"
    else
      E_COOKIES=false   # plain http on this computer: logins must work without https
    fi
  fi
  E_MASTER_USER="$(ask "Master login user name" "${MASTER_USERNAME:-master}")"
  E_MASTER="$(ask_secret "Master login password (empty = a random one is shown once)" "${MASTER_PASSWORD:-}")"
  E_EXPIRES="$(ask "First subscription date, YYYY-MM-DD (empty = set it later in the app)" "${SUBSCRIPTION_EXPIRES:-}")"
  E_RENEWAL="$(ask_secret "Renewal secret (the SAME as on your own system; empty = set it later)" "${RENEWAL_SECRET:-}")"
  E_SECRET="$("$VPY" -c 'import secrets; print(secrets.token_urlsafe(50))' | tr -d '\r')"

  # .env from .env.example: the values above filled in, every key once, the comments kept
  ENGINE="$ENGINE" E_DB_NAME="${E_DB_NAME:-}" E_DB_USER="${E_DB_USER:-}" E_DB_PASSWORD="${E_DB_PASSWORD:-}" \
  E_DB_HOST="${E_DB_HOST:-}" E_DB_PORT="${E_DB_PORT:-}" E_HOSTS="$E_HOSTS" E_ORIGINS="$E_ORIGINS" E_DEBUG="$E_DEBUG" \
  E_COOKIES="$E_COOKIES" E_MASTER_USER="$E_MASTER_USER" E_MASTER="$E_MASTER" E_EXPIRES="$E_EXPIRES" \
  E_RENEWAL="$E_RENEWAL" E_SECRET="$E_SECRET" "$VPY" - <<'PY'
import os, re
from pathlib import Path

e = os.environ
values = {
    "DJANGO_SECRET_KEY": e["E_SECRET"],
    "DJANGO_DEBUG": e["E_DEBUG"],
    "DJANGO_ALLOWED_HOSTS": e["E_HOSTS"],
    "MASTER_USERNAME": e["E_MASTER_USER"],
    "MASTER_PASSWORD": e["E_MASTER"],
    "SUBSCRIPTION_EXPIRES": e["E_EXPIRES"],
    "RENEWAL_SECRET": e["E_RENEWAL"],
}
if e["E_ORIGINS"]:
    values["DJANGO_CSRF_TRUSTED_ORIGINS"] = e["E_ORIGINS"]
if e["E_COOKIES"]:
    values.update(SESSION_COOKIE_SECURE=e["E_COOKIES"], CSRF_COOKIE_SECURE=e["E_COOKIES"])
if e["ENGINE"] == "sqlite":
    values["DB_ENGINE"] = "sqlite"
else:
    values.update(DB_NAME=e["E_DB_NAME"], DB_USER=e["E_DB_USER"], DB_PASSWORD=e["E_DB_PASSWORD"],
                  DB_HOST=e["E_DB_HOST"], DB_PORT=e["E_DB_PORT"])
template = Path(".env.example").read_text(encoding="utf-8") if Path(".env.example").exists() else ""
out, seen = ["# Made by deploy.sh - change the values here (deploy.sh never changes an existing .env)"], set()
for line in template.splitlines():
    m = re.match(r"^\s*#?\s*([A-Z][A-Z0-9_]*)=(.*)$", line)
    if not m or (line.lstrip().startswith("#") and m.group(1) not in values):
        if not line.startswith("# Copy this file"):
            out.append(line)
        continue
    key = m.group(1)
    if key in seen:          # a key twice in the template: only the first
        continue
    seen.add(key)
    out.append(f"{key}={values[key]}" if key in values else line)
for key, value in values.items():  # keys the template doesn't have
    if key not in seen:
        out.append(f"{key}={value}")
Path(".env").write_text("\n".join(out) + "\n", encoding="utf-8")
PY
  chmod 600 .env 2>/dev/null || true
  ok ".env written (only you can read it)"
  [ -n "$E_RENEWAL" ] || warn "RENEWAL_SECRET is empty: renewal codes won't work until you add it to .env"
fi

# ---------------------------------------------------------------------------------------------- 5. database
step "Database"
"$VPY" - <<'PY' || exit 1
import os, sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
from django.conf import settings  # noqa: E402

db = settings.DATABASES["default"]
if db["ENGINE"].endswith("sqlite3"):
    print(f"  ✓ SQLite: {db['NAME']} (for trying out only - use PostgreSQL for real work)")
    sys.exit(0)
import psycopg  # noqa: E402

args = {k.lower(): db.get(k) for k in ("USER", "PASSWORD", "HOST", "PORT")}
args = {k: v for k, v in args.items() if v}
try:
    psycopg.connect(dbname=db["NAME"], connect_timeout=8, **args).close()
    print(f"  ✓ PostgreSQL database {db['NAME']} on {db.get('HOST') or 'localhost'}")
    sys.exit(0)
except psycopg.OperationalError as exc:
    problem = str(exc)
if "does not exist" not in problem or f'"{db["NAME"]}"' not in problem:
    print(f"  ✗ Can't connect to PostgreSQL: {problem.strip().splitlines()[-1]}")
    print("    Is PostgreSQL running (macOS: brew services start postgresql@16 · Ubuntu: sudo systemctl start")
    print("    postgresql · Windows: Services > postgresql)? Are DB_USER / DB_PASSWORD in .env right?")
    print("    To make a user (in psql):  CREATE USER press_user WITH PASSWORD 'strong-password' CREATEDB;")
    sys.exit(1)
try:  # the database itself is missing: make it (the user needs CREATEDB)
    with psycopg.connect(dbname="postgres", connect_timeout=8, autocommit=True, **args) as conn:
        conn.execute(f'CREATE DATABASE "{db["NAME"]}"')
    print(f"  ✓ PostgreSQL database {db['NAME']} created")
except psycopg.Error as exc:
    print(f"  ✗ The database {db['NAME']} doesn't exist and couldn't be made: {str(exc).strip().splitlines()[-1]}")
    print(f"    Make it in psql:  CREATE DATABASE {db['NAME']} OWNER {db.get('USER')};")
    sys.exit(1)
PY

# ---------------------------------------------------------------------------------------------- 6-7. Django
step "Migrate (tables, starting values, master login)"
"$VPY" manage.py migrate --noinput
step "Static files (collectstatic)"
"$VPY" manage.py collectstatic --noinput -v 0
ok "staticfiles/ ready"

# ---------------------------------------------------------------------------------------------- 8. login + checks
step "Logins"
ADMINS="$("$VPY" manage.py shell -c "from accounts.models import Employee; print(Employee.objects.filter(department='Admin').count())" 2>/dev/null | tail -1 | tr -d '\r')"
if [ "${ADMINS:-0}" = "0" ]; then
  if [ "$YES" = 0 ] && yes_no "No Admin login yet. Make one now?" y; then
    A_USER="$(ask "Admin user name" admin)"
    A_NAME="$(ask "Admin's name" Administrator)"
    "$VPY" manage.py create_admin --username "$A_USER" --name "$A_NAME"   # asks for the password
  else
    warn "no Admin login yet: make one with  $VPY manage.py create_admin --username admin"
  fi
else
  ok "$ADMINS Admin login(s)"
fi
ok "master login: see MASTER_USERNAME in .env (a random password, if any, was shown once by migrate above)"

step "Checks"
"$VPY" manage.py check
PG_DUMP="$("$VPY" manage.py shell -c "from core.backups import find_tools; t = find_tools()['tools']; print(t['pg_dump'] if t else '')" 2>/dev/null | tail -1 | tr -d '\r')"
if ! grep -qs '^DB_ENGINE=sqlite' .env; then
  if [ -n "$PG_DUMP" ]; then ok "backups: pg_dump found ($PG_DUMP)"; else
    warn "pg_dump not found: backups will use the app's own format. Set PG_BIN_DIR in .env"
    warn "(macOS: /opt/homebrew/bin · Windows: C:/Program Files/PostgreSQL/16/bin)"
  fi
fi
grep -qs '^RENEWAL_SECRET=.' .env || warn "RENEWAL_SECRET is empty in .env: renewal codes won't work yet"
if grep -qsi '^DJANGO_DEBUG=false' .env; then PROD=1; fi

# ---------------------------------------------------------------------------------------------- done
step "Done"
if [ "$PROD" = 1 ]; then
  if [ "$WIN" = 1 ]; then START=("$VBIN/waitress-serve" --listen=127.0.0.1:8001 --threads=8 config.wsgi:application)
  else START=("$VBIN/gunicorn" config.wsgi:application --bind 127.0.0.1:8001 --workers 3); fi
  echo "  Start the app (live):  ${START[*]}"
  echo "  It serves its own /static/ files. In the Cloudflare tunnel, point the web address to http://localhost:8001"
else
  START=("$VPY" manage.py runserver 0.0.0.0:8001)
  echo "  Start the app:  ${START[*]}"
  echo "  Then open       http://localhost:8001   (phones on the same Wi-Fi: http://<this computer's IP>:8001)"
fi
echo "  Company name, address, GSTIN and logo: log in as Admin > Settings."
echo "  Update later:   git pull && ./deploy.sh"
if [ "$RUN" = 1 ]; then
  step "Starting the app (Ctrl+C to stop)"
  exec "${START[@]}"
fi
