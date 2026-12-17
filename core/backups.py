"""Database backups kept in a folder: monthly and yearly dumps, made automatically, and restore.

Folder layout (the folder is chosen by the master login, default BACKUP_DIR in .env):

    monthly/press_backup_2026-12.dump        first backup of each month (made automatically)
    yearly/press_backup_2026.dump            first backup of each year  (made automatically)
    manual/press_backup_2026-12-01_10-30-00.dump          "Back up now"
    before-restore/press_backup_2026-12-01_10-31-00.dump  safety copy made before every restore
    uploaded/press_backup_2026-12-01_10-40-00_my-file.sql  a file chosen on the user's device (Restore it from the list)

Files are PostgreSQL dumps (pg_dump custom format, restored with pg_restore). If pg_dump can't
be found or fails, the backup is written in the app's own JSON format instead, so a backup is
never skipped. A file uploaded from a device may also be a plain SQL dump made with pg_dump
(restored with psql, after checking it is a dump of this app's database with no psql commands).

Automatic backups: while the app is running it checks every 15 minutes whether this month's
and this year's backup exist and makes them if not (core.middleware.ScheduledBackupMiddleware).
`python manage.py run_backups` does the same from cron / launchd.

A restore replaces all business data with the backup's. These stay as they are: the master
login, module switches, subscription date and its history, theme, numbering formats and backup
settings, and the people who are logged in (if their login is in the backup). Records from a backup
made before the record numbers (INV-0012 …) existed get their numbers after the restore.
"""
import glob
import logging
import os
import re
import shutil
import string
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)

PREFIX = "press_backup_"
KINDS = {
    "monthly": "Monthly",
    "yearly": "Yearly",
    "manual": "Back up now",
    "before-restore": "Before a restore",
    "uploaded": "From a device",
}
EXTS = (".dump", ".sql", ".json")
FORMATS = {".dump": "PostgreSQL", ".sql": "SQL (pg_dump)", ".json": "JSON"}
FILE_RE = re.compile(r"^(monthly|yearly|manual|before-restore|uploaded)/" + PREFIX + r"[0-9A-Za-z_.-]+\.(dump|sql|json)$")
CANDIDATE_DIRS = [
    "/opt/homebrew/bin", "/usr/local/bin",
    "/Applications/Postgres.app/Contents/Versions/latest/bin",
    "/Applications/Postgres.app/Contents/Versions/*/bin",
    "/opt/homebrew/opt/postgresql@*/bin", "/usr/local/opt/postgresql@*/bin",
    "/opt/homebrew/opt/libpq/bin", "/usr/local/opt/libpq/bin",
    "/Library/PostgreSQL/*/bin", "/usr/lib/postgresql/*/bin", "/usr/bin",
    "C:/Program Files/PostgreSQL/*/bin",
]

_lock = threading.RLock()
_tools_cache = {"at": 0.0, "value": None}


class BackupError(Exception):
    pass


# ------------------------------------------------------------------ folder
def resolve_dir(text):
    """The backup folder as a full path (empty = BACKUP_DIR from settings / .env)."""
    text = (text or "").strip() or settings.BACKUP_DIR
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path(settings.BASE_DIR) / path
    return path.resolve()


def backup_dir(config=None):
    from .models import SystemConfig

    return resolve_dir((config or SystemConfig.get()).backup_dir)


