"""Values shared by every template (recent services, notice state and session info)."""

import re

from datetime import datetime

from django.conf import settings
from django.core import signing

from .models import Service

SITE_INFO_ACK_SALT = "homefix.site-info-ack"
RECENT_HISTORY_SALT = "homefix.recent-history-v2"
SERVICE_ID_PATTERN = re.compile(r"^S[1-9]\d*$")


def _read_signed(raw, salt, max_age):
    """Return a signed payload only when it is intact and still current."""
    if not raw:
        return None
    try:
        return signing.loads(raw, salt=salt, max_age=max_age)
    except (signing.BadSignature, ValueError, TypeError):
        return None


def is_recent_history_customer(user):
    """Only an authenticated customer has a personalised history."""
    return bool(
        user is not None
        and user.is_authenticated
        and getattr(user, "role", "") == "customer"
    )


def site_info_acknowledged(request):
    """Read the browser-level acknowledgement for the informational note."""
    payload = _read_signed(
        request.COOKIES.get(settings.SITE_INFO_ACK_COOKIE_NAME, ""),
        SITE_INFO_ACK_SALT,
        settings.SITE_INFO_ACK_MAX_AGE,
    )
    return isinstance(payload, dict) and payload.get("acknowledged") is True


def site_info_ack_cookie_value():
    """Build the non-sensitive, signed acknowledgement value."""
    return signing.dumps({"acknowledged": True}, salt=SITE_INFO_ACK_SALT)


def recent_cookie_name_for_user(user):
    """Derive the history cookie name from the server-side login, never input."""
    return "{}_{}".format(settings.RECENT_COOKIE_NAME, getattr(user, "user_id", user.pk))


def get_recent_service_ids(request):
    """Read only the signed history that belongs to the current customer."""
    user = getattr(request, "user", None)
    if not is_recent_history_customer(user):
        return []

    payload = _read_signed(
        request.COOKIES.get(recent_cookie_name_for_user(user), ""),
        RECENT_HISTORY_SALT,
        settings.RECENT_COOKIE_MAX_AGE,
    )
    if not isinstance(payload, dict):
        return []

    # The identity is embedded by the server when the cookie is written and is
    # checked here against the current login. A client-supplied account ID is
    # never consulted.
    if payload.get("user") != getattr(user, "user_id", user.pk):
        return []

    ids = []
    for part in str(payload.get("services", "")).split(","):
        value = part.strip()
        if SERVICE_ID_PATTERN.fullmatch(value) and value not in ids:
            ids.append(value)
    return ids[: settings.RECENT_COOKIE_MAX_ITEMS]


def get_recent_sequence(request):
    """Read the ordering sequence from the current signed history cookie."""
    user = getattr(request, "user", None)
    payload = _read_signed(
        request.COOKIES.get(recent_cookie_name_for_user(user), "")
        if user is not None else "",
        RECENT_HISTORY_SALT,
        settings.RECENT_COOKIE_MAX_AGE,
    )
    if not isinstance(payload, dict) or payload.get("user") != getattr(
        user, "user_id", None
    ):
        return 0
    try:
        return int(payload.get("sequence", 0))
    except (TypeError, ValueError):
        return 0


def recent_service_cookie_value(user_id, service_ids, sequence=0):
    """Build a signed, account-bound history value for the response cookie."""
    ids = [
        value for value in service_ids[: settings.RECENT_COOKIE_MAX_ITEMS]
        if SERVICE_ID_PATTERN.fullmatch(str(value))
    ]
    services = ",".join(str(value) for value in ids)
    return signing.dumps(
        {"user": str(user_id), "services": services, "sequence": int(sequence)},
        salt=RECENT_HISTORY_SALT,
    )


def site_context(request):
    """Shared template values for the notice, recent services and session info."""
    ids = get_recent_service_ids(request)
    recent_services = []
    if ids:
        by_id = {
            service.service_id: service
            for service in Service.objects.filter(service_id__in=ids, is_available=True)
        }
        recent_services = [by_id[service_id] for service_id in ids if service_id in by_id]

    favorite_ids = set()
    user = getattr(request, "user", None)
    session = getattr(request, "session", None)

    if user is not None and user.is_authenticated:
        favorite_ids = set(
            user.favorite_services.values_list("service_id", flat=True)
        )

    login_time = None
    if session is not None and session.get("login_time"):
        try:
            login_time = datetime.fromisoformat(session["login_time"])
        except (TypeError, ValueError):
            login_time = None

    return {
        "recent_services": recent_services,
        "user_favorite_ids": favorite_ids,
        "site_info_acknowledged": site_info_acknowledged(request),
        "recent_cookie_raw": ",".join(str(value) for value in ids),
        "recent_cookie_count": len(ids),
        "recent_cookie_max_items": settings.RECENT_COOKIE_MAX_ITEMS,
        "recent_cookie_days": settings.RECENT_COOKIE_MAX_AGE // (60 * 60 * 24),
        "session_visits": session.get("page_visits", 0) if session is not None else 0,
        "session_login_time": login_time,
        "session_key_short": (session.session_key or "")[:8] if session is not None else "",
    }
