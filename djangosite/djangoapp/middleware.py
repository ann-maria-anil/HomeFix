"""Small middleware that stores simple session information for display."""

from django.utils import timezone


class SessionInfoMiddleware:
    """Count page visits and record the login time inside the session."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        skip = path.startswith(("/static/", "/media/", "/favorite/"))

        user = getattr(request, "user", None)
        session = getattr(request, "session", None)

        if not skip and session is not None and user is not None and user.is_authenticated:
            session["page_visits"] = int(session.get("page_visits", 0)) + 1
            if not session.get("login_time"):
                session["login_time"] = timezone.now().isoformat()
            session["last_path"] = path

        return self.get_response(request)