def check_dir(path):
    """Create the folder if needed and make sure files can be written in it."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        test = path / ".press_write_test"
        test.write_text("ok")
        test.unlink()
    except OSError as exc:
        raise BackupError(f"Can't save backups in {path}: {exc.strerror or exc}.") from exc


def folder_roots():
    """Starting points for choosing the backup folder: home, the default folder, drives / external disks."""
    roots, seen = [], set()

    def add(name, path):
        try:
            path = Path(path).expanduser().resolve()
            if path.is_dir() and str(path) not in seen:
                seen.add(str(path))
                roots.append({"name": name, "path": str(path)})
        except OSError:
            pass

    add("Home", Path.home())
    add("Documents", Path.home() / "Documents")
    add("Default backup folder", resolve_dir(""))
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            add(f"Drive {letter}:", f"{letter}:\\")
    else:
        for base in ("/Volumes", "/media", "/mnt", f"/media/{Path.home().name}"):
            try:
                children = sorted(Path(base).iterdir()) if Path(base).is_dir() else []
            except OSError:
                children = []
            for child in children:
                if not child.name.startswith("."):
                    add(child.name, child)
    return roots


def list_folders(text=None):
    """The folders inside one folder of the computer that runs the app (for choosing the backup folder)."""
    path = Path(str(text or "").strip() or Path.home()).expanduser()
    if not path.is_absolute():
        path = Path(settings.BASE_DIR) / path
    try:
        path = path.resolve()
    except OSError as exc:
        raise BackupError(f"Can't open {path}: {exc.strerror or exc}.") from exc
    while not path.is_dir() and path.parent != path:
        path = path.parent  # a folder that isn't made yet: start from the nearest one that exists
    if not path.is_dir():
        raise BackupError(f"The folder {path} doesn't exist.")
    folders = []
    try:
        children = sorted(path.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        raise BackupError(f"Can't open {path}: {exc.strerror or exc}.") from exc
    for child in children:
        if child.name.startswith(".") or child.name.startswith("$"):
            continue  # hidden and system folders
        try:
            if child.is_dir():
                folders.append({"name": child.name, "path": str(child)})
        except OSError:
            continue
        if len(folders) >= 500:
            break
    parent = path.parent if path.parent != path else None
    return {"path": str(path), "parent": str(parent) if parent else None, "folders": folders,
            "writable": os.access(path, os.W_OK), "roots": folder_roots()}


# ------------------------------------------------------------------ pg_dump / pg_restore
def is_postgres():
    return connection.vendor == "postgresql"


def server_version():
    if not is_postgres():
        return None
    try:
        connection.ensure_connection()
        return connection.pg_version // 10000
    except Exception:  # noqa: BLE001 - only informative
        return None


def _tool_version(path):
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+)(?:\.\d+)*", out or "")
    return int(match.group(1)) if match else None


def find_tools(refresh=False):
    """pg_dump + pg_restore from one folder, new enough for the database server (or None)."""
    if not refresh and _tools_cache["value"] is not None and time.time() - _tools_cache["at"] < 300:
        return _tools_cache["value"]
    exe = ".exe" if os.name == "nt" else ""
    folders = []
    if settings.PG_BIN_DIR:
        folders.append(os.path.expanduser(settings.PG_BIN_DIR))
    on_path = shutil.which("pg_dump")
    if on_path:
        folders.append(os.path.dirname(on_path))
    for pattern in CANDIDATE_DIRS:
        folders.extend(sorted(glob.glob(pattern), reverse=True))
    found, seen = [], set()
    for folder in folders:
        dump, restore = os.path.join(folder, "pg_dump" + exe), os.path.join(folder, "pg_restore" + exe)
        if not (os.path.isfile(dump) and os.access(dump, os.X_OK) and os.path.isfile(restore)):
            continue
        real = os.path.realpath(dump)
        if real in seen:
            continue
        seen.add(real)
        version = _tool_version(dump)
        if version:
            psql = os.path.join(folder, "psql" + exe)
            found.append({"pg_dump": dump, "pg_restore": restore, "psql": psql if os.path.isfile(psql) else None,
                          "version": version})
    server = server_version()
    choice = None
    if found:
        good = [t for t in found if server is None or t["version"] >= server]
        choice = good[0] if good else max(found, key=lambda t: t["version"])
    value = {"tools": choice, "server": server}
    _tools_cache.update(at=time.time(), value=value)
    return value


def _pg_env():
    db = connection.settings_dict
    env = os.environ.copy()
    for key, var in (("HOST", "PGHOST"), ("PORT", "PGPORT"), ("USER", "PGUSER"), ("PASSWORD", "PGPASSWORD")):
        if db.get(key):
            env[var] = str(db[key])
    return env, str(db["NAME"])


def _last_line(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return (lines[-1] if lines else "unknown error")[:300]


def _pg_dump(tools, target):
    env, name = _pg_env()
    part = target.with_name(target.name + ".part")
    cmd = [tools["pg_dump"], "--format=custom", "--no-owner", "--no-privileges",
           "--exclude-table-data=django_session", f"--file={part}", f"--dbname={name}"]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.SubprocessError) as exc:
        part.unlink(missing_ok=True)
        raise BackupError(f"pg_dump could not run ({exc})") from exc
    if result.returncode != 0 or not part.exists() or part.stat().st_size == 0:
        part.unlink(missing_ok=True)
        raise BackupError(f"pg_dump failed: {_last_line(result.stderr)}")
    os.replace(part, target)
    return target


def _json_dump(target):
    from django.apps import apps
    from django.core import serializers

    from .api import BACKUP_MODELS

    objects = []
    for label in BACKUP_MODELS:
        qs = apps.get_model(label).objects.all()
        if label == "auth.User":
            qs = qs.filter(master_account__isnull=True)  # the master login is never in a backup
        objects.extend(qs)
    part = target.with_name(target.name + ".part")
    with open(part, "w", encoding="utf-8") as fh:
        serializers.serialize("json", objects, indent=1, stream=fh)
    os.replace(part, target)
    return target


# ------------------------------------------------------------------ making backups
def _stamp(kind, now):
    if kind == "monthly":
        return now.strftime("%Y-%m")
    if kind == "yearly":
        return now.strftime("%Y")
    return now.strftime("%Y-%m-%d_%H-%M-%S")


def _existing(folder, stamp):
    for ext in EXTS:
        path = folder / f"{PREFIX}{stamp}{ext}"
        if path.exists():
            return path
    return None


def _record(config, root, path, problem):
    config.last_backup_at = timezone.now()
    config.last_backup_file = str(path.relative_to(root)) if path else config.last_backup_file
    config.last_backup_error = problem
    config.save(update_fields=["last_backup_at", "last_backup_file", "last_backup_error"])


def make_backup(kind="manual", copy_from=None):
    """Write one backup file. Returns {"file": "monthly/press_backup_2026-12.dump", ...}."""
    from .models import SystemConfig

    if kind not in KINDS:
        raise BackupError("Unknown kind of backup.")
    with _lock:
        config = SystemConfig.get()
        root = backup_dir(config)
        folder = root / kind
        check_dir(folder)
        stamp = _stamp(kind, timezone.localtime())
        if kind in ("monthly", "yearly") and _existing(folder, stamp):
            path = _existing(folder, stamp)
            return {"file": str(path.relative_to(root)), "kind": kind, "made": False, "warning": ""}
        base = folder / f"{PREFIX}{stamp}"
        n = 1
        while _existing(folder, base.name[len(PREFIX):]):
            n += 1
            base = folder / f"{PREFIX}{stamp}_{n}"
        warning, path = "", None
        if copy_from is not None and copy_from.exists():
            path = Path(str(base) + copy_from.suffix)
            shutil.copy2(copy_from, path)
        elif is_postgres():
            tools = find_tools()["tools"]
            if tools:
                try:
                    path = _pg_dump(tools, Path(str(base) + ".dump"))
                except BackupError as exc:
                    warning = str(exc)
            else:
                warning = "pg_dump was not found (set PG_BIN_DIR in the .env file to its folder)"
        else:
            warning = "the database is not PostgreSQL"
        if path is None:
            path = _json_dump(Path(str(base) + ".json"))
            warning = (warning + "; saved in the app's own format (.json) instead") if warning else ""
        _record(config, root, path, warning)
        return {"file": str(path.relative_to(root)), "kind": kind, "made": True, "warning": warning}


def due_kinds(config=None):
    from .models import SystemConfig

    config = config or SystemConfig.get()
    root, now = backup_dir(config), timezone.localtime()
    due = []
    if config.monthly_backups and not _existing(root / "monthly", _stamp("monthly", now)):
        due.append("monthly")
    if config.yearly_backups and not _existing(root / "yearly", _stamp("yearly", now)):
        due.append("yearly")
    return due


@contextmanager
def _folder_lock(root):
    """Stops two programs (the app and a cron job) making the same backup at once."""
    lock = root / ".backup.lock"
    try:
        root.mkdir(parents=True, exist_ok=True)
        if lock.exists() and time.time() - lock.stat().st_mtime > 3 * 3600:
            lock.unlink(missing_ok=True)  # left behind by a program that stopped half-way
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        yield False
        return
    except OSError:
        yield True  # folder problems are reported by make_backup
        return
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield True
    finally:
        lock.unlink(missing_ok=True)


def run_due_backups():
    """Make this month's / this year's backup if it isn't there yet. Returns what was made."""
    from .models import SystemConfig

    if not _lock.acquire(blocking=False):
        return []
    try:
        config = SystemConfig.get()
        due = due_kinds(config)
        if not due:
            return []
        made, first = [], None
        with _folder_lock(backup_dir(config)) as got_it:
            if not got_it:
                return []
            for kind in due:
                try:
                    # on 1 January both are due: the yearly one is a copy of the monthly one
                    result = make_backup(kind, copy_from=first)
                    made.append(result)
                    if first is None:
                        first = backup_dir(config) / result["file"]
                except Exception as exc:  # noqa: BLE001 - keep the reason for the master page
                    logger.exception("%s backup failed", kind)
                    config.refresh_from_db()
                    config.last_backup_error = f"{KINDS[kind]} backup failed: {exc}"
                    config.save(update_fields=["last_backup_error"])
        return made
    finally:
        _lock.release()


