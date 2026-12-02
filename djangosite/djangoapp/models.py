from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.contrib.auth.models import AbstractUser
from django.db import models

from .identifiers import assign_new_primary_key, next_favorite_id, sync_identifier_sequence


class IdentifierSequence(models.Model):
    """Minimal persistent counter metadata used by identifier allocation.

    This table is runtime metadata, not one of the seven meaningful application
    tables. It stores only the next suffix for each identifier prefix and is
    never exposed through forms, templates or the custom admin area.
    """

    prefix = models.CharField(max_length=10, primary_key=True)
    next_value = models.PositiveIntegerField()

    class Meta:
        db_table = "homefix_identifier_sequence"
        ordering = ["prefix"]
        verbose_name = "identifier sequence"
        verbose_name_plural = "identifier sequences"

    def __str__(self):
        return "{} -> {}".format(self.prefix, self.next_value)


class CustomUser(AbstractUser):
    """Customer and administrator accounts."""

    ROLE_CHOICES = [
        ("customer", "Customer"),
        ("admin", "Administrator"),
    ]

    user_id = models.CharField(max_length=20, primary_key=True, editable=False)
    phone = models.CharField(max_length=10, blank=True)
    address = models.TextField(blank=True)
    profile_picture = models.ImageField(upload_to="profiles/", blank=True, null=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="customer")

    favorite_services = models.ManyToManyField(
        "djangoapp.Service",
        through="djangoapp.Favorite",
        through_fields=("customer", "service"),
        blank=True,
        related_name="favorited_by",
    )

    class Meta:
        ordering = ["username"]

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = "admin"
        prefix = "A" if self.role == "admin" else "C"
        assign_new_primary_key(self, prefix, kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.username


class Worker(models.Model):
    worker_id = models.CharField(max_length=20, primary_key=True, editable=False)
    name = models.CharField(max_length=150)
    phone = models.CharField(
        max_length=10,
        validators=[RegexValidator(r"\A[0-9]{10}\Z", "Enter a valid 10-digit phone number.")],
    )
    is_active = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        if self._state.adding and self.pk and self.pk.startswith("W"):
            sync_identifier_sequence("W", self.pk)
        assign_new_primary_key(self, "W", kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ServiceCategory(models.Model):
    category_id = models.CharField(max_length=20, primary_key=True, editable=False)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "service categories"
        ordering = ["name"]

    def save(self, *args, **kwargs):
        assign_new_primary_key(self, "CAT", kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Service(models.Model):
    service_id = models.CharField(max_length=20, primary_key=True, editable=False)
    name = models.CharField(max_length=150)
    category = models.ForeignKey(
        ServiceCategory,
        on_delete=models.CASCADE,
        related_name="services",
    )
    price = models.DecimalField(max_digits=10, decimal_places=2)
    duration = models.PositiveIntegerField(help_text="Estimated duration in minutes")
    description = models.TextField()
    image = models.ImageField(upload_to="services/", blank=True, null=True)
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gte=0),
                name="service_price_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(duration__gt=0),
                name="service_duration_positive",
            ),
        ]

    def clean(self):
        super().clean()
        if self._state.adding or not self.duration:
            return
        if not Service.objects.filter(pk=self.pk, duration__lt=self.duration).exists():
            return
        active_bookings = self.bookings.filter(
            status__in=Booking.ACTIVE_STATUSES, assigned_worker__isnull=False
        )
        for booking in active_bookings:
            booking.service = self
            if booking.conflicts_for_worker(booking.assigned_worker_id):
                raise ValidationError({
                    "duration": "This duration would create overlapping worker assignments."
                })

    def save(self, *args, **kwargs):
        assign_new_primary_key(self, "S", kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Booking(models.Model):
    ACTIVE_STATUSES = ("pending", "confirmed", "in_progress")
    ASSIGNABLE_STATUSES = ("pending", "confirmed")

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("in_progress", "In Progress"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
    ]

    booking_id = models.CharField(max_length=20, primary_key=True, editable=False)
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookings",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="bookings",
    )
    assigned_worker = models.ForeignKey(
        Worker,
        on_delete=models.SET_NULL,
        related_name="assigned_bookings",
        blank=True,
        null=True,
    )
    booking_date = models.DateField()
    booking_time = models.TimeField()
    address = models.TextField()
    phone = models.CharField(max_length=10)
    description = models.TextField(blank=True)
    document = models.FileField(upload_to="booking_documents/", blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")

    class Meta:
        ordering = ["-booking_date", "-booking_time"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "pending",
                        "confirmed",
                        "in_progress",
                        "completed",
                        "cancelled",
                    ]
                ),
                name="booking_status_valid",
            ),
        ]

    def scheduled_interval(self):
        start = datetime.combine(self.booking_date, self.booking_time)
        return start, start + timedelta(minutes=self.service.duration)

    def overlaps(self, other):
        start, end = self.scheduled_interval()
        other_start, other_end = other.scheduled_interval()
        return start < other_end and other_start < end

    def conflicts_for_worker(self, worker_id):
        if self.status not in self.ACTIVE_STATUSES:
            return False
        _, end = self.scheduled_interval()
        candidates = Booking.objects.filter(
            assigned_worker_id=worker_id,
            status__in=self.ACTIVE_STATUSES,
            booking_date__lte=end.date(),
        ).exclude(pk=self.pk).select_related("service")
        for candidate in candidates:
            if candidate.service_id == self.service_id:
                candidate.service = self.service
            if self.overlaps(candidate):
                return True
        return False

    def clean(self):
        super().clean()
        if (
            self.assigned_worker_id and self.service_id and self.booking_date and self.booking_time
            and self.conflicts_for_worker(self.assigned_worker_id)
        ):
            raise ValidationError("The assigned worker has an overlapping booking.")

    def save(self, *args, **kwargs):
        assign_new_primary_key(self, "B", kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.customer.username} - {self.service.name}"


class BookingStatusHistory(models.Model):
    """One row each time a booking changes status."""

    history_id = models.CharField(max_length=20, primary_key=True, editable=False)
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="history",
    )
    status = models.CharField(max_length=20, choices=Booking.STATUS_CHOICES)
    changed_at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="status_changes",
    )

    class Meta:
        ordering = ["-changed_at"]
        verbose_name_plural = "booking status history"

    def save(self, *args, **kwargs):
        assign_new_primary_key(self, "H", kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.booking_id} - {self.status}"


class Favorite(models.Model):
    """Explicit many-to-many relationship between customers and services."""

    favorite_id = models.CharField(
        max_length=20, primary_key=True, editable=False, default=next_favorite_id
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favorite_links",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.CASCADE,
        related_name="favorite_links",
    )

    class Meta:
        db_table = "djangoapp_favorite"
        ordering = ["favorite_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "service"],
                name="favorite_customer_service_unique",
            )
        ]

    def save(self, *args, **kwargs):
        assign_new_primary_key(self, "F", kwargs)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.customer_id} - {self.service_id}"
