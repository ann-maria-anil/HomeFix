import re
from datetime import datetime

from django import forms
from django.contrib.auth import authenticate, get_user_model, password_validation
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import Booking, Service, ServiceCategory

BOOKING_TIME_SLOTS = [
    ("09:00", "09:00 AM"),
    ("10:00", "10:00 AM"),
    ("11:00", "11:00 AM"),
    ("12:00", "12:00 PM"),
    ("13:00", "01:00 PM"),
    ("14:00", "02:00 PM"),
    ("15:00", "03:00 PM"),
    ("16:00", "04:00 PM"),
    ("17:00", "05:00 PM"),
    ("18:00", "06:00 PM"),
]
ALLOWED_BOOKING_TIMES = {value for value, _ in BOOKING_TIME_SLOTS}
BOOKING_TIME_LABELS = dict(BOOKING_TIME_SLOTS)
PHONE_PATTERN = re.compile(r"^\d{10}$")

User = get_user_model()


def validate_phone(value):
    """Require exactly ten digits while preserving leading zeroes as text."""
    if value in (None, ""):
        return value
    text = str(value).strip()
    if not PHONE_PATTERN.fullmatch(text):
        raise ValidationError("Enter a valid 10-digit phone number.")
    return text


def validate_address(value):
    """Require a meaningful address after trimming outer whitespace."""
    if value in (None, ""):
        return value
    text = str(value).strip()
    if len(text) < 10:
        raise ValidationError("Address must contain at least 10 characters.")
    return text


def validate_unique_email(instance, value):
    """Reject duplicate email addresses without flagging the current user."""
    if value:
        queryset = User.objects.filter(email__iexact=value)
        if instance and instance.pk:
            queryset = queryset.exclude(pk=instance.pk)
        if queryset.exists():
            raise ValidationError("An account with this email address already exists.")
    return value


def booking_time_value(value):
    if value in (None, ""):
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    text = str(value).strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(text, fmt).strftime("%H:%M")
        except ValueError:
            continue
    return text


def form_error_summary(form):
    """Return an ordered, de-duplicated summary for a bound invalid form."""
    messages = []
    for error in form.non_field_errors():
        text = str(error)
        if text not in messages:
            messages.append(text)
    for name in form.fields:
        for error in form.errors.get(name, []):
            text = str(error)
            if text not in messages:
                messages.append(text)
    required_only = bool(messages) and all(
        message.endswith("is required.") or message == "Please confirm your password."
        for message in messages
    )
    heading = (
        "Please complete the following fields."
        if required_only
        else "Please correct the following details."
    )
    return heading, messages


def mark_invalid_fields(form):
    """Add accessible error state to fields that failed server validation."""
    for name, field in form.fields.items():
        if name not in form.errors:
            continue
        attrs = field.widget.attrs
        classes = attrs.get("class", "").split()
        if "field-invalid" not in classes:
            classes.append("field-invalid")
        attrs["class"] = " ".join(classes)
        attrs["aria-invalid"] = "true"
        described = attrs.get("aria-describedby", "").split()
        error_id = "error_{}".format(name)
        if error_id not in described:
            described.append(error_id)
        attrs["aria-describedby"] = " ".join(described)


