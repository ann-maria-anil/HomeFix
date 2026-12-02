"""Historical transition step, superseded by 0003.

The original revision generated random UUID-like identifiers. Those values are
obsolete now that the application uses stable sequential primary keys, so this
migration only recreates the historical columns needed by the 0003 state
graph. 0003 removes them in the same release; no random identifiers are
generated.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("djangoapp", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="customuser",
            name="public_id",
            field=models.CharField(
                default="", editable=False, max_length=16, unique=True
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="servicecategory",
            name="public_id",
            field=models.CharField(
                default="", editable=False, max_length=16, unique=True
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="service",
            name="public_id",
            field=models.CharField(
                default="", editable=False, max_length=16, unique=True
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="booking",
            name="public_id",
            field=models.CharField(
                default="", editable=False, max_length=16, unique=True
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="bookingstatushistory",
            name="public_id",
            field=models.CharField(
                default="", editable=False, max_length=16, unique=True
            ),
            preserve_default=False,
        ),
    ]
