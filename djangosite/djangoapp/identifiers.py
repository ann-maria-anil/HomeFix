"""Simple sequential primary-key allocation for HOMEFIX.

These identifiers are the *actual* database primary keys. A very small runtime
metadata table stores the next value for each prefix; it is deliberately not
one of the six meaningful application tables. A per-prefix process lock plus a
database transaction serialises increments so concurrent inserts cannot receive
the same value; a bounded retry covers brief SQLite writer locks. The counter
is never decreased when a record is deleted.
"""

import threading
import time

from django.apps import apps
from django.db import IntegrityError, OperationalError, transaction

PREFIX_START = {
    "A": 1,
    "C": 1,
    "W": 1,
    "CAT": 1,
    "S": 1,
    "B": 101,
    "H": 1,
    "F": 1,
}

# SQLite does not implement SELECT FOR UPDATE. Serialise allocations inside the
# server process so threads cannot interleave a read and write of the counter;
# the bounded retry below also handles a brief lock held by another process.
_SEQUENCE_LOCKS = {}
_SEQUENCE_LOCK_GUARD = threading.Lock()
_LOCK_RETRIES = 10


def _sequence_lock(prefix):
    with _SEQUENCE_LOCK_GUARD:
        return _SEQUENCE_LOCKS.setdefault(prefix, threading.RLock())


def allocate_identifier(prefix):
    """Return the next stable, human-readable identifier for ``prefix``."""
    if prefix not in PREFIX_START:
        raise ValueError("Unknown HOMEFIX identifier prefix: {}".format(prefix))

    sequence_model = apps.get_model("djangoapp", "IdentifierSequence")

    # One lock per prefix: the read-modify-write is atomic with respect to
    # other request threads in this process. A retry covers the short window
    # where another process holds the SQLite write lock.
    with _sequence_lock(prefix):
        last_error = None
        for attempt in range(_LOCK_RETRIES):
            try:
                with transaction.atomic():
                    row, created = sequence_model.objects.select_for_update().get_or_create(
                        prefix=prefix,
                        defaults={"next_value": PREFIX_START[prefix] + 1},
                    )
                    if created:
                        value = PREFIX_START[prefix]
                    else:
                        value = row.next_value
                        row.next_value = value + 1
                        row.save(update_fields=["next_value"])
                return "{}{}".format(prefix, value)
            except (OperationalError, IntegrityError) as error:
                message = str(error).lower()
                if "locked" not in message and "unique constraint" not in message:
                    raise
                last_error = error
                time.sleep(0.02 * (attempt + 1))
        raise last_error


def sync_identifier_sequence(prefix, used_value):
    """Raise the counter above a deliberately supplied primary key.

    ``loaddata`` writes fixture PKs verbatim, bypassing ``allocate_identifier``.
    Calling this from the fixture post-save signal keeps later inserts collision
    free without putting runtime metadata into the fixture itself.
    """
    if prefix not in PREFIX_START:
        return
    try:
        used = int(str(used_value)[len(prefix):])
    except (TypeError, ValueError):
        return

    sequence_model = apps.get_model("djangoapp", "IdentifierSequence")
    with _sequence_lock(prefix):
        last_error = None
        for attempt in range(_LOCK_RETRIES):
            try:
                with transaction.atomic():
                    row, _ = sequence_model.objects.get_or_create(
                        prefix=prefix,
                        defaults={"next_value": PREFIX_START[prefix]},
                    )
                    if row.next_value <= used:
                        row.next_value = used + 1
                        row.save(update_fields=["next_value"])
                return
            except (OperationalError, IntegrityError) as error:
                message = str(error).lower()
                if "locked" not in message and "unique constraint" not in message:
                    raise
                last_error = error
                time.sleep(0.02 * (attempt + 1))
        raise last_error


def next_favorite_id():
    """Callable default so M2M .add() also receives a generated PK."""
    return allocate_identifier("F")


def assign_new_primary_key(instance, prefix, save_kwargs):
    """Assign a primary key before the first insert, without changing saves."""
    if instance.pk or not instance._state.adding:
        return
    instance.pk = allocate_identifier(prefix)
    save_kwargs["force_insert"] = True