_last_check = {"at": None}
CHECK_EVERY = 15 * 60


def maybe_run_scheduled():
    """Called on requests: at most every 15 minutes, check for due backups in the background."""
    if not getattr(settings, "BACKUP_AUTO", True):
        return
    now = time.monotonic()
    if _last_check["at"] is not None and now - _last_check["at"] < CHECK_EVERY:
        return
    _last_check["at"] = now
    threading.Thread(target=_scheduled, name="press-backup", daemon=True).start()


def _scheduled():
    from django.db import connections

    try:
        run_due_backups()
    except Exception:  # noqa: BLE001 - a background job must never crash the app
        logger.exception("Scheduled backup check failed")
    finally:
        connections.close_all()


# ------------------------------------------------------------------ listing
def list_backups(root=None):
    root = root or backup_dir()
    now = timezone.localtime()
    # this month's / this year's automatic backup: made again within 15 minutes if it is deleted
    current = {f"monthly/{PREFIX}{_stamp('monthly', now)}", f"yearly/{PREFIX}{_stamp('yearly', now)}"}
    files = []
    for kind, label in KINDS.items():
        folder = root / kind
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if not (path.is_file() and path.name.startswith(PREFIX) and path.suffix in EXTS):
                continue
            info = path.stat()
            files.append({
                "file": f"{kind}/{path.name}", "kind": kind, "kind_label": label, "name": path.name,
                "size": info.st_size, "format": FORMATS[path.suffix],
                "current": f"{kind}/{path.stem}" in current,
                "modified": timezone.localtime(datetime.fromtimestamp(info.st_mtime, tz=timezone.get_current_timezone())).isoformat(),
            })
    files.sort(key=lambda f: f["modified"], reverse=True)
    return files


