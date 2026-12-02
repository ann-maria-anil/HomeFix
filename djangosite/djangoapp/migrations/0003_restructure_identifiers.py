"""Deterministic, data-preserving conversion to simple string primary keys.

The database operations rebuild the six meaningful tables plus the Django
auth/admin tables that reference the user primary key. They run inside one
explicit SQLite transaction; no authoritative data is read from outside this
migration. The matching state operations are supplied through
``SeparateDatabaseAndState`` so Django's migration graph matches the physical
schema after the rebuild.
"""

from datetime import date, datetime, time

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError

import djangoapp.identifiers

CREATE_TABLES = [
    '''
    CREATE TABLE "djangoapp_customuser_new" (
        "user_id" varchar(20) NOT NULL PRIMARY KEY,
        "first_name" varchar(150) NOT NULL,
        "last_name" varchar(150) NOT NULL,
        "username" varchar(150) NOT NULL UNIQUE,
        "email" varchar(254) NOT NULL,
        "phone" varchar(10) NOT NULL,
        "address" text NOT NULL,
        "profile_picture" varchar(100) NULL,
        "role" varchar(20) NOT NULL,
        "password" varchar(128) NOT NULL,
        "last_login" datetime NULL,
        "is_superuser" bool NOT NULL,
        "is_staff" bool NOT NULL,
        "is_active" bool NOT NULL,
        "date_joined" datetime NOT NULL
    )
    ''',
    '''
    CREATE TABLE "djangoapp_servicecategory_new" (
        "category_id" varchar(20) NOT NULL PRIMARY KEY,
        "name" varchar(100) NOT NULL UNIQUE,
        "description" text NOT NULL,
        "document" varchar(100) NULL
    )
    ''',
    '''
    CREATE TABLE "djangoapp_service_new" (
        "service_id" varchar(20) NOT NULL PRIMARY KEY,
        "name" varchar(150) NOT NULL,
        "category_id" varchar(20) NOT NULL REFERENCES "djangoapp_servicecategory"("category_id") DEFERRABLE INITIALLY DEFERRED,
        "price" decimal NOT NULL CONSTRAINT "service_price_non_negative" CHECK ("price" >= 0),
        "duration" integer unsigned NOT NULL CONSTRAINT "service_duration_positive" CHECK ("duration" > 0),
        "description" text NOT NULL,
        "image" varchar(100) NULL,
        "is_available" bool NOT NULL
    )
    ''',
    '''
    CREATE TABLE "djangoapp_booking_new" (
        "booking_id" varchar(20) NOT NULL PRIMARY KEY,
        "customer_id" varchar(20) NOT NULL REFERENCES "djangoapp_customuser"("user_id") DEFERRABLE INITIALLY DEFERRED,
        "service_id" varchar(20) NOT NULL REFERENCES "djangoapp_service"("service_id") DEFERRABLE INITIALLY DEFERRED,
        "booking_date" date NOT NULL,
        "booking_time" time NOT NULL,
        "address" text NOT NULL,
        "phone" varchar(10) NOT NULL,
        "description" text NOT NULL,
        "document" varchar(100) NULL,
        "status" varchar(20) NOT NULL CONSTRAINT "booking_status_valid" CHECK ("status" IN ('pending', 'confirmed', 'in_progress', 'completed', 'cancelled'))
    )
    ''',
    '''
    CREATE TABLE "djangoapp_bookingstatushistory_new" (
        "history_id" varchar(20) NOT NULL PRIMARY KEY,
        "booking_id" varchar(20) NOT NULL REFERENCES "djangoapp_booking"("booking_id") DEFERRABLE INITIALLY DEFERRED,
        "status" varchar(20) NOT NULL,
        "changed_at" datetime NOT NULL,
        "note" text NOT NULL,
        "changed_by_id" varchar(20) NULL REFERENCES "djangoapp_customuser"("user_id") DEFERRABLE INITIALLY DEFERRED
    )
    ''',
    '''
    CREATE TABLE "djangoapp_favorite" (
        "favorite_id" varchar(20) NOT NULL PRIMARY KEY,
        "customer_id" varchar(20) NOT NULL REFERENCES "djangoapp_customuser"("user_id") DEFERRABLE INITIALLY DEFERRED,
        "service_id" varchar(20) NOT NULL REFERENCES "djangoapp_service"("service_id") DEFERRABLE INITIALLY DEFERRED,
        CONSTRAINT "favorite_customer_service_unique" UNIQUE ("customer_id", "service_id")
    )
    ''',
    '''
    CREATE TABLE "homefix_identifier_sequence" (
        "prefix" varchar(10) NOT NULL PRIMARY KEY,
        "next_value" integer NOT NULL
    )
    ''',
    '''
    CREATE TABLE "djangoapp_customuser_groups_new" (
        "id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "customuser_id" varchar(20) NOT NULL REFERENCES "djangoapp_customuser"("user_id") DEFERRABLE INITIALLY DEFERRED,
        "group_id" integer NOT NULL REFERENCES "auth_group"("id") DEFERRABLE INITIALLY DEFERRED,
        UNIQUE ("customuser_id", "group_id")
    )
    ''',
    '''
    CREATE TABLE "djangoapp_customuser_user_permissions_new" (
        "id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "customuser_id" varchar(20) NOT NULL REFERENCES "djangoapp_customuser"("user_id") DEFERRABLE INITIALLY DEFERRED,
        "permission_id" integer NOT NULL REFERENCES "auth_permission"("id") DEFERRABLE INITIALLY DEFERRED,
        UNIQUE ("customuser_id", "permission_id")
    )
    ''',
    '''
    CREATE TABLE "django_admin_log_new" (
        "id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "action_time" datetime NOT NULL,
        "object_id" text NULL,
        "object_repr" varchar(200) NOT NULL,
        "action_flag" smallint unsigned NOT NULL CHECK ("action_flag" >= 0),
        "change_message" text NOT NULL,
        "content_type_id" integer NULL REFERENCES "django_content_type"("id") DEFERRABLE INITIALLY DEFERRED,
        "user_id" varchar(20) NOT NULL REFERENCES "djangoapp_customuser"("user_id") DEFERRABLE INITIALLY DEFERRED
    )
    ''',
]

