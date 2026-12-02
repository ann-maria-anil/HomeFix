"""
URL configuration for djangosite project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""


from django.contrib import admin
from django.urls import path, include
from django.http import HttpResponse
from django.views.decorators.http import require_safe

from djangoapp.views import profile_photo, public_service_image


@require_safe
def no_favicon(request):
    # Browsers can still request this URL when no icon is declared.
    return HttpResponse(status=204)


urlpatterns = [
    path('favicon.ico', no_favicon, name='no_favicon'),
    path('media/services/<str:filename>', public_service_image),
    path('media/profiles/<str:filename>', profile_photo),
    path('admin/', admin.site.urls),
    path('', include('djangoapp.urls')),
]

