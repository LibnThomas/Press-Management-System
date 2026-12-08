from django.db import migrations, models


class Migration(migrations.Migration):
    """Renewal codes replace the renewal API address."""

    dependencies = [
        ("core", "0004_system_subscription"),
    ]

    operations = [
        migrations.AddField(
            model_name="systemconfig",
            name="install_id",
            field=models.CharField(blank=True, default="", max_length=20),
        ),
        migrations.RemoveField(
            model_name="subscription",
            name="renewal_url",
        ),
        migrations.AddField(
            model_name="subscriptionlog",
            name="code",
            field=models.CharField(blank=True, db_index=True, default="", max_length=40),
        ),
        migrations.AlterField(
            model_name="subscriptionlog",
            name="source",
            field=models.CharField(choices=[("install", "Install (.env)"), ("code", "Renewal code"), ("master", "Master login"), ("api", "Renewal API")], max_length=10),
        ),
    ]
