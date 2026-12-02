import re
import time
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.db import DatabaseError, transaction
from django.db.models import F, IntegerField, Prefetch, Q
from django.db.models.functions import Cast, Substr
from django.http import FileResponse, Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_safe

from .context_processors import (
    get_recent_sequence,
    is_recent_history_customer,
    get_recent_service_ids,
    recent_cookie_name_for_user,
    recent_service_cookie_value,
    site_info_ack_cookie_value,
)
from .forms import (
    BookingForm,
    BookingStatusForm,
    LoginForm,
    ProfileForm,
    ServiceCategoryForm,
    ServiceForm,
    SignupForm,
    form_error_summary,
    mark_invalid_fields,
)
from .models import (
    Booking,
    BookingStatusHistory,
    CustomUser,
    Service,
    ServiceCategory,
    Worker,
)

# ---------------------------------------------------------------------------
# Role-based access
# ---------------------------------------------------------------------------
def is_admin(user):
    return user.is_authenticated and (user.is_superuser or user.role == "admin")


def admin_required(view_func):
    """Send anonymous users to login; deny authenticated non-admins with 403."""
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            login_url = reverse("djangoapp:login")
            return redirect(login_url + "?" + urlencode({"next": request.get_full_path()}))
        if not is_admin(request.user):
            return HttpResponseForbidden(
                "You do not have permission to access the admin area."
            )
        return view_func(request, *args, **kwargs)

    return wrapped