class StyledFormMixin:
    """Apply consistent form-control styling to every field."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, (forms.RadioSelect, forms.CheckboxSelectMultiple)):
                if field.help_text:
                    field.widget.attrs.setdefault("aria-describedby", f"hint_{name}")
                continue
            classes = field.widget.attrs.get("class", "").split()
            if "form-control" not in classes:
                classes.append("form-control")
            field.widget.attrs["class"] = " ".join(classes)
            if field.help_text:
                field.widget.attrs.setdefault("aria-describedby", f"hint_{name}")


class SignupForm(StyledFormMixin, UserCreationForm):
    first_name = forms.CharField(
        required=True,
        error_messages={"required": "First name is required."},
    )
    last_name = forms.CharField(required=False)
    username = forms.CharField(
        max_length=150,
        required=True,
        validators=[
            UnicodeUsernameValidator(
                message="Enter a valid username using only letters, numbers and @/./+/-/_ characters."
            )
        ],
        error_messages={
            "required": "Username is required.",
            "max_length": "Username must be at most 150 characters.",
        },
    )
    phone = forms.CharField(
        max_length=10,
        required=True,
        error_messages={
            "required": "Phone number is required.",
            "max_length": "Enter a valid 10-digit phone number.",
        },
    )
    email = forms.EmailField(
        required=True,
        error_messages={
            "required": "Email address is required.",
            "invalid": "Enter a valid email address.",
        },
    )
    address = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={"rows": 3}),
        error_messages={"required": "Address is required."},
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        error_messages={"required": "Password is required."},
    )
    password2 = forms.CharField(
        label="Password confirmation",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        error_messages={"required": "Please confirm your password."},
    )

    class Meta:
        model = User
        fields = [
            "username", "first_name", "last_name", "email", "phone", "address",
        ]
        error_messages = {
            "username": {"unique": "This username is already taken."},
            "email": {"unique": "An account with this email address already exists."},
            "phone": {"max_length": "Enter a valid 10-digit phone number."},
        }

    def validate_unique(self):
        # Username and email uniqueness are handled in clean_username() and
        # clean_email() so the UI shows one approved message per problem.
        return

    def clean_username(self):
        username = self.cleaned_data.get("username", "").strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("This username is already taken.", code="unique")
        return username

    def clean_email(self):
        return validate_unique_email(self.instance, self.cleaned_data.get("email"))

    def clean_phone(self):
        return validate_phone(self.cleaned_data.get("phone"))

    def clean_address(self):
        return validate_address(self.cleaned_data.get("address"))

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise ValidationError("Passwords do not match.", code="password_mismatch")
        return password2

    def validate_password_for_user(self, user, password_field_name="password1"):
        """Attach strength errors to the password field, not its confirmation."""
        password = self.cleaned_data.get(password_field_name)
        if password:
            try:
                password_validation.validate_password(password, user)
            except ValidationError as error:
                self.add_error(password_field_name, error)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = "customer"
        if commit:
            user.save()
        return user


class ProfileForm(StyledFormMixin, forms.ModelForm):
    first_name = forms.CharField(
        required=True,
        error_messages={"required": "First name is required."},
    )
    last_name = forms.CharField(required=False)
    email = forms.EmailField(
        required=True,
        error_messages={
            "required": "Email address is required.",
            "invalid": "Enter a valid email address.",
        },
    )
    phone = forms.CharField(
        max_length=10,
        required=True,
        error_messages={
            "required": "Phone number is required.",
            "max_length": "Enter a valid 10-digit phone number.",
        },
    )
    address = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={"rows": 3}),
        error_messages={"required": "Address is required."},
    )
    remove_profile_picture = forms.BooleanField(
        required=False,
        label="Remove current photograph",
        help_text="Check this and save changes to remove your current profile photograph.",
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "address", "profile_picture"]
        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
            "profile_picture": forms.FileInput(attrs={"accept": "image/*"}),
        }
        error_messages = {
            "email": {"unique": "An account with this email address already exists."},
            "phone": {"max_length": "Enter a valid 10-digit phone number."},
        }

    def validate_unique(self):
        return

    def clean_email(self):
        return validate_unique_email(self.instance, self.cleaned_data.get("email"))

    def clean_phone(self):
        return validate_phone(self.cleaned_data.get("phone"))

    def clean_address(self):
        return validate_address(self.cleaned_data.get("address"))


class LoginForm(StyledFormMixin, forms.Form):
    username = forms.CharField(
        widget=forms.TextInput(
            attrs={"placeholder": "Enter your username", "autocomplete": "username"}
        ),
        error_messages={"required": "Username is required."},
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter your password",
                "autocomplete": "current-password",
            }
        ),
        error_messages={"required": "Password is required."},
    )

    def __init__(self, request, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        username = cleaned_data.get("username")
        password = cleaned_data.get("password")
        if username and password:
            self.user_cache = authenticate(
                self.request, username=username, password=password
            )
            if self.user_cache is None:
                raise ValidationError(
                    "Incorrect username or password.", code="invalid_login"
                )
        return cleaned_data


class BookingForm(StyledFormMixin, forms.ModelForm):
    booking_time = forms.TypedChoiceField(
        choices=BOOKING_TIME_SLOTS,
        coerce=lambda value: datetime.strptime(value, "%H:%M").time(),
        empty_value=None,
        label="Preferred Time",
        widget=forms.RadioSelect,
        error_messages={
            "required": "Please select a preferred time slot.",
            "invalid_choice": "Please select a valid preferred time slot.",
        },
    )

    class Meta:
        model = Booking
        fields = [
            "service", "booking_date", "booking_time", "phone",
            "address", "description", "document",
        ]
        widgets = {
            "booking_date": forms.DateInput(attrs={"type": "date"}),
            "address": forms.Textarea(attrs={"rows": 3}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }
        error_messages = {
            "phone": {
                "required": "Phone number is required.",
                "max_length": "Enter a valid 10-digit phone number.",
            },
            "address": {"required": "Address is required."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = Service.objects.filter(is_available=True)
        self.fields["service"].label_from_instance = (
            lambda obj: f"{obj.name} - Rs {obj.price}"
        )
        self.original_booking_time = booking_time_value(
            getattr(self.instance, "booking_time", None)
        )
        if self.instance and self.instance.pk:
            self.initial["booking_time"] = self.original_booking_time
        if self.original_booking_time and self.original_booking_time not in ALLOWED_BOOKING_TIMES:
            self.fields["booking_time"].choices = [
                (
                    self.original_booking_time,
                    BOOKING_TIME_LABELS.get(
                        self.original_booking_time,
                        datetime.strptime(self.original_booking_time, "%H:%M").strftime("%I:%M %p").lstrip("0"),
                    ),
                )
            ] + list(BOOKING_TIME_SLOTS)
            self.fields["booking_time"].help_text = (
                "This booking keeps its original time. If you change the appointment time, please select a new approved slot."
            )
        else:
            self.fields["booking_time"].help_text = (
                "Preferred appointment start times. Availability is confirmed by our team."
            )

    def clean_phone(self):
        return validate_phone(self.cleaned_data.get("phone"))

    def clean_address(self):
        return validate_address(self.cleaned_data.get("address"))

    def clean_booking_date(self):
        booking_date = self.cleaned_data["booking_date"]
        if self.instance and self.instance.pk and booking_date == self.instance.booking_date:
            return booking_date
        if booking_date < timezone.localdate():
            raise ValidationError("Please select today or a future date.")
        return booking_date

    def clean(self):
        cleaned_data = super().clean()
        booking_date = cleaned_data.get("booking_date")
        booking_time = cleaned_data.get("booking_time")
        if not booking_date or not booking_time:
            return cleaned_data

        selected = booking_time_value(booking_time)
        original = self.original_booking_time
        is_existing_unchanged = bool(self.instance and self.instance.pk and original and selected == original)

        if selected not in ALLOWED_BOOKING_TIMES and not is_existing_unchanged:
            self.add_error("booking_time", "Please select a valid preferred time slot.")
            return cleaned_data

        # Rescheduling by changing date or time requires an approved slot.
        if self.instance and self.instance.pk and original and original not in ALLOWED_BOOKING_TIMES:
            original_date = self.instance.booking_date
            if booking_date != original_date or selected != original:
                if selected not in ALLOWED_BOOKING_TIMES:
                    self.add_error("booking_time", "Rescheduling requires a valid approved appointment time.")
                    return cleaned_data

        if is_existing_unchanged and booking_date == getattr(self.instance, "booking_date", None):
            return cleaned_data

        now = timezone.localtime() if timezone.is_aware(timezone.now()) else timezone.now()
        if booking_date == now.date() and booking_time <= now.time():
            self.add_error("booking_time", "Please select a time slot that has not already passed today.")
        return cleaned_data


class ServiceForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Service
        fields = [
            "category", "name", "description", "price", "duration",
            "image", "is_available",
        ]


class ServiceCategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = ServiceCategory
        fields = ["name", "description"]


class BookingStatusForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Booking
        fields = ["status"]