def resolve_file(rel, root=None):
    """A backup file inside the backup folder (anything else is refused)."""
    root = root or backup_dir()
    rel = str(rel or "").replace("\\", "/").strip()
    if not FILE_RE.match(rel):
        raise BackupError("Unknown backup file.")
    path = (root / rel).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        raise BackupError("This backup file is not in the backup folder any more.")
    return path


def delete_backup(rel):
    """Remove one backup file from the backup folder."""
    with _lock:
        path = resolve_file(rel)
        path.unlink()
    return path.name


# ------------------------------------------------------------------ a file from the user's device
UPLOAD_HELP = ("Choose a backup made by this app (.dump or .json), or a dump of this app's database made with "
               "pg_dump: custom format (pg_dump -Fc --no-owner -f file.dump) or plain SQL (pg_dump --no-owner -f file.sql).")
TABLE_MARKERS = ("django_migrations", "billing_invoice")  # a dump of this app's database has these tables
# lines of a plain pg_dump that are left out: they need roles of the other server, or the schema exists already
SQL_SKIP = [re.compile(p, re.I) for p in (
    r"^\\(restrict|unrestrict)\b",  # pg_dump's own guard lines for psql
    r"^CREATE SCHEMA public;", r"^ALTER SCHEMA public OWNER TO ", r"^COMMENT ON SCHEMA public IS ",
    r"^ALTER .+ OWNER TO .+;$", r"^(GRANT|REVOKE) .+;$", r"^ALTER DEFAULT PRIVILEGES ",
    r"^SET transaction_timeout = ",
)]
# statements a dump of this app never has, and that could reach outside the database: refused
SQL_REFUSE = re.compile(r"^(COPY\b.*\b(FROM|TO)\s+PROGRAM\b|CREATE\s+(OR\s+REPLACE\s+)?(FUNCTION|PROCEDURE|LANGUAGE|EXTENSION)\b"
                        r"|ALTER\s+SYSTEM\b|DO\b|CREATE\s+DATABASE\b|DROP\s+DATABASE\b)", re.I)
