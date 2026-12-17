"""Subscription renewal, database backups and theme (REST API).

    GET  /api/subscription/                  status, Installation ID (+ history for the master) (Admin, master)
    POST /api/subscription/renew/            {"code": "..."} - use a renewal code         (Admin, master)
    POST /api/subscription/code/             {"install_id", "expires_on": "09/12/2029"}  (master) - make a code
    PUT  /api/subscription/date/             {"expires_on": "YYYY-MM-DD" | null, "note"} (master)
    GET  /api/master/backups/                folder, settings, status and backup files   (master)
    POST /api/master/backups/                make a backup now                           (master)
    PUT  /api/master/backups/                {"folder", "monthly", "yearly"}             (master)
    POST /api/master/backups/restore/        {"file": "monthly/...", "confirm": true}    (master)
    GET  /api/master/backups/download/?file= download one backup file                   (master)
    GET  /api/master/theme/  POST {"theme"}  colour theme for everybody                  (master)
         POST {"theme": "custom", "colors": {"sidebar", "primary", "accent"}}  own colours (master)
    POST /api/master/theme/preview/          {"colors": {...}} -> the CSS values, to try them out (master)
"""
from datetime import date

from django.conf import settings
from django.db import transaction
from django.http import FileResponse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .api_utils import IsAdminRole, error
from .backups import (BackupError, backup_dir, check_dir, delete_backup, due_kinds, find_tools, is_postgres,
                      list_backups, list_folders, make_backup, resolve_dir, resolve_file, restore_backup, save_upload)
from .master_api import IsMaster
from .models import Subscription, SubscriptionLog, SystemConfig
from .modules import is_master
from .renewal_codes import CodeError, clean_install_id, make_code, parse_input_date, read_code
from .renewal_codes import ready as codes_ready
from .subscription import fmt, set_expiry, state
from .themes import CUSTOM, clean_hex, custom_vars, theme_list
from .themes import KEYS as THEME_KEYS


def _short(code):
    return f"{code[:5]}…{code[-4:]}" if len(code) > 12 else code


def in_words(d):
    return f"{d.day} {d.strftime('%B %Y')}" if d else ""


def _history():
    return [{
        "changed_at": log.changed_at, "username": log.username, "source": log.source,
        "source_label": log.get_source_display(), "old_date": log.old_date, "new_date": log.new_date,
        "code": _short(log.code), "url": log.url, "note": log.note,
    } for log in SubscriptionLog.objects.all()[:50]]


def _summary(request):
    sub = Subscription.get()
    master = is_master(request.user)
    return {"state": state(sub=sub), "install_id": SystemConfig.get().install_id, "codes_ready": codes_ready(),
            "history": _history() if master else [],  # the history is for the master login only
            "is_master": master}


def _date_message(info):
    if info["status"] == "none":
        return "No renewal date is set: the system doesn't expire."
    if info["status"] == "active":
        return f"Subscription is valid till {info['expires_display']}."
    if info["status"] == "grace":
        return (f"The date {info['expires_display']} has already passed: the system will be locked on "
                f"{info['lock_display']} unless it is renewed.")
    return f"The date {info['expires_display']} has already passed and the cool-off is over: the system stays locked."


