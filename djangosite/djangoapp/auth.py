from django.contrib.auth import BACKEND_SESSION_KEY
from django.contrib.auth.backends import ModelBackend


class HomeFixBackend(ModelBackend):
    """Keep the existing backend path so authenticated sessions survive upgrades."""


class PreserveExistingAuthSessions:
    """Carry previous Django sessions over to the stable backend path."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.session.get(BACKEND_SESSION_KEY) == "django.contrib.auth.backends.ModelBackend":
            request.session[BACKEND_SESSION_KEY] = "djangoapp.auth.HomeFixBackend"
        return self.get_response(request)
