from django.urls import path

from . import views

app_name = "djangoapp"

urlpatterns = [
    # Public pages
    path("", views.home, name="home"),
    path("health", views.health, name="health"),
    path("health/", views.health),
    path("about/", views.about, name="about"),
    path("services/", views.services, name="services"),
    path("services/search/", views.services_search, name="services_search"),
    path(
        "services/<str:service_id>/detail-json/",
        views.service_detail_json,
        name="service_detail_json",
    ),
    path(
        "services/<str:service_id>/record-view/",
        views.record_service_view,
        name="record_service_view",
    ),
    path("services/<str:service_id>/", views.service_detail, name="service_detail"),
    path("contact/", views.contact, name="contact"),
    path("terms/", views.terms, name="terms"),
    path("privacy/", views.privacy, name="privacy"),

    # Signup / login / logout
    path("signup/", views.signup, name="signup"),
    path("login/", views.user_login, name="login"),
    path("logout/", views.user_logout, name="logout"),
    path("dismiss-site-info/", views.dismiss_site_info, name="dismiss_site_info"),

    # Simple cookies
    path("favorite/<str:service_id>/", views.toggle_favorite, name="toggle_favorite"),

    # Customer
    path("dashboard/", views.dashboard, name="dashboard"),
    path("profile/", views.profile, name="profile"),

    # Booking CRUD
    path("book/", views.book_service, name="book_service"),
    path(
        "booking-summary/<str:booking_id>/", views.booking_summary, name="booking_summary"
    ),
    path("my-bookings/", views.my_bookings, name="my_bookings"),
    path("edit-booking/<str:booking_id>/", views.edit_booking, name="edit_booking"),
    path("cancel-booking/<str:booking_id>/", views.cancel_booking, name="cancel_booking"),

    path("delete-booking/<str:booking_id>/", views.delete_booking, name="delete_booking"),

    # Admin — bookings
    path("admin-dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("admin-bookings/", views.admin_bookings, name="admin_bookings"),
    path(
        "admin-bookings/<str:booking_id>/worker/",
        views.assign_booking_worker,
        name="assign_booking_worker",
    ),
    path(
        "update-booking-status/<str:booking_id>/",
        views.update_booking_status,
        name="update_booking_status",
    ),
    path(
        "admin-delete-booking/<str:booking_id>/",
        views.admin_delete_booking,
        name="admin_delete_booking",
    ),

    # Admin — services CRUD
    path("admin-services/", views.admin_services, name="admin_services"),
    path("add-service/", views.add_service, name="add_service"),
    path("edit-service/<str:service_id>/", views.edit_service, name="edit_service"),
    path("delete-service/<str:service_id>/", views.delete_service, name="delete_service"),

    # Admin — categories CRUD
    path("admin-categories/", views.admin_categories, name="admin_categories"),
    path("add-category/", views.add_category, name="add_category"),
    path("edit-category/<str:category_id>/", views.edit_category, name="edit_category"),
    path("delete-category/<str:category_id>/", views.delete_category, name="delete_category"),

    # Downloads
    path(
        "booking/<str:booking_id>/download/",
        views.download_booking_document,
        name="download_booking_document",
    ),
    path(
        "profile/download-picture/",
        views.download_profile_picture,
        name="download_profile_picture",
    ),
]
