from django.db import migrations, models


class Migration(migrations.Migration):
    """The master's own theme colours."""

    dependencies = [
        ("core", "0005_renewal_codes"),
    ]

    operations = [
        migrations.AddField(
            model_name="systemconfig",
            name="custom_sidebar",
            field=models.CharField(default="#4a1463", max_length=7),
        ),
        migrations.AddField(
            model_name="systemconfig",
            name="custom_primary",
            field=models.CharField(default="#8e24aa", max_length=7),
        ),
        migrations.AddField(
            model_name="systemconfig",
            name="custom_accent",
            field=models.CharField(default="#d81b60", max_length=7),
        ),
    ]