SQL_PRE_DROP = """DO $press$ DECLARE r record; BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('DROP TABLE IF EXISTS public.%I CASCADE', r.tablename);
  END LOOP;
  FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP
    EXECUTE format('DROP SEQUENCE IF EXISTS public.%I CASCADE', r.sequencename);
  END LOOP;
END $press$;
"""


def _sniff(path):
    """The kind of backup file, from its first bytes: .dump, .sql or .json."""
    with open(path, "rb") as fh:
        head = fh.read(8192)
    if head.startswith(b"PGDMP"):
        return ".dump"
    if head[:2] == b"\x1f\x8b":
        raise BackupError("This file is compressed (.gz). Unzip it first, then choose the unzipped file.")
    if head[257:262] == b"ustar":
        raise BackupError("pg_dump's tar format can't be restored here. " + UPLOAD_HELP)
    text = head.lstrip(b"\xef\xbb\xbf").lstrip()
    if text.startswith(b"["):
        return ".json"
    if b"PostgreSQL database dump" in head:
        return ".sql"
    raise BackupError("This file is not a backup the app can restore. " + UPLOAD_HELP)


def _prepare_sql(path, out=None):
    """Check a plain SQL dump (and write the lines to run to `out`). Raises BackupError when it can't be used."""
    in_copy, found = False, set()
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            for n, line in enumerate(fh, 1):
                if in_copy:  # table data: passed on as it is, never read as commands
                    if out:
                        out.write(line)
                    if line.rstrip("\r\n") == "\\.":
                        in_copy = False
                    continue
                text = line.strip()
                if any(p.match(text) for p in SQL_SKIP):
                    continue
                if text.startswith("\\"):
                    raise BackupError(f"Line {n} of the SQL file is a psql command ({text.split()[0]}), which the app "
                                      "does not run. Make the dump again with pg_dump of the one database (without --create).")
                if SQL_REFUSE.match(text):
                    raise BackupError(f"Line {n} of the SQL file ({text[:60]}) is not part of this app's database, "
                                      "so the file is not restored.")
                if re.match(r"^COPY\s.+\sFROM\s+stdin;$", text, re.I):
                    in_copy = True
                table = re.match(r'^CREATE TABLE (?:public\.)?"?(\w+)"? ', text)
                if table:
                    found.add(table.group(1))
                if out:
                    out.write(line)
    except UnicodeDecodeError as exc:
        raise BackupError("The SQL file is not UTF-8 text, so it can't be restored.") from exc
    if not set(TABLE_MARKERS) <= found:
        raise BackupError("This SQL file is not a dump of this app's database (its tables are missing).")