class SubscriptionAPI(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response(_summary(request))


class SubscriptionRenewAPI(APIView):
    """The Admin pastes a renewal code; the new expiry date inside it is applied."""

    permission_classes = [IsAdminRole]

    def post(self, request):
        install_id = SystemConfig.get().install_id
        try:
            expires, issued, letters = read_code(request.data.get("code"), install_id)
        except CodeError as exc:
            return error(str(exc))
        with transaction.atomic():
            if SubscriptionLog.objects.select_for_update().filter(code=letters).exists():
                return error("This renewal code has already been used. Ask for a new code.")
            info = set_expiry(expires, "code", username=request.user.username, code=letters,
                              note=f"Code made on {fmt(issued)}")
        renewed = info["status"] in ("active", "none")
        if renewed:
            detail = f"Subscription renewed. It is now valid till {info['expires_display']}."
        else:
            detail = (f"The code was applied, but its date ({info['expires_display']}) has already passed, "
                      "so the subscription is still expired.")
        data = _summary(request)
        data.update(detail=detail, renewed=renewed)
        return Response(data)


class SubscriptionCodeAPI(APIView):
    """The master login makes a renewal code for a client's system."""

    permission_classes = [IsMaster]

    def post(self, request):
        install_id = clean_install_id(request.data.get("install_id"))
        if not install_id:
            return error("Enter the client's Installation ID (10 letters and digits, like K7QMA-2XF4R).")
        expires = parse_input_date(request.data.get("expires_on"))
        if expires is None:
            return error("Enter the new expiry date as DD/MM/YYYY, for example 09/12/2029.")
        try:
            code = make_code(install_id, expires, timezone.localdate())
        except CodeError as exc:
            return error(str(exc))
        return Response({
            "code": code, "install_id": install_id, "expires_on": expires, "expires_display": fmt(expires),
            "expires_words": in_words(expires), "this_system": install_id == SystemConfig.get().install_id,
            "detail": f"Renewal code made for {install_id}: it sets the expiry date to {in_words(expires)}.",
        })


class SubscriptionDateAPI(APIView):
    """The master login sets (or clears) the renewal date by hand."""

    permission_classes = [IsMaster]

    def put(self, request):
        raw = request.data.get("expires_on")
        new_date = None
        if raw not in (None, ""):
            try:
                new_date = date.fromisoformat(str(raw)[:10])
            except ValueError:
                return error("Choose a valid date.")
            if not 2000 <= new_date.year <= 2200:
                return error("Choose a valid date.")
        note = str(request.data.get("note") or "").strip()[:255]
        info = set_expiry(new_date, "master", username=request.user.username, note=note)
        data = _summary(request)
        data["detail"] = "Renewal date saved. " + _date_message(info)
        return Response(data)


# ------------------------------------------------------------------ backups
def _backup_status():
    config = SystemConfig.get()
    root = backup_dir(config)
    tools = find_tools()
    postgres = is_postgres()
    usable = postgres and tools["tools"] is not None
    return {
        "folder": str(root),
        "folder_setting": config.backup_dir,
        "default_folder": str(resolve_dir("")),
        "monthly": config.monthly_backups,
        "yearly": config.yearly_backups,
        "auto": getattr(settings, "BACKUP_AUTO", True),
        "database": "PostgreSQL" if postgres else "SQLite",
        "server_version": tools["server"],
        "tools": tools["tools"],
        "format": "PostgreSQL dump (.dump)" if usable else "JSON (.json)",
        "format_note": "" if usable else (
            "pg_dump was not found, so backups are saved in the app's own format. Set PG_BIN_DIR in the .env "
            "file to the folder that has pg_dump and pg_restore." if postgres else "The database is not PostgreSQL."),
        "last_backup_at": config.last_backup_at,
        "last_backup_file": config.last_backup_file,
        "last_backup_error": config.last_backup_error,
        "due": due_kinds(config),
        "files": list_backups(root),
    }


class BackupsAPI(APIView):
    permission_classes = [IsMaster]

    def get(self, request):
        return Response(_backup_status())

    def post(self, request):
        try:
            result = make_backup("manual")
        except (BackupError, OSError) as exc:
            return error(f"Backup failed: {exc}")
        data = _backup_status()
        data["detail"] = f"Backup saved: {result['file']}" + (f" ({result['warning']})" if result["warning"] else "")
        # "Back up to this device" downloads this file right after making it
        data["file"] = result["file"]
        data["name"] = result["file"].rsplit("/", 1)[-1]
        return Response(data)

    def put(self, request):
        config = SystemConfig.get()
        folder = str(request.data.get("folder") or "").strip()
        if len(folder) > 500:
            return error("The folder name is too long.")
        try:
            check_dir(resolve_dir(folder))
        except BackupError as exc:
            return error(str(exc))
        config.backup_dir = folder
        for field in ("monthly", "yearly"):
            value = request.data.get(field)
            if isinstance(value, bool):
                setattr(config, f"{field}_backups", value)
        config.save(update_fields=["backup_dir", "monthly_backups", "yearly_backups"])
        data = _backup_status()
        data["detail"] = "Backup settings saved."
        return Response(data)

    def delete(self, request):
        """Remove one backup file from the backup folder."""
        try:
            name = delete_backup(request.data.get("file") or request.GET.get("file"))
        except (BackupError, OSError) as exc:
            return error(str(exc))
        data = _backup_status()
        data["detail"] = f"Backup {name} deleted."
        return Response(data)


class BackupUploadAPI(APIView):
    """A backup file chosen on the user's device: checked, then added to the list as "From a device"."""

    permission_classes = [IsMaster]

    def post(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return error("Choose the backup file first.")
        try:
            rel = save_upload(upload)
        except (BackupError, OSError) as exc:
            return error(str(exc))
        data = _backup_status()
        data["file"] = rel
        data["detail"] = (f"{upload.name} was added to Backup files as {rel.rsplit('/', 1)[-1]} (From a device). "
                          "Press Restore on it to restore it.")
        return Response(data)


class BackupRestoreAPI(APIView):
    permission_classes = [IsMaster]

    def post(self, request):
        if request.data.get("confirm") is not True:
            return error("Please confirm the restore.")
        try:
            result = restore_backup(request.data.get("file"))
        except (BackupError, OSError) as exc:
            return error(str(exc))
        data = _backup_status()
        data["detail"] = (f"Database restored from {request.data.get('file')}. "
                          f"The data from before the restore was saved as {result['safety']}.")
        return Response(data)


class BackupFoldersAPI(APIView):
    """Folders of the computer that runs the app, to choose the backup folder from a list."""

    permission_classes = [IsMaster]

    def get(self, request):
        try:
            return Response(list_folders(request.GET.get("path")))
        except BackupError as exc:
            return error(str(exc))


class BackupDownloadAPI(APIView):
    permission_classes = [IsMaster]

    def get(self, request):
        try:
            path = resolve_file(request.GET.get("file"))
        except BackupError as exc:
            return error(str(exc), 404)
        return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)


# ------------------------------------------------------------------ theme
COLOUR_NAMES = {"sidebar": "menu colour", "primary": "main colour", "accent": "second colour"}


def _colours(data):
    """The three #rrggbb colours from a request, or an error message."""
    data = data if isinstance(data, dict) else {}
    colours = {}
    for key, name in COLOUR_NAMES.items():
        value = clean_hex(data.get(key))
        if not value:
            return None, f"Choose the {name}."
        colours[key] = value
    return colours, None


def _theme_data(config):
    return {"theme": config.theme, "themes": theme_list(),
            "custom": {"sidebar": config.custom_sidebar, "primary": config.custom_primary, "accent": config.custom_accent}}


class ThemeAPI(APIView):
    permission_classes = [IsMaster]

    def get(self, request):
        return Response(_theme_data(SystemConfig.get()))

    def post(self, request):
        key = request.data.get("theme")
        if key not in THEME_KEYS:
            return error("Unknown theme.")
        config = SystemConfig.get()
        fields = ["theme"]
        if key == CUSTOM:
            colours, problem = _colours(request.data.get("colors")) if request.data.get("colors") is not None else (
                {"sidebar": config.custom_sidebar, "primary": config.custom_primary, "accent": config.custom_accent}, None)
            if problem:
                return error(problem)
            config.custom_sidebar, config.custom_primary, config.custom_accent = (
                colours["sidebar"], colours["primary"], colours["accent"])
            fields += ["custom_sidebar", "custom_primary", "custom_accent"]
        config.theme = key
        config.save(update_fields=fields)
        name = "your own colours" if key == CUSTOM else next(t["name"] for t in theme_list() if t["key"] == key)
        data = _theme_data(config)
        data["detail"] = f"Theme changed to {name} for everybody."
        return Response(data)


class ThemePreviewAPI(APIView):
    """The CSS values for some colours, so the master can see them before saving."""

    permission_classes = [IsMaster]

    def post(self, request):
        colours, problem = _colours(request.data.get("colors"))
        if problem:
            return error(problem)
        return Response({"vars": custom_vars(colours["sidebar"], colours["primary"], colours["accent"])})