OLD_TABLES = [
    "djangoapp_customuser_favorite_services",
    "djangoapp_bookingstatushistory",
    "djangoapp_booking",
    "djangoapp_service",
    "djangoapp_servicecategory",
    "djangoapp_customuser",
    "djangoapp_customuser_groups",
    "djangoapp_customuser_user_permissions",
    "django_admin_log",
]

RENAMES = [
    ("djangoapp_customuser_new", "djangoapp_customuser"),
    ("djangoapp_servicecategory_new", "djangoapp_servicecategory"),
    ("djangoapp_service_new", "djangoapp_service"),
    ("djangoapp_booking_new", "djangoapp_booking"),
    ("djangoapp_bookingstatushistory_new", "djangoapp_bookingstatushistory"),
    ("djangoapp_customuser_groups_new", "djangoapp_customuser_groups"),
    ("djangoapp_customuser_user_permissions_new", "djangoapp_customuser_user_permissions"),
    ("django_admin_log_new", "django_admin_log"),
]


def _db_value(value):
    """Convert Django-decoded values back to SQLite-bindable forms."""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    return value


def _fetch(cursor, table, columns):
    quoted = ", ".join('"{}"'.format(name) for name in columns)
    cursor.execute("SELECT {} FROM \"{}\" ORDER BY \"id\"".format(quoted, table))
    return [
        {name: _db_value(value) for name, value in zip(columns, row)}
        for row in cursor.fetchall()
    ]


def _next_value(mapping, prefix):
    values = [int(value[len(prefix):]) for value in mapping.values() if value.startswith(prefix)]
    if values:
        return max(values) + 1
    return 101 if prefix == "B" else 1