def _check_dump(path):
    tools = find_tools()["tools"]
    if not tools:
        raise BackupError("pg_restore was not found (set PG_BIN_DIR in the .env file to its folder).")
    try:
        result = subprocess.run([tools["pg_restore"], "--list", str(path)], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackupError(f"pg_restore could not read the file ({exc}).") from exc
    if result.returncode != 0:
        raise BackupError(f"pg_restore can't read this file: {_last_line(result.stderr)}")
    if not all(re.search(rf"\bTABLE public {name}\b", result.stdout) for name in TABLE_MARKERS):
        raise BackupError("This dump is not of this app's database (its tables are missing).")


def _check_json(path):
    import json

    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise BackupError(f"This is not a valid backup file ({exc}).") from exc
    if not (isinstance(rows, list) and rows and all(isinstance(r, dict) and "model" in r and "fields" in r for r in rows)):
        raise BackupError("This JSON file is not a backup made by this app.")
    if not any(str(r["model"]).lower() == "auth.user" for r in rows):
        raise BackupError("The backup has no user accounts; restoring it would lock everyone out.")


def save_upload(upload):
    """Keep a file chosen on the user's device in uploaded/, once it is clear the app can restore it.

    Returns its name in the backup folder, e.g. "uploaded/press_backup_2026-12-17_19-50-00_my-dump.sql".
    """
    with _lock:
        root = backup_dir()
        folder = root / "uploaded"
        check_dir(folder)
        stamp = _stamp("uploaded", timezone.localtime())
        part = folder / f".upload-{stamp}.part"
        try:
            with open(part, "wb") as out:
                for chunk in upload.chunks():
                    out.write(chunk)
            if part.stat().st_size == 0:
                raise BackupError("The chosen file is empty.")
            ext = _sniff(part)
            if ext in (".dump", ".sql") and not is_postgres():
                raise BackupError("A PostgreSQL dump can only be restored into a PostgreSQL database.")
            {".dump": _check_dump, ".sql": _prepare_sql, ".json": _check_json}[ext](part)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        label = re.sub(r"[^0-9A-Za-z_.-]+", "-", Path(getattr(upload, "name", "") or "").stem).strip("-._")[:40]
        first = f"{PREFIX}{stamp}_{label}" if label else f"{PREFIX}{stamp}"
        base, n = folder / first, 1
        while _existing(folder, base.name[len(PREFIX):]):
            n += 1
            base = folder / f"{first}_{n}"
        path = Path(str(base) + ext)
        os.replace(part, path)
        return str(path.relative_to(root))


# ------------------------------------------------------------------ restore
KEPT_MODELS = ["core.SystemConfig", "core.Subscription", "core.SubscriptionLog", "core.ModuleSetting", "core.NumberFormat"]


def _keep():
    """What stays as it is during a restore."""
    from django.apps import apps
    from django.contrib.auth import get_user_model
    from django.contrib.sessions.models import Session
    from django.core import serializers

    rows = [obj for label in KEPT_MODELS for obj in apps.get_model(label).objects.all()]
    master = get_user_model().objects.filter(master_account__isnull=False).first()
    fields = ["username", "password", "first_name", "last_name", "email", "is_active", "is_staff",
              "is_superuser", "last_login", "date_joined"]
    return {
        "rows": serializers.serialize("json", rows),
        "sessions": list(Session.objects.values("session_key", "session_data", "expire_date")),
        "master": {f: getattr(master, f) for f in fields} if master else None,
    }


def _drop_tables_of_unapplied_migrations():
    """A backup made before an update lacks newer tables; drop them so `migrate` can create them."""
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.operations import CreateModel

    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    existing = set(connection.introspection.table_names())
    drop = []
    for migration, backwards in plan:
        if backwards:
            continue
        for op in migration.operations:
            if isinstance(op, CreateModel):
                table = op.options.get("db_table") or f"{migration.app_label}_{op.name_lower}"
                if table in existing:
                    drop.append(table)
    if drop:
        with connection.cursor() as cursor:
            for table in drop:
                cursor.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')


def _put_back(kept):
    from django.apps import apps
    from django.contrib.auth import get_user_model
    from django.contrib.sessions.models import Session
    from django.core import serializers
    from django.core.management import call_command
    from django.db import transaction

    from accounts.models import MasterAccount

    from .api import reset_sequences

    if is_postgres():
        _drop_tables_of_unapplied_migrations()
    call_command("migrate", interactive=False, verbosity=0)
    models = [apps.get_model(label) for label in KEPT_MODELS]
    with transaction.atomic():
        for model in models:
            model.objects.all().delete()
        for obj in serializers.deserialize("json", kept["rows"]):
            obj.save()
        reset_sequences(models)
        master = kept["master"]
        if master:
            User = get_user_model()
            user = User.objects.filter(username=master["username"]).first() or User(username=master["username"])
            for field, value in master.items():
                setattr(user, field, value)
            user.save()
            MasterAccount.objects.exclude(user=user).delete()
            MasterAccount.objects.get_or_create(user=user)
        Session.objects.bulk_create([Session(**s) for s in kept["sessions"]], ignore_conflicts=True)
    # records from a backup made before the numbering get their numbers; every series moves past the restored ones
    from . import numbering
    numbering.fill_missing()


def _pg_restore(path):
    from django.db import connections

    tools = find_tools()["tools"]
    if not tools:
        raise BackupError("pg_restore was not found (set PG_BIN_DIR in the .env file to its folder).")
    env, name = _pg_env()
    # other connections to this database would stop the tables being replaced
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                       "WHERE datname = current_database() AND pid <> pg_backend_pid() AND usename = current_user")
    connections.close_all()
    cmd = [tools["pg_restore"], "--clean", "--if-exists", "--no-owner", "--no-privileges",
           "--single-transaction", f"--dbname={name}", str(path)]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackupError(f"pg_restore could not run ({exc}). Nothing was changed.") from exc
    if result.returncode != 0:
        raise BackupError(f"pg_restore failed, nothing was changed: {_last_line(result.stderr)}")