def safe_next(request, default):
    """Return a safe 'next' URL from the request, otherwise the default route."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return reverse(default)


IDENTIFIER_PATTERNS = {
    "A": re.compile(r"^A[1-9]\d*$"),
    "C": re.compile(r"^C[1-9]\d*$"),
    "CAT": re.compile(r"^CAT[1-9]\d*$"),
    "S": re.compile(r"^S[1-9]\d*$"),
    "B": re.compile(r"^B[1-9]\d*$"),
    "H": re.compile(r"^H[1-9]\d*$"),
    "F": re.compile(r"^F[1-9]\d*$"),
}


def valid_identifier(prefix, value):
    """Reject malformed simple IDs before any ORM lookup or redirect."""
    pattern = IDENTIFIER_PATTERNS.get(prefix)
    return bool(pattern and pattern.fullmatch(str(value or "")))


# ---------------------------------------------------------------------------
# Shared Services query and public-data helpers
# ---------------------------------------------------------------------------
def _category_query(category_value):
    """Build a safe ORM condition from a simple category ID or a category name."""
    raw = (category_value or "").strip()
    if not raw or raw.lower() == "all":
        return None
    if valid_identifier("CAT", raw):
        return Q(category_id=raw)
    return Q(category__name__iexact=raw)


def _filtered_services(request):
    """Apply the combined search/category filters through the Django ORM."""
    service_list = Service.objects.filter(is_available=True).select_related("category")
    search_query = " ".join(request.GET.get("q", "").split())
    category_value = request.GET.get("category", "").strip()

    if search_query:
        service_list = service_list.filter(
            Q(name__icontains=search_query) | Q(category__name__icontains=search_query)
        )

    category_query = _category_query(category_value)
    if category_query is not None:
        service_list = service_list.filter(category_query)

    return service_list, search_query, category_value


def _services_context(request):
    """Shared catalogue context for full-page and live-search responses."""
    service_list, search_query, category_value = _filtered_services(request)
    categories = ServiceCategory.objects.all()
    selected_category_id = ""
    if valid_identifier("CAT", category_value):
        selected_category_id = category_value
    elif category_value:
        match = ServiceCategory.objects.filter(name__iexact=category_value).first()
        if match:
            selected_category_id = match.category_id

    params = {}
    if search_query:
        params["q"] = search_query
    if category_value and category_value.lower() != "all":
        params["category"] = category_value

    favorite_next = reverse("djangoapp:services")
    if params:
        favorite_next += "?" + urlencode(params)

    return {
        "services": service_list,
        "categories": categories,
        "search_query": search_query,
        "selected_category": category_value,
        "selected_category_id": selected_category_id,
        "result_count": service_list.count(),
        "favorite_next": favorite_next,
    }


def _service_public_data(service, favorite_ids=None):
    """Return only non-sensitive catalogue fields for JSON responses."""
    favorite_ids = favorite_ids or set()
    return {
        "service_id": service.service_id,
        "name": service.name,
        "category": service.category.name,
        "category_id": service.category_id,
        "description": service.description,
        "duration": service.duration,
        "duration_display": "{} minutes".format(service.duration),
        "price": "{:.2f}".format(service.price),
        "price_display": "₹{:.2f}".format(service.price),
        "image_url": service.image.url if service.image else "",
        "detail_url": reverse("djangoapp:service_detail", args=[service.service_id]),
        "favorite_url": reverse("djangoapp:toggle_favorite", args=[service.service_id]),
        "book_url": reverse("djangoapp:book_service") + "?service={}".format(service.service_id),
        "is_favorite": service.service_id in favorite_ids,
    }


def _current_favorite_ids(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return set(user.favorite_services.values_list("service_id", flat=True))
    return set()


def _record_recent_service_view(request, service_id, response, view_sequence=None):
    """Register an intentional customer view in the existing signed cookie.

    A monotonically increasing sequence is stored inside the signed payload so
    that a delayed older request cannot overwrite a newer view after a rapid
    series of detail requests.
    """
    if not is_recent_history_customer(request.user):
        return response
    if not valid_identifier("S", service_id) or not Service.objects.filter(
        service_id=service_id, is_available=True
    ).exists():
        return response

    stored_sequence = get_recent_sequence(request)
    if view_sequence in (None, ""):
        sequence = max(int(time.time() * 1000), stored_sequence + 1)
    else:
        try:
            sequence = int(view_sequence)
        except (TypeError, ValueError):
            return response
        if sequence <= stored_sequence:
            return response

    ids = [service_id] + [
        value for value in get_recent_service_ids(request) if value != service_id
    ]
    response.set_cookie(
        recent_cookie_name_for_user(request.user),
        recent_service_cookie_value(request.user.user_id, ids, sequence),
        max_age=settings.RECENT_COOKIE_MAX_AGE,
        path="/",
        samesite="Lax",
        secure=not settings.DEBUG,
        httponly=False,
    )
    return response


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------
@ensure_csrf_cookie
def home(request):
    
    numeric_suffix = Cast(Substr("service_id", 2), IntegerField())
    numeric_category_suffix = Cast(Substr("category_id", 4), IntegerField())
    categories = ServiceCategory.objects.prefetch_related(
        Prefetch(
            "services",
            queryset=Service.objects.filter(is_available=True).order_by(numeric_suffix),
        )
    ).order_by(numeric_category_suffix)
    return render(request, "djangoapp/home.html", {"categories": categories})


def about(request):
    return render(request, "djangoapp/about.html")


def terms(request):
    return render(request, "djangoapp/terms.html")


def privacy(request):
    return render(request, "djangoapp/privacy.html")


@never_cache
@ensure_csrf_cookie
def services(request):
    """Server-rendered Services page with a progressive-enhancement GET search."""
    return render(request, "djangoapp/services.html", _services_context(request))


@ensure_csrf_cookie
@require_GET
def services_search(request):
    """Live-search endpoint: ORM filtering plus server-rendered result markup."""
    context = _services_context(request)
    html = render_to_string(
        "djangoapp/includes/service_results.html", context, request=request
    )
    return JsonResponse(
        {
            "html": html,
            "count": context["result_count"],
            "query": context["search_query"],
            "category": context["selected_category"],
        },
        json_dumps_params={"ensure_ascii": False},
    )


@never_cache
@ensure_csrf_cookie
@require_GET
def service_detail_json(request, service_id):
    """Public Know More payload; also writes the signed Recently Viewed cookie.

    The detail Fetch is sent as soon as Know More opens. Recording here through
    the existing helper means the view is still registered when an older cached
    controller does not send the separate record-view POST, or that POST is
    cancelled by an immediate navigation. A newer explicit POST wins because
    ``_record_recent_service_view`` keeps the higher ``view_sequence``.
    """
    service = None
    if valid_identifier("S", service_id):
        service = Service.objects.filter(
            service_id=service_id, is_available=True
        ).select_related("category").first()
    if service is None:
        return JsonResponse(
            {"error": "This service is not available."},
            status=404,
            json_dumps_params={"ensure_ascii": False},
        )

    payload = _service_public_data(service, _current_favorite_ids(request))
    response = JsonResponse(payload, json_dumps_params={"ensure_ascii": False})
    return _record_recent_service_view(request, service.service_id, response)


@csrf_protect
@require_POST
def record_service_view(request, service_id):
    """Write the signed Recently Viewed cookie when Know More opens a card."""
    if not valid_identifier("S", service_id) or not Service.objects.filter(
        service_id=service_id, is_available=True
    ).exists():
        return JsonResponse({"error": "This service is not available."}, status=404)
    response = _record_recent_service_view(
        request,
        service_id,
        JsonResponse({"ok": True}),
        view_sequence=request.POST.get("view_sequence"),
    )
    return response


@ensure_csrf_cookie
def service_detail(request, service_id):
    """Service detail page. Customer views are recorded in a signed, account-bound cookie."""
    if not valid_identifier("S", service_id):
        raise Http404("Service not found")
    service = get_object_or_404(
        Service.objects.select_related("category"),
        service_id=service_id,
        is_available=True,
    )
    related = (
        Service.objects.filter(category=service.category, is_available=True)
        .exclude(service_id=service.service_id)
        .select_related("category")[:4]
    )

    response = render(
        request,
        "djangoapp/service_detail.html",
        {"service": service, "related": related},
    )
    return _record_recent_service_view(request, service.service_id, response)


def contact(request):
    """Simple contact page with sample email and phone — no form or table."""
    return render(request, "djangoapp/contact.html")


# ---------------------------------------------------------------------------
# Simple cookies
# ---------------------------------------------------------------------------
@require_POST
@login_required
def toggle_favorite(request, service_id):
    """Save or unsave a service using a normal POST form (no AJAX)."""
    if not valid_identifier("S", service_id):
        raise Http404("Service not found")
    service = get_object_or_404(Service, service_id=service_id, is_available=True)
    favorites = request.user.favorite_services
    if favorites.filter(service_id=service.service_id).exists():
        favorites.remove(service)
        messages.success(request, "Service removed from your favourites.")
    else:
        favorites.add(service)
        messages.success(request, "Service saved to your favourites.")
    return redirect(safe_next(request, "djangoapp:services"))


# ---------------------------------------------------------------------------
# Login / signup / logout — sessions
# ---------------------------------------------------------------------------
def signup(request):
    if request.user.is_authenticated:
        return redirect("djangoapp:dashboard")

    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            request.session.set_expiry(0)
            request.session["login_time"] = timezone.now().isoformat()
            request.session["page_visits"] = 0
            messages.success(request, "Your HOMEFIX account has been created!")
            return redirect(safe_next(request, "djangoapp:dashboard"))
    else:
        form = SignupForm()

    error_heading, error_messages = ("", [])
    if form.is_bound and not form.is_valid():
        mark_invalid_fields(form)
        error_heading, error_messages = form_error_summary(form)
    return render(
        request,
        "djangoapp/signup.html",
        {
            "form": form,
            "error_heading": error_heading,
            "error_messages": error_messages,
        },
    )


def user_login(request):
    if request.user.is_authenticated:
        return redirect(safe_next(request, "djangoapp:dashboard"))

    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.user_cache
            login(request, user)
            request.session["login_time"] = timezone.now().isoformat()
            request.session["page_visits"] = 0
            request.session.set_expiry(0)

            target = safe_next(request, "djangoapp:dashboard")
            if target == reverse("djangoapp:dashboard") and is_admin(user):
                target = reverse("djangoapp:admin_dashboard")
            return redirect(target)
    else:
        form = LoginForm(request)

    error_heading, error_messages = ("", [])
    if form.is_bound and not form.is_valid():
        mark_invalid_fields(form)
        error_heading, error_messages = form_error_summary(form)
    return render(
        request,
        "djangoapp/login.html",
        {
            "form": form,
            "error_heading": error_heading,
            "error_messages": error_messages,
        },
    )


@require_POST
@login_required
def user_logout(request):
    logout(request)
    messages.success(request, "You have successfully logged out.")
    return redirect("djangoapp:home")


@require_POST
@login_required
def dismiss_site_info(request):
    """Persist acknowledgement of the informational cookie/session note."""
    response = redirect(safe_next(request, "djangoapp:home"))
    response.set_cookie(
        settings.SITE_INFO_ACK_COOKIE_NAME,
        site_info_ack_cookie_value(),
        max_age=settings.SITE_INFO_ACK_MAX_AGE,
        path="/",
        samesite="Lax",
        secure=not settings.DEBUG,
        httponly=True,
    )
    return response


# ---------------------------------------------------------------------------
# Customer dashboard and booking CRUD
# ---------------------------------------------------------------------------
@login_required
def dashboard(request):
    if is_admin(request.user):
        return redirect("djangoapp:admin_dashboard")

    bookings = Booking.objects.filter(customer=request.user).select_related("service")
    context = {
        "recent_bookings": bookings[:5],
        "total_bookings": bookings.count(),
        "pending_bookings": bookings.filter(status="pending").count(),
        "confirmed_bookings": bookings.filter(status="confirmed").count(),
        "completed_bookings": bookings.filter(status="completed").count(),
        "favorite_services": request.user.favorite_services.select_related("category"),
    }
    return render(request, "djangoapp/customer_dashboard.html", context)


@login_required
def book_service(request):
    if request.method == "POST":
        form = BookingForm(request.POST, request.FILES)
        if form.is_valid():
            booking = form.save(commit=False)
            booking.customer = request.user
            booking.save()
            BookingStatusHistory.objects.create(
                booking=booking,
                status=booking.status,
                changed_by=request.user,
                note="Booking submitted by customer.",
            )
            messages.success(request, "Your booking has been placed successfully!")
            return redirect("djangoapp:booking_summary", booking_id=booking.booking_id)
    else:
        initial = {}
        service_id = request.GET.get("service")
        if service_id:
            initial["service"] = service_id
        initial["phone"] = request.user.phone
        initial["address"] = request.user.address
        form = BookingForm(initial=initial)

    response = render(request, "djangoapp/booking.html", {"form": form})
    if request.method == "GET":
        service_id = (request.GET.get("service") or "").strip()
        if valid_identifier("S", service_id) and Service.objects.filter(
            service_id=service_id, is_available=True
        ).exists():
            response = _record_recent_service_view(request, service_id, response)
    return response


def active_workers():
    return Worker.objects.filter(is_active=True)


@login_required
def booking_summary(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.select_related("service", "customer"),
        booking_id=booking_id,
        customer=request.user,
    )
    waiting_for_worker = (
        booking.status == "pending"
        and booking.assigned_worker_id is None
        and all(booking.conflicts_for_worker(pk) for pk in active_workers().values_list("pk", flat=True))
    )
    return render(request, "djangoapp/booking_summary.html", {
        "booking": booking, "waiting_for_worker": waiting_for_worker,
    })


@login_required
@never_cache
def my_bookings(request):
    bookings = (
        Booking.objects.filter(customer=request.user)
        .select_related("service", "assigned_worker")
        .order_by("-booking_date", "-booking_time")
    )
    return render(request, "djangoapp/my_bookings.html", {"bookings": bookings})


def lock_booking_for_update(booking_id, **filters):
    bookings = Booking.objects.filter(pk=booking_id, **filters)
    # SQLite acquires its writer lock on UPDATE, before the conflict reads.
    bookings.update(status=F("status"))
    return get_object_or_404(bookings.select_related("service"), pk=booking_id)


@login_required
@transaction.atomic
def edit_booking(request, booking_id):
    if request.method == "POST":
        booking = lock_booking_for_update(booking_id, customer=request.user)
    else:
        booking = get_object_or_404(Booking, booking_id=booking_id, customer=request.user)
    if booking.status != "pending":
        messages.error(request, "Only pending bookings can be edited.")
        return redirect("djangoapp:my_bookings")

    if request.method == "POST":
        form = BookingForm(request.POST, request.FILES, instance=booking)
        if form.is_valid():
            form.save()
            messages.success(request, "Your booking has been updated.")
            return redirect("djangoapp:my_bookings")
    else:
        form = BookingForm(instance=booking)

    return render(
        request, "djangoapp/edit_booking.html", {"form": form, "booking": booking}
    )


@require_POST
@login_required
@transaction.atomic
def cancel_booking(request, booking_id):
    booking = lock_booking_for_update(booking_id, customer=request.user)
    if booking.status == "pending":
        booking.status = "cancelled"
        booking.save()
        BookingStatusHistory.objects.create(
            booking=booking,
            status="cancelled",
            changed_by=request.user,
            note="Booking cancelled by customer.",
        )
        messages.success(request, "Your booking has been cancelled.")
    else:
        messages.error(request, "Only pending bookings can be cancelled.")
    return redirect("djangoapp:my_bookings")


@require_POST
@login_required
@transaction.atomic
def delete_booking(request, booking_id):
    booking = lock_booking_for_update(booking_id, customer=request.user)
    if booking.status == "pending":
        booking.delete()
        messages.success(request, "Your booking has been deleted.")
    else:
        messages.error(request, "Only pending bookings can be deleted.")
    return redirect("djangoapp:my_bookings")


@login_required
def profile(request):
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            user = form.save(commit=False)
            if form.cleaned_data.get("remove_profile_picture"):
                if user.profile_picture:
                    user.profile_picture.delete(save=False)
                user.profile_picture = None
                user.save()
                messages.success(request, "Your profile photograph has been removed.")
            else:
                user.save()
                messages.success(request, "Your profile has been updated.")
            return redirect("djangoapp:profile")
    else:
        form = ProfileForm(instance=request.user)
    if form.is_bound and not form.is_valid():
        mark_invalid_fields(form)
    return render(request, "djangoapp/profile.html", {"form": form})


# ---------------------------------------------------------------------------
# Admin area — role protected
# ---------------------------------------------------------------------------
@login_required
@admin_required
def admin_dashboard(request):
    context = {
        "total_customers": CustomUser.objects.filter(role="customer").count(),
        "total_services": Service.objects.count(),
        "total_bookings": Booking.objects.count(),
        "pending_bookings": Booking.objects.filter(status="pending").count(),
        "confirmed_bookings": Booking.objects.filter(status="confirmed").count(),
        "completed_bookings": Booking.objects.filter(status="completed").count(),
        "recent_bookings": Booking.objects.select_related(
            "customer", "service"
        ).order_by("-booking_date", "-booking_time")[:10],
    }
    return render(request, "djangoapp/admin_dashboard.html", context)


@require_safe
@never_cache
def health(request):
    """Check that Django can read the bookings table without exposing data."""
    try:
        Booking.objects.exists()
    except DatabaseError:
        return JsonResponse({"status": "unavailable", "message": "HOMEFIX database is unavailable."}, status=503)
    return JsonResponse({"status": "ok", "message": "HOMEFIX is running."})


def valid_booking_status(value):
    return value if value in dict(Booking.STATUS_CHOICES) else ""


def valid_booking_date(value):
    try:
        return parse_date(value) if value else None
    except ValueError:
        return None


def redirect_to_admin_bookings(request):
    selected = valid_booking_status(request.POST.get("booking_filter"))
    selected_date = valid_booking_date(request.POST.get("booking_date_filter"))
    query = {"status": selected} if selected else {}
    if selected_date:
        query["date"] = selected_date.isoformat()
    return redirect(reverse("djangoapp:admin_bookings", query=query))


@login_required
@admin_required
def admin_bookings(request):
    selected = valid_booking_status(request.GET.get("status"))
    selected_date = valid_booking_date(request.GET.get("date"))
    bookings = list(Booking.objects.select_related("customer", "service", "assigned_worker"))
    workers = list(active_workers().order_by("name", "worker_id"))
    active_assignments = {}
    for booking in bookings:
        if booking.assigned_worker_id and booking.status in Booking.ACTIVE_STATUSES:
            active_assignments.setdefault(booking.assigned_worker_id, []).append(booking)

    # Hidden bookings must still block overlapping assignments.
    visible_bookings = [
        b for b in bookings
        if (not selected or b.status == selected)
        and (not selected_date or b.booking_date == selected_date)
    ]
    for booking in visible_bookings:
        booking.worker_choices = []
        booking.can_assign_worker = booking.status in Booking.ASSIGNABLE_STATUSES
        if booking.can_assign_worker:
            booking.worker_choices = [
                (worker, any(
                    other.pk != booking.pk and booking.overlaps(other)
                    for other in active_assignments.get(worker.pk, ())
                ))
                for worker in workers
            ]
        booking.selected_worker_id = next(
            (worker.pk for worker, busy in booking.worker_choices
             if worker.pk == booking.assigned_worker_id and not busy),
            None,
        )
        booking.has_available_worker = any(not busy for _, busy in booking.worker_choices)

    return render(request, "djangoapp/admin_bookings.html", {
        "bookings": visible_bookings,
        "selected_status": selected,
        "selected_date": selected_date.isoformat() if selected_date else "",
        "status_choices": Booking.STATUS_CHOICES,
    })


@require_POST
@login_required
@admin_required
@transaction.atomic
def assign_booking_worker(request, booking_id):
    booking = lock_booking_for_update(booking_id)
    if booking.status not in Booking.ASSIGNABLE_STATUSES:
        messages.error(request, "Worker assignment can only change before work starts.")
        return redirect_to_admin_bookings(request)

    worker_id = request.POST.get("worker_id")
    if worker_id == "unassign":
        if booking.assigned_worker_id:
            booking.assigned_worker = None
            booking.save(update_fields=["assigned_worker"])
            messages.success(request, "Worker assignment removed.")
        return redirect_to_admin_bookings(request)

    worker = active_workers().filter(pk=worker_id).first()
    if not worker or booking.conflicts_for_worker(worker.pk):
        messages.error(request, "Choose a worker who is available for this booking.")
        return redirect_to_admin_bookings(request)

    booking.assigned_worker = worker
    booking.save(update_fields=["assigned_worker"])
    messages.success(request, "Worker assigned.")
    return redirect_to_admin_bookings(request)


@require_POST
@login_required
@admin_required
@transaction.atomic
def update_booking_status(request, booking_id):
    booking = lock_booking_for_update(booking_id)
    previous = booking.status
    form = BookingStatusForm(request.POST, instance=booking)
    if form.is_valid():
        booking.save(update_fields=["status"])
        if previous != booking.status:
            BookingStatusHistory.objects.create(
                booking=booking,
                status=booking.status,
                changed_by=request.user,
                note=f"Status changed from {previous} to {booking.status}.",
            )
        messages.success(request, "Booking status updated successfully.")
    else:
        for error in form.non_field_errors():
            messages.error(request, error)
    return redirect_to_admin_bookings(request)


@require_POST
@login_required
@admin_required
def admin_delete_booking(request, booking_id):
    get_object_or_404(Booking, booking_id=booking_id).delete()
    messages.success(request, "Booking deleted successfully.")
    return redirect_to_admin_bookings(request)


# Admin services CRUD
@login_required
@admin_required
def admin_services(request):
    service_list = Service.objects.select_related("category").order_by("name")
    return render(request, "djangoapp/admin_services.html", {"services": service_list})


@login_required
@admin_required
def add_service(request):
    if request.method == "POST":
        form = ServiceForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Service added successfully.")
            return redirect("djangoapp:admin_services")
    else:
        form = ServiceForm()
    return render(
        request, "djangoapp/service_form.html", {"form": form, "page_title": "Add New Service"}
    )


@login_required
@admin_required
@transaction.atomic
def edit_service(request, service_id):
    if request.method == "POST":
        # A duration change and an assignment must see each other's committed state.
        Service.objects.filter(pk=service_id).update(duration=F("duration"))
    service = get_object_or_404(Service, service_id=service_id)
    if request.method == "POST":
        form = ServiceForm(request.POST, request.FILES, instance=service)
        if form.is_valid():
            form.save()
            messages.success(request, "Service updated successfully.")
            return redirect("djangoapp:admin_services")
    else:
        form = ServiceForm(instance=service)
    return render(
        request, "djangoapp/service_form.html", {"form": form, "page_title": "Edit Service"}
    )


@require_POST
@login_required
@admin_required
def delete_service(request, service_id):
    try:
        get_object_or_404(Service, service_id=service_id).delete()
        messages.success(request, "Service deleted successfully.")
    except Exception:
        messages.error(request, "This service has existing bookings and cannot be deleted.")
    return redirect("djangoapp:admin_services")


# Admin category CRUD — simple table demo
@login_required
@admin_required
def admin_categories(request):
    categories = ServiceCategory.objects.all()
    return render(request, "djangoapp/admin_categories.html", {"categories": categories})


@login_required
@admin_required
def add_category(request):
    if request.method == "POST":
        form = ServiceCategoryForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Category added successfully.")
            return redirect("djangoapp:admin_categories")
    else:
        form = ServiceCategoryForm()
    return render(
        request, "djangoapp/category_form.html", {"form": form, "page_title": "Add New Category"}
    )


@login_required
@admin_required
def edit_category(request, category_id):
    category = get_object_or_404(ServiceCategory, category_id=category_id)
    if request.method == "POST":
        form = ServiceCategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            messages.success(request, "Category updated successfully.")
            return redirect("djangoapp:admin_categories")
    else:
        form = ServiceCategoryForm(instance=category)
    return render(
        request, "djangoapp/category_form.html", {"form": form, "page_title": "Edit Category"}
    )


@require_POST
@login_required
@admin_required
def delete_category(request, category_id):
    try:
        get_object_or_404(ServiceCategory, category_id=category_id).delete()
        messages.success(request, "Category deleted successfully.")
    except Exception:
        messages.error(request, "This category has services with bookings and cannot be deleted.")
    return redirect("djangoapp:admin_categories")


# ---------------------------------------------------------------------------
# File downloads
# ---------------------------------------------------------------------------
def inline_media(directory, filename):
    if filename in {".", ".."} or any(char in filename for char in "/\\:"):
        raise Http404("File not found")
    try:
        media_file = default_storage.open(f"{directory}/{filename}", "rb")
    except (FileNotFoundError, IsADirectoryError, PermissionError) as error:
        raise Http404("File not found") from error
    return FileResponse(media_file, filename=filename)


@require_safe
def public_service_image(request, filename):
    return inline_media("services", filename)


@require_safe
@never_cache
def profile_photo(request, filename):
    if not request.user.is_authenticated or request.user.profile_picture.name != f"profiles/{filename}":
        raise Http404("File not found")
    return inline_media("profiles", filename)


@login_required
def download_booking_document(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)
    if not is_admin(request.user) and booking.customer != request.user:
        raise Http404("File not found")
    if not booking.document:
        raise Http404("Document not found")
    return FileResponse(
        booking.document.open("rb"),
        as_attachment=True,
        filename=booking.document.name.split("/")[-1],
    )


@login_required
def download_profile_picture(request):
    if not request.user.profile_picture:
        raise Http404("Profile picture not found")
    return FileResponse(
        request.user.profile_picture.open("rb"),
        as_attachment=True,
        filename=request.user.profile_picture.name.split("/")[-1],
    )
