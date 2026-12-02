from django.apps import AppConfig


class DjangoappConfig(AppConfig):
    name = "djangoapp"

    def ready(self):
        """Keep identifier counters ahead of primary keys loaded by a fixture."""
        from django.db.models.signals import post_save

        from .identifiers import sync_identifier_sequence
        from .models import (
            Booking,
            BookingStatusHistory,
            CustomUser,
            Favorite,
            Service,
            ServiceCategory,
            Worker,
        )

        fixture_prefixes = {
            CustomUser: "A",
            Worker: "W",
            ServiceCategory: "CAT",
            Service: "S",
            Booking: "B",
            BookingStatusHistory: "H",
            Favorite: "F",
        }

        def advance_counter(sender, instance, raw, **kwargs):
            if not raw:
                return
            if sender is CustomUser:
                prefix = "A" if instance.is_superuser or instance.role == "admin" else "C"
            else:
                prefix = fixture_prefixes[sender]
            sync_identifier_sequence(prefix, instance.pk)

        for model, prefix in fixture_prefixes.items():
            post_save.connect(
                advance_counter,
                sender=model,
                weak=False,
                dispatch_uid="homefix_fixture_sequence_{}".format(prefix),
            )
