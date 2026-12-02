
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import BACKEND_SESSION_KEY, authenticate
from django.db import DatabaseError, close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Booking, BookingStatusHistory, CustomUser, Favorite, Service, ServiceCategory, Worker


def route(name, *args):
    return reverse("djangoapp:" + name, args=args)


class BookingData:
    def create_accounts_and_services(self):
        self.admin = CustomUser.objects.create_superuser("site-admin", password="admin-test-only")
        self.customer = CustomUser.objects.create_user("customer", password="customer-test-only")
        self.worker = Worker.objects.create(name="Taylor", phone="0000000001")
        self.service = self.make_service("Cleaning", "Deep clean")
        self.other_service = self.make_service("Repairs", "Repair")
        self.day = timezone.localdate() + timedelta(days=2)

    def make_service(self, category_name, service_name):
        category = ServiceCategory.objects.create(name=category_name)
        return Service.objects.create(name=service_name, category=category, price=100, duration=60)

    def booking(self, hour=9, **changes):
        fields = {
            "customer": self.customer, "service": self.service,
            "booking_date": self.day, "booking_time": time(hour),
            "address": "123 Test Street", "phone": "9876543210",
        }
        fields.update(changes)
        return Booking.objects.create(**fields)

    def assign(self, client, booking, worker):
        return client.post(route("assign_booking_worker", booking.pk), {"worker_id": worker.pk})