def _psql_restore(path):
    """Run a checked plain SQL dump in one transaction, after taking away the current tables."""
    from django.db import connections

    tools = find_tools()["tools"]
    if not tools or not tools.get("psql"):
        raise BackupError("psql was not found (set PG_BIN_DIR in the .env file to the folder that has it). Nothing was changed.")
    env, name = _pg_env()
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, encoding="utf-8", newline="") as out:
        script = out.name
        out.write(SQL_PRE_DROP)
        _prepare_sql(path, out)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                           "WHERE datname = current_database() AND pid <> pg_backend_pid() AND usename = current_user")
        connections.close_all()
        cmd = [tools["psql"], "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction", f"--dbname={name}", "-f", script]
        try:
            result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
        except (OSError, subprocess.SubprocessError) as exc:
            raise BackupError(f"psql could not run ({exc}). Nothing was changed.") from exc
        if result.returncode != 0:
            raise BackupError(f"The SQL file could not be restored, nothing was changed: {_last_line(result.stderr)}")
    finally:
        os.unlink(script)


def restore_backup(rel):
    """Replace the data with a backup file's. A safety backup of the current data is made first."""
    from .api import restore_json

    path = resolve_file(rel)
    with _lock:
        safety = make_backup("before-restore")
        kept = _keep()
        if path.suffix in (".dump", ".sql"):
            if not is_postgres():
                raise BackupError("A PostgreSQL dump can only be restored into a PostgreSQL database.")
            _pg_restore(path) if path.suffix == ".dump" else _psql_restore(path)
            _put_back(kept)
        else:
            try:
                restore_json(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise BackupError(str(exc)) from exc
            _put_back(kept)
    return {"safety": safety["file"]}