def rebuild_database(apps, schema_editor):
    connection = schema_editor.connection
    cursor = connection.cursor()

    cursor.execute("PRAGMA foreign_keys = OFF")
    try:
        cursor.execute("BEGIN IMMEDIATE")
        try:
            existing_tables = {
                row[0]
                for row in cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }

            def fetch_existing(table, columns):
                return _fetch(cursor, table, columns) if table in existing_tables else []

            user_columns = [
                "id", "password", "last_login", "is_superuser", "username",
                "first_name", "last_name", "email", "is_staff", "is_active",
                "date_joined", "role", "profile_picture", "phone", "address",
            ]
            category_columns = [
                "id", "name", "description", "document",
            ]
            service_columns = [
                "id", "category_id", "name", "price", "duration",
                "description", "image", "is_available",
            ]
            booking_columns = [
                "id", "customer_id", "service_id", "booking_date",
                "booking_time", "address", "phone", "description",
                "document", "status",
            ]
            history_columns = [
                "id", "booking_id", "changed_by_id", "status", "note", "changed_at",
            ]
            favorite_columns = ["id", "customuser_id", "service_id"]

            users = _fetch(cursor, "djangoapp_customuser", user_columns)
            categories = _fetch(cursor, "djangoapp_servicecategory", category_columns)
            services = _fetch(cursor, "djangoapp_service", service_columns)
            bookings = _fetch(cursor, "djangoapp_booking", booking_columns)
            histories = _fetch(cursor, "djangoapp_bookingstatushistory", history_columns)
            favorites = _fetch(
                cursor, "djangoapp_customuser_favorite_services", favorite_columns
            )
            auth_user_groups = fetch_existing(
                "djangoapp_customuser_groups",
                ["id", "customuser_id", "group_id"],
            )
            auth_user_permissions = fetch_existing(
                "djangoapp_customuser_user_permissions",
                ["id", "customuser_id", "permission_id"],
            )
            admin_logs = fetch_existing(
                "django_admin_log",
                [
                    "id", "action_time", "object_id", "object_repr",
                    "action_flag", "change_message", "content_type_id", "user_id",
                ],
            )

            user_map = {}
            role_counts = {"A": 0, "C": 0}
            for row in users:
                prefix = "A" if (row["is_superuser"] or row["role"] == "admin") else "C"
                role_counts[prefix] += 1
                user_map[row["id"]] = "{}{}".format(prefix, role_counts[prefix])

            category_map = {
                row["id"]: "CAT{}".format(index)
                for index, row in enumerate(categories, 1)
            }
            service_map = {
                row["id"]: "S{}".format(index)
                for index, row in enumerate(services, 1)
            }
            booking_map = {
                row["id"]: "B{}".format(100 + index)
                for index, row in enumerate(bookings, 1)
            }
            history_map = {
                row["id"]: "H{}".format(index)
                for index, row in enumerate(histories, 1)
            }
            favorite_map = {
                row["id"]: "F{}".format(index)
                for index, row in enumerate(favorites, 1)
            }

            for statement in CREATE_TABLES:
                cursor.execute(statement)

            cursor.executemany(
                '''INSERT INTO "djangoapp_customuser_new"
                   ("user_id", "first_name", "last_name", "username", "email",
                    "phone", "address", "profile_picture", "role", "password",
                    "last_login", "is_superuser", "is_staff", "is_active", "date_joined")
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                [
                    (
                        user_map[row["id"]], row["first_name"], row["last_name"],
                        row["username"], row["email"], row["phone"], row["address"],
                        row["profile_picture"], row["role"], row["password"],
                        row["last_login"], row["is_superuser"], row["is_staff"],
                        row["is_active"], row["date_joined"],
                    )
                    for row in users
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_servicecategory_new"
                   ("category_id", "name", "description", "document")
                   VALUES (?, ?, ?, ?)''',
                [
                    (
                        category_map[row["id"]], row["name"], row["description"],
                        row["document"],
                    )
                    for row in categories
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_service_new"
                   ("service_id", "name", "category_id", "price", "duration",
                    "description", "image", "is_available")
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                [
                    (
                        service_map[row["id"]], row["name"],
                        category_map[row["category_id"]], row["price"],
                        row["duration"], row["description"], row["image"],
                        row["is_available"],
                    )
                    for row in services
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_booking_new"
                   ("booking_id", "customer_id", "service_id", "booking_date",
                    "booking_time", "address", "phone", "description", "document",
                    "status")
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                [
                    (
                        booking_map[row["id"]], user_map[row["customer_id"]],
                        service_map[row["service_id"]], row["booking_date"],
                        row["booking_time"], row["address"], row["phone"],
                        row["description"], row["document"], row["status"],
                    )
                    for row in bookings
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_bookingstatushistory_new"
                   ("history_id", "booking_id", "status", "changed_at", "note",
                    "changed_by_id")
                   VALUES (?, ?, ?, ?, ?, ?)''',
                [
                    (
                        history_map[row["id"]], booking_map[row["booking_id"]],
                        row["status"], row["changed_at"], row["note"],
                        user_map.get(row["changed_by_id"]),
                    )
                    for row in histories
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_favorite"
                   ("favorite_id", "customer_id", "service_id")
                   VALUES (?, ?, ?)''',
                [
                    (
                        favorite_map[row["id"]],
                        user_map[row["customuser_id"]],
                        service_map[row["service_id"]],
                    )
                    for row in favorites
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_customuser_groups_new"
                   ("id", "customuser_id", "group_id") VALUES (?, ?, ?)''',
                [
                    (row["id"], user_map[row["customuser_id"]], row["group_id"])
                    for row in auth_user_groups
                ],
            )
            cursor.executemany(
                '''INSERT INTO "djangoapp_customuser_user_permissions_new"
                   ("id", "customuser_id", "permission_id") VALUES (?, ?, ?)''',
                [
                    (row["id"], user_map[row["customuser_id"]], row["permission_id"])
                    for row in auth_user_permissions
                ],
            )
            cursor.executemany(
                '''INSERT INTO "django_admin_log_new"
                   ("id", "action_time", "object_id", "object_repr", "action_flag",
                    "change_message", "content_type_id", "user_id")
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                [
                    (
                        row["id"], row["action_time"], row["object_id"],
                        row["object_repr"], row["action_flag"],
                        row["change_message"], row["content_type_id"],
                        user_map[row["user_id"]],
                    )
                    for row in admin_logs
                ],
            )

            # Sessions encode a numeric _auth_user_id and are framework state,
            # not business records. Invalidate them; users log in again when
            # the sessions table is already present.
            if "django_session" in existing_tables:
                cursor.execute("DELETE FROM \"django_session\"")

            for table in OLD_TABLES:
                if table in existing_tables:
                    cursor.execute('DROP TABLE IF EXISTS "{}"'.format(table))
            for old_name, final_name in RENAMES:
                cursor.execute(
                    'ALTER TABLE "{}" RENAME TO "{}"'.format(old_name, final_name)
                )

            if "sqlite_sequence" in existing_tables:
                cursor.execute(
                    'DELETE FROM "sqlite_sequence" WHERE "name" IN ({})'.format(
                        ", ".join('"{}"'.format(name) for name in OLD_TABLES)
                    )
                )

            cursor.executemany(
                'INSERT INTO "homefix_identifier_sequence" ("prefix", "next_value") VALUES (?, ?)',
                [
                    ("A", _next_value(user_map, "A")),
                    ("C", _next_value(user_map, "C")),
                    ("CAT", _next_value(category_map, "CAT")),
                    ("S", _next_value(service_map, "S")),
                    ("B", _next_value(booking_map, "B")),
                    ("H", _next_value(history_map, "H")),
                    ("F", _next_value(favorite_map, "F")),
                ],
            )

            violations = cursor.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(
                    "Foreign-key violations after PK restructuring: {}".format(violations)
                )
            integrity = cursor.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise RuntimeError(
                    "Integrity check after PK restructuring: {}".format(integrity)
                )

            cursor.execute("COMMIT")
        except Exception:
            cursor.execute("ROLLBACK")
            raise
    finally:
        cursor.execute("PRAGMA foreign_keys = ON")


def reverse_rebuild(apps, schema_editor):
    raise IrreversibleError(
        "The identifier restructuring migration is intentionally irreversible; "
        "restore the verified pre-migration backup instead."
    )


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("djangoapp", "0002_add_public_ids"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(rebuild_database, reverse_rebuild),
            ],
            state_operations=[
                migrations.CreateModel(
                    name="IdentifierSequence",
                    fields=[
                        ("prefix", models.CharField(max_length=10, primary_key=True, serialize=False)),
                        ("next_value", models.PositiveIntegerField()),
                    ],
                    options={
                        "verbose_name": "identifier sequence",
                        "verbose_name_plural": "identifier sequences",
                        "db_table": "homefix_identifier_sequence",
                        "ordering": ["prefix"],
                    },
                ),
                migrations.AlterModelOptions(
                    name="booking",
                    options={"ordering": ["-booking_date", "-booking_time"]},
                ),
                migrations.RemoveField(model_name="booking", name="created_at"),
                migrations.RemoveField(model_name="booking", name="id"),
                migrations.RemoveField(model_name="booking", name="public_id"),
                migrations.RemoveField(model_name="booking", name="updated_at"),
                migrations.RemoveField(model_name="bookingstatushistory", name="id"),
                migrations.RemoveField(model_name="bookingstatushistory", name="public_id"),
                migrations.RemoveField(model_name="customuser", name="id"),
                migrations.RemoveField(model_name="customuser", name="public_id"),
                migrations.RemoveField(model_name="service", name="created_at"),
                migrations.RemoveField(model_name="service", name="id"),
                migrations.RemoveField(model_name="service", name="public_id"),
                migrations.RemoveField(model_name="servicecategory", name="created_at"),
                migrations.RemoveField(model_name="servicecategory", name="id"),
                migrations.RemoveField(model_name="servicecategory", name="public_id"),
                migrations.AddField(
                    model_name="booking",
                    name="booking_id",
                    field=models.CharField(default=None, editable=False, max_length=20, primary_key=True, serialize=False),
                    preserve_default=False,
                ),
                migrations.AddField(
                    model_name="bookingstatushistory",
                    name="history_id",
                    field=models.CharField(default=None, editable=False, max_length=20, primary_key=True, serialize=False),
                    preserve_default=False,
                ),
                migrations.AddField(
                    model_name="customuser",
                    name="user_id",
                    field=models.CharField(default=None, editable=False, max_length=20, primary_key=True, serialize=False),
                    preserve_default=False,
                ),
                migrations.AddField(
                    model_name="service",
                    name="service_id",
                    field=models.CharField(default=None, editable=False, max_length=20, primary_key=True, serialize=False),
                    preserve_default=False,
                ),
                migrations.AddField(
                    model_name="servicecategory",
                    name="category_id",
                    field=models.CharField(default=None, editable=False, max_length=20, primary_key=True, serialize=False),
                    preserve_default=False,
                ),
                migrations.AlterField(
                    model_name="booking",
                    name="phone",
                    field=models.CharField(max_length=10),
                ),
                migrations.AlterField(
                    model_name="customuser",
                    name="phone",
                    field=models.CharField(blank=True, max_length=10),
                ),
                migrations.CreateModel(
                    name="Favorite",
                    fields=[
                        ("favorite_id", models.CharField(default=djangoapp.identifiers.next_favorite_id, editable=False, max_length=20, primary_key=True, serialize=False)),
                        ("customer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="favorite_links", to=settings.AUTH_USER_MODEL)),
                        ("service", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="favorite_links", to="djangoapp.service")),
                    ],
                    options={
                        "db_table": "djangoapp_favorite",
                        "ordering": ["favorite_id"],
                    },
                ),
                migrations.AlterField(
                    model_name="customuser",
                    name="favorite_services",
                    field=models.ManyToManyField(
                        blank=True,
                        related_name="favorited_by",
                        through="djangoapp.Favorite",
                        through_fields=("customer", "service"),
                        to="djangoapp.service",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="favorite",
                    constraint=models.UniqueConstraint(
                        fields=("customer", "service"),
                        name="favorite_customer_service_unique",
                    ),
                ),
            ],
        ),
    ]
