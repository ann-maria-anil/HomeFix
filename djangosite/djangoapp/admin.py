from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.core.exceptions import ValidationError

from .forms import BookingForm, validate_address, validate_phone, validate_unique_email
from .models import Booking, BookingStatusHistory, CustomUser, Favorite, Service, ServiceCategory, Worker


class AccountChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = CustomUser

    def clean_username(self):
        username = self.cleaned_data["username"]
        if CustomUser.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise ValidationError("This username is already taken.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"]
        return validate_unique_email(self.instance, email) if "email" in self.changed_data else email

    def clean_phone(self):
        phone = self.cleaned_data["phone"]
        return validate_phone(phone) if "phone" in self.changed_data else phone

    def clean_address(self):
        address = self.cleaned_data["address"]
        return validate_address(address) if "address" in self.changed_data else address


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    form = AccountChangeForm
    readonly_fields = ("user_id",)
    fieldsets = (
        (None, {"fields": ("user_id", "username", "password")}),
        ("Account details", {"fields": (
            "first_name", "last_name", "email", "phone", "address", "profile_picture", "role",
        )}),
        *UserAdmin.fieldsets[2:],
    )
    list_display = ("user_id", "username", "get_full_name", "email", "role", "is_staff", "is_active")
    list_filter = ("role", "is_staff", "is_active")
    search_fields = ("=user_id", "username", "email", "first_name", "last_name")

    @admin.display(description="Full name", ordering="first_name")
    def get_full_name(self, user):
        return user.get_full_name()


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("category_id", "name", "description")
    list_filter = ("name",)
    search_fields = ("=category_id", "name", "description")


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("service_id", "name", "category", "price", "duration", "is_available")
    list_filter = ("category", "is_available")
    search_fields = ("=service_id", "name", "description", "category__name")


class CustomerChoicesMixin:
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "customer":
            kwargs["queryset"] = CustomUser.objects.filter(role="customer")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class AdminBookingForm(BookingForm):
    class Meta(BookingForm.Meta):
        fields = ["customer", *BookingForm.Meta.fields, "status"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.service_id:
            current = Service.objects.filter(pk=self.instance.service_id)
            self.fields["service"].queryset = self.fields["service"].queryset | current


@admin.register(Booking)
class BookingAdmin(CustomerChoicesMixin, admin.ModelAdmin):
    form = AdminBookingForm
    readonly_fields = ("booking_id", "worker_details")
    exclude = ("assigned_worker",)
    list_display = ("booking_id", "customer_details", "service_details", "worker_details",
                    "booking_date", "booking_time", "status")
    list_filter = ("status", "booking_date", ("assigned_worker", admin.RelatedOnlyFieldListFilter))
    list_select_related = ("customer", "service", "assigned_worker")
    search_fields = (
        "=booking_id", "=customer__user_id", "customer__username", "customer__first_name",
        "customer__last_name", "=service__service_id", "service__name",
        "=assigned_worker__worker_id", "assigned_worker__name", "phone",
    )

    @admin.display(description="Customer", ordering="customer__username")
    def customer_details(self, booking):
        return f"{booking.customer_id} — {booking.customer.get_full_name() or booking.customer.username}"

    @admin.display(description="Service", ordering="service__name")
    def service_details(self, booking):
        return f"{booking.service_id} — {booking.service.name}"

    @admin.display(description="Assigned worker", ordering="assigned_worker__name")
    def worker_details(self, booking):
        if booking and booking.assigned_worker_id:
            return f"{booking.assigned_worker_id} — {booking.assigned_worker.name}"
        return "Unassigned"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change or "status" in form.changed_data:
            BookingStatusHistory.objects.create(
                booking=obj, status=obj.status, changed_by=request.user,
                note="Booking status recorded in Django Admin." if change else "Booking created in Django Admin.",
            )


@admin.register(BookingStatusHistory)
class BookingStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("history_id", "booking", "status", "changed_by", "changed_at")
    list_filter = ("status", "changed_at")
    list_select_related = ("booking__customer", "booking__service", "changed_by")
    search_fields = ("=history_id", "=booking__booking_id", "changed_by__username", "note")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Favorite)
class FavoriteAdmin(CustomerChoicesMixin, admin.ModelAdmin):
    readonly_fields = ("favorite_id",)
    list_display = ("favorite_id", "customer", "service")
    list_filter = ("service__category",)
    list_select_related = ("customer", "service")
    search_fields = ("=favorite_id", "=customer__user_id", "customer__username",
                     "=service__service_id", "service__name")


@admin.register(Worker)
class WorkerAdmin(admin.ModelAdmin):
    readonly_fields = ("worker_id",)
    list_display = ("worker_id", "name", "phone", "is_active")
    list_filter = ("is_active",)
    search_fields = ("=worker_id", "name", "phone")
    actions = None

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and (
            obj is None or not obj.assigned_bookings.exists()
        )