class RecoveryTests(BookingData, TestCase):
    def setUp(self):
        self.create_accounts_and_services()
        self.site_admin = Client()
        self.site_admin.force_login(self.admin)
        self.client.force_login(self.customer)

    def test_customer_worker_column_tracks_create_assign_replace_and_remove(self):
        response = self.client.post(route("book_service"), {
            "service": self.service.pk, "booking_date": self.day.isoformat(),
            "booking_time": "09:00", "address": "123 Sample Street", "phone": "9876543210",
        })
        booking = Booking.objects.get(customer=self.customer)
        self.assertRedirects(response, route("booking_summary", booking.pk), fetch_redirect_response=False)
        own_url = route("my_bookings")
        self.assertContains(self.client.get(own_url), "To be assigned")
        self.assign(self.site_admin, booking, self.worker)
        self.assertContains(self.client.get(own_url), self.worker.name)

        other_worker = Worker.objects.create(name="Replacement worker", phone="9876543211")
        self.assign(self.site_admin, booking, other_worker)
        self.assertNotContains(self.client.get(own_url), self.worker.name)
        self.assertContains(self.client.get(own_url), other_worker.name)

        url = route("assign_booking_worker", booking.pk)
        self.assertEqual(self.client.post(url, {"worker_id": "unassign"}).status_code, 403)
        self.assertEqual(self.site_admin.post(url, {"worker_id": "unassign"}).status_code, 302)
        booking.refresh_from_db()
        self.assertIsNone(booking.assigned_worker_id)
        self.assertEqual(booking.status, "pending")
        self.assertContains(self.client.get(own_url), "To be assigned")
        self.assertNotContains(self.client.get(own_url), other_worker.name)

        other_customer = Client()
        other_customer.force_login(CustomUser.objects.create_user("other-customer"))
        self.assertNotContains(other_customer.get(own_url), booking.pk)
        self.assertEqual(other_customer.get(route("booking_summary", booking.pk)).status_code, 404)

    def test_customer_titles_use_brand_only(self):
        for page in ("home", "services", "book_service", "my_bookings", "profile"):
            self.assertContains(self.client.get(route(page)), "<title>HOMEFIX</title>", html=True)
        for page in ("login", "signup"):
            self.assertContains(Client().get(route(page)), "<title>HOMEFIX</title>", html=True)
        self.assertContains(self.site_admin.get(route("admin_bookings")), "<title>HOMEFIX</title>", html=True)

    def test_home_category_links_use_existing_services_filter(self):
        home = self.client.get(route("home"))
        for service, excluded in [(self.service, self.other_service), (self.other_service, self.service)]:
            category = service.category
            url = route("services") + "?category=" + category.pk
            self.assertContains(home, f'href="{url}"')
            self.assertContains(home, f'aria-label="Browse {category.name} services"')
            page = self.client.get(url)
            self.assertEqual(page.context["selected_category_id"], category.pk)
            self.assertContains(page, f'data-service-id="{service.pk}"')
            self.assertNotContains(page, f'data-service-id="{excluded.pk}"')
            self.assertContains(page, f'<option value="{category.pk}" selected>{category.name}</option>', html=True)

    def test_no_favicon_declared_and_browser_fallback_is_empty(self):
        self.assertNotContains(self.client.get(route("home")), 'rel="icon"')
        fallback = self.client.get("/favicon.ico")
        self.assertEqual(fallback.status_code, 204)
        self.assertEqual(fallback.content, b"")

    def test_status_filter_keeps_hidden_bookings_in_availability_check(self):
        confirmed = self.booking(status="confirmed", assigned_worker=self.worker)
        pending = self.booking()
        url = route("admin_bookings")
        response = self.site_admin.get(url, {"status": "pending"})
        self.assertEqual(response.context["bookings"], [pending])
        self.assertEqual(response.context["bookings"][0].worker_choices, [(self.worker, True)])
        self.assertEqual(self.site_admin.get(url, {"status": "confirmed"}).context["bookings"], [confirmed])
        self.assertEqual(len(self.site_admin.get(url, {"status": "invalid"}).context["bookings"]), 2)
        self.assertContains(self.site_admin.get(url, {"status": "completed"}), "No bookings match this status.")
        rejected = self.site_admin.post(route("assign_booking_worker", pending.pk), {
            "worker_id": self.worker.pk, "booking_filter": "pending",
        })
        self.assertRedirects(rejected, url + "?status=pending", fetch_redirect_response=False)
        pending.refresh_from_db()
        self.assertIsNone(pending.assigned_worker_id)

    def test_booking_date_filter_combines_with_status_and_keeps_overnight_conflicts(self):
        earlier = self.booking(23, booking_time=time(23, 30), status="confirmed", assigned_worker=self.worker)
        next_day = self.day + timedelta(days=1)
        pending = self.booking(0, booking_date=next_day)
        confirmed = self.booking(9, booking_date=next_day, status="confirmed")
        url = route("admin_bookings")
        date = next_day.isoformat()

        date_only = self.site_admin.get(url, {"date": date})
        self.assertCountEqual(date_only.context["bookings"], [pending, confirmed])
        combined = self.site_admin.get(url, {"date": date, "status": "pending"})
        self.assertEqual(combined.context["bookings"], [pending])
        self.assertEqual(combined.context["bookings"][0].worker_choices, [(self.worker, True)])
        self.assertCountEqual(self.site_admin.get(url, {"date": "2026-02-30"}).context["bookings"],
                              [earlier, pending, confirmed])

        response = self.site_admin.post(route("assign_booking_worker", pending.pk), {
            "worker_id": self.worker.pk, "booking_filter": "pending", "booking_date_filter": date,
        })
        self.assertRedirects(response, f"{url}?status=pending&date={date}", fetch_redirect_response=False)
        pending.refresh_from_db()
        self.assertIsNone(pending.assigned_worker_id)

    def test_pool_tracks_add_rename_deactivate_delete_and_preserves_identifiers(self):
        booking = self.booking()
        url = route("admin_bookings")
        added = Worker.objects.create(name="Morgan", phone="0000000002")
        extras = [
            Worker.objects.create(name=f"Extra worker {index}", phone="0000000003")
            for index in range(6)
        ]
        page = self.site_admin.get(url)
        self.assertContains(page, "Morgan")
        self.assertEqual(len(page.context["bookings"][0].worker_choices), 8)
        self.assign(self.site_admin, booking, added)
        added.name = "Morgan Updated"
        added.save(update_fields=["name"])
        self.assertContains(self.site_admin.get(url), "Morgan Updated")
        added.is_active = False
        added.save(update_fields=["is_active"])
        self.assertNotContains(self.site_admin.get(url), f'value="{added.pk}"')
        self.assign(self.site_admin, booking, self.worker)
        self.assign(self.site_admin, booking, added)
        booking.refresh_from_db()
        self.assertEqual(booking.assigned_worker_id, self.worker.pk)
        original_id = self.worker.pk
        self.worker.delete()
        booking.refresh_from_db()
        self.assertIsNone(booking.assigned_worker_id)
        self.assertNotContains(self.site_admin.get(url), f'value="{original_id}"')
        newer = Worker.objects.create(name="New worker", phone="0000000004")
        self.assertGreater(int(newer.pk[1:]), int(extras[-1].pk[1:]))

    def test_assignment_conflicts_are_cross_category_and_keep_status(self):
        first = self.booking(23, booking_time=time(23, 30))
        overlapping = self.booking(
            0, booking_date=self.day + timedelta(days=1), service=self.other_service,
        )
        later = self.booking(
            0, booking_time=time(0, 30), booking_date=self.day + timedelta(days=1),
            service=self.other_service,
        )
        self.assertEqual(self.assign(self.site_admin, first, self.worker).status_code, 302)
        first.refresh_from_db()
        self.assertEqual((first.assigned_worker_id, first.status), (self.worker.pk, "pending"))
        self.assertContains(self.site_admin.get(route("admin_bookings")), "(unavailable)")
        for booking, expected in [(overlapping, None), (later, self.worker.pk)]:
            self.assign(self.site_admin, booking, self.worker)
            booking.refresh_from_db()
            self.assertEqual(booking.assigned_worker_id, expected)
        self.assertEqual(BookingStatusHistory.objects.count(), 0)

    def test_checkout_waits_without_an_available_worker_then_admin_assigns(self):
        self.booking(9, assigned_worker=self.worker)
        response = self.client.post(route("book_service"), {
            "service": self.other_service.pk, "booking_date": self.day.isoformat(),
            "booking_time": "09:00", "address": "123 Test Street", "phone": "9876543210",
        }, follow=True)
        self.assertContains(response, "A worker will be assigned soon.")
        booking = Booking.objects.get(service=self.other_service)
        self.assertEqual((booking.status, booking.assigned_worker_id), ("pending", None))
        added = Worker.objects.create(name="Later worker", phone="0000000005")
        self.assign(self.site_admin, booking, added)
        booking.refresh_from_db()
        self.assertEqual((booking.status, booking.assigned_worker_id), ("pending", added.pk))

    def test_completed_and_cancelled_do_not_block_but_reactivation_checks_conflicts(self):
        archived = self.booking(assigned_worker=self.worker, status="completed")
        self.booking(assigned_worker=self.worker, status="cancelled")
        current = self.booking()
        self.assign(self.site_admin, current, self.worker)
        current.refresh_from_db()
        self.assertEqual(current.assigned_worker_id, self.worker.pk)
        self.site_admin.post(route("update_booking_status", archived.pk), {"status": "confirmed"})
        archived.refresh_from_db()
        self.assertEqual(archived.status, "completed")

    def test_interval_availability_matrix(self):
        first = self.booking(9, assigned_worker=self.worker)
        scenarios = [
            ("identical start", time(9), 20, 0, True),
            ("fully inside", time(9, 10), 20, 0, True),
            ("fully covers", time(8, 50), 90, 0, True),
            ("overlaps beginning", time(8, 45), 30, 0, True),
            ("overlaps end", time(9, 50), 30, 0, True),
            ("ends at start", time(8, 30), 30, 0, False),
            ("starts at end", time(10), 30, 0, False),
            ("later same day", time(13), 30, 0, False),
            ("different date", time(9), 30, 1, False),
        ]
        for name, start, duration, day_offset, expected in scenarios:
            with self.subTest(name=name):
                self.other_service.duration = duration
                candidate = Booking(
                    service=self.other_service, booking_date=self.day + timedelta(days=day_offset),
                    booking_time=start, status="pending",
                )
                self.assertEqual(candidate.conflicts_for_worker(self.worker.pk), expected)
        first.status = "cancelled"
        first.save(update_fields=["status"])
        candidate.booking_date = self.day
        self.assertFalse(candidate.conflicts_for_worker(self.worker.pk))

    def test_customer_edit_cannot_create_a_worker_conflict(self):
        self.booking(9, assigned_worker=self.worker)
        moving = self.booking(11, assigned_worker=self.worker, service=self.other_service)
        result = self.client.post(route("edit_booking", moving.pk), {
            "service": self.other_service.pk, "booking_date": self.day.isoformat(),
            "booking_time": "09:00", "address": "123 Test Street", "phone": "9876543210",
        })
        self.assertContains(result, "The assigned worker has an overlapping booking.")
        moving.refresh_from_db()
        self.assertEqual(moving.booking_time, time(11))

    def test_extending_service_duration_cannot_create_a_worker_conflict(self):
        self.booking(9, assigned_worker=self.worker)
        self.booking(10, assigned_worker=self.worker)
        service = self.service
        result = self.site_admin.post(route("edit_service", service.pk), {
            "category": service.category_id, "name": service.name,
            "price": "100.00", "duration": "90", "description": "Test service",
            "is_available": "on",
        })
        self.assertContains(result, "This duration would create overlapping worker assignments.")
        service.refresh_from_db()
        self.assertEqual(service.duration, 60)

    def test_assignment_is_admin_post_with_csrf(self):
        booking = self.booking()
        self.assertEqual(self.assign(self.client, booking, self.worker).status_code, 403)
        self.assertEqual(self.site_admin.get(route("assign_booking_worker", booking.pk)).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.admin)
        self.assertEqual(self.assign(strict, booking, self.worker).status_code, 403)

    def test_workers_have_no_login_and_customer_and_admin_logins_still_work(self):
        self.assertIsNone(authenticate(username=self.worker.pk, password="worker-test-password"))
        guest = Client()
        for url in (route("login"), reverse("admin:login")):
            guest.post(url, {"username": self.worker.pk, "password": "worker-test-password"})
            self.assertNotIn("_auth_user_id", guest.session)
        for url in ("/worker-dashboard/", "/admin-workers/", "/add-worker/"):
            self.assertEqual(guest.get(url).status_code, 404)
        self.assertRedirects(
            guest.post(route("login"), {"username": self.customer.username, "password": "customer-test-only"}),
            route("dashboard"),
        )
        admin = Client()
        self.assertRedirects(
            admin.post(route("login"), {"username": self.admin.username, "password": "admin-test-only"}),
            route("admin_dashboard"),
        )
        django_admin = Client()
        self.assertRedirects(
            django_admin.post(reverse("admin:login"), {
                "username": self.admin.username, "password": "admin-test-only",
                "next": reverse("admin:index"),
            }),
            reverse("admin:index"),
        )
        self.assertEqual(django_admin.get("/admin/djangoapp/worker/").status_code, 200)

    def test_legacy_customer_sessions_are_preserved(self):
        guest = Client()
        guest.force_login(self.customer, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(guest.get(route("dashboard")).status_code, 200)
        self.assertEqual(guest.session[BACKEND_SESSION_KEY], "djangoapp.auth.HomeFixBackend")

    def test_customer_delete_only_own_pending_booking(self):
        pending = self.booking()
        protected = [self.booking(status=status) for status in ("confirmed", "in_progress", "completed")]
        others = self.booking(customer=self.admin)
        BookingStatusHistory.objects.create(
            booking=pending, changed_by=self.customer, status="pending", note="Submitted",
        )
        table = self.client.get(route("my_bookings"))
        self.assertContains(table, route("delete_booking", pending.pk), count=1)
        self.assertContains(table, route("edit_booking", pending.pk), count=1)
        self.assertNotContains(table, route("cancel_booking", pending.pk))
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.customer)
        self.assertEqual(csrf_client.post(route("delete_booking", pending.pk)).status_code, 403)
        self.assertEqual(self.client.get(route("delete_booking", pending.pk)).status_code, 405)
        self.assertEqual(self.client.post(route("delete_booking", others.pk)).status_code, 404)
        for booking in protected:
            self.client.post(route("delete_booking", booking.pk))
            self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        self.client.post(route("delete_booking", pending.pk))
        self.assertFalse(Booking.objects.filter(pk=pending.pk).exists())
        self.assertFalse(BookingStatusHistory.objects.exists())

    def test_know_more_alone_records_recently_viewed(self):
        result = self.client.get(route("service_detail_json", self.service.pk))
        self.assertEqual(result.status_code, 200)
        profile = self.client.get(route("profile"))
        self.assertContains(profile, self.service.name)
        self.assertNotContains(profile, "Book again")

    @override_settings(CSRF_COOKIE_NAME="custom_csrf_cookie", CSRF_COOKIE_HTTPONLY=True)
    def test_record_view_accepts_rendered_token_but_rejects_missing_header(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.customer)
        page = client.get(route("services"))
        token = re.search(r'data-record-view-csrf="([a-zA-Z0-9]{64})"', page.content.decode())[1]
        self.assertTrue(client.cookies["custom_csrf_cookie"]["httponly"])
        url = route("record_service_view", self.service.pk)
        self.assertEqual(client.post(url, {"view_sequence": "1"}).status_code, 403)
        response = client.post(url, {"view_sequence": "1"}, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        self.assertIn(f"homefix_recent_v2_{self.customer.pk}", response.cookies)

    def test_media_serves_service_images_but_keeps_uploads_private(self):
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            for name in ("services/photo.jpg", "profiles/avatar.jpg", "booking_documents/note.txt"):
                target = Path(media) / name
                target.parent.mkdir()
                target.write_bytes(b"isolated file")
            self.customer.profile_picture = "profiles/avatar.jpg"
            self.customer.save(update_fields=["profile_picture"])
            booking = self.booking(document="booking_documents/note.txt")

            guest = Client()
            public = guest.get("/media/services/photo.jpg")
            self.assertEqual(public.status_code, 200)
            self.assertEqual(b"".join(public.streaming_content), b"isolated file")
            self.assertEqual(guest.get("/media/profiles/avatar.jpg").status_code, 404)
            self.assertEqual(self.site_admin.get("/media/profiles/avatar.jpg").status_code, 404)
            avatar = self.client.get("/media/profiles/avatar.jpg")
            self.assertEqual(avatar.status_code, 200)
            self.assertEqual(b"".join(avatar.streaming_content), b"isolated file")
            self.assertEqual(self.client.get("/media/booking_documents/note.txt").status_code, 404)
            download = self.client.get(route("download_booking_document", booking.pk))
            self.assertEqual(download.status_code, 200)
            self.assertEqual(b"".join(download.streaming_content), b"isolated file")


class BuiltInAdminTests(BookingData, TestCase):
    def setUp(self):
        self.create_accounts_and_services()
        self.client.force_login(self.admin)

    def test_seven_changelists_and_booking_details(self):
        booking = self.booking(assigned_worker=self.worker)
        Favorite.objects.create(customer=self.customer, service=self.service)
        BookingStatusHistory.objects.create(booking=booking, status=booking.status, changed_by=self.admin)
        index = self.client.get(reverse("admin:index"))
        for model in (CustomUser, ServiceCategory, Service, Booking, BookingStatusHistory, Favorite, Worker):
            url = reverse(f"admin:djangoapp_{model._meta.model_name}_changelist")
            self.assertContains(index, url)
            self.assertEqual(self.client.get(url).status_code, 200)
        page = self.client.get(reverse("admin:djangoapp_booking_changelist"), {"q": booking.pk})
        self.assertContains(page, f"{self.worker.pk} — {self.worker.name}")
        self.assertContains(page, f"{self.service.pk} — {self.service.name}")
        self.assertContains(page, f"{self.customer.pk} — {self.customer.username}")

    def test_user_add_hashes_password_and_change_form_never_renders_full_hash(self):
        password = "J8vnTz4q#Wm2"
        response = self.client.post(reverse("admin:djangoapp_customuser_add"), {
            "username": "created-in-admin", "usable_password": "true",
            "password1": password, "password2": password,
        })
        self.assertEqual(response.status_code, 302, response.context and response.context["adminform"].form.errors)
        user = CustomUser.objects.get(username="created-in-admin")
        self.assertTrue(user.check_password(password))
        self.assertNotEqual(user.password, password)
        change = self.client.get(reverse("admin:djangoapp_customuser_change", args=[user.pk]))
        self.assertNotContains(change, user.password)
        self.assertNotContains(change, password)

    def test_booking_admin_rejects_overlaps_and_records_status_changes(self):
        self.booking(assigned_worker=self.worker)
        booking = self.booking(11, assigned_worker=self.worker)
        url = reverse("admin:djangoapp_booking_change", args=[booking.pk])
        fields = {
            "customer": self.customer.pk, "service": self.service.pk,
            "booking_date": self.day.isoformat(), "booking_time": "09:00",
            "address": booking.address, "phone": booking.phone, "status": "confirmed",
        }
        self.assertContains(self.client.post(url, fields), "The assigned worker has an overlapping booking.")
        booking.refresh_from_db()
        self.assertEqual(booking.status, "pending")
        self.assertEqual(self.client.post(url, {**fields, "booking_time": "11:00"}).status_code, 302)
        booking.refresh_from_db()
        history = booking.history.get()
        self.assertEqual((history.status, history.changed_by_id), ("confirmed", self.admin.pk))
        change = reverse("admin:djangoapp_bookingstatushistory_change", args=[history.pk])
        delete = reverse("admin:djangoapp_bookingstatushistory_delete", args=[history.pk])
        self.assertEqual(self.client.get(change).status_code, 200)
        self.assertEqual(self.client.post(change, {"note": "Changed"}).status_code, 403)
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:djangoapp_bookingstatushistory_add")).status_code, 403)


class HealthTests(TestCase):
    def test_public_readiness_probe(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        self.assertEqual(self.client.head("/health/").status_code, 200)
        self.assertEqual(self.client.post("/health").status_code, 405)
        with patch.object(Booking.objects, "exists", side_effect=DatabaseError):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "unavailable")


class ConcurrentAssignmentTests(BookingData, TransactionTestCase):
    def test_simultaneous_conflicting_assignment_saves_only_one(self):
        if connection.vendor == "sqlite" and connection.creation.is_in_memory_db(connection.settings_dict["NAME"]):
            self.skipTest("Requires a file-backed SQLite database to exercise writer locking.")
        self.create_accounts_and_services()
        first, second = self.booking(), self.booking(service=self.other_service)
        barrier = Barrier(2)

        clients = [Client(), Client()]
        for client in clients:
            client.force_login(self.admin)

        def submit(pair):
            client, booking = pair
            try:
                barrier.wait(timeout=10)
                return self.assign(client, booking, self.worker).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(submit, zip(clients, (first, second)))), [302, 302])
        self.assertEqual(Booking.objects.filter(assigned_worker=self.worker).count(), 1)

