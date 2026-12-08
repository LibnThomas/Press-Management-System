from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_company_images"),
    ]

    operations = [
        migrations.CreateModel(
            name="SystemConfig",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("theme", models.CharField(default="purple", max_length=30)),
                ("backup_dir", models.CharField(blank=True, default="", help_text="Folder for the monthly / yearly database backups (empty = default).", max_length=500)),
                ("monthly_backups", models.BooleanField(default=True)),
                ("yearly_backups", models.BooleanField(default=True)),
                ("last_backup_at", models.DateTimeField(blank=True, null=True)),
                ("last_backup_file", models.CharField(blank=True, default="", max_length=500)),
                ("last_backup_error", models.TextField(blank=True, default="")),
            ],
            options={"verbose_name": "system settings", "verbose_name_plural": "system settings"},
        ),
        migrations.CreateModel(
            name="Subscription",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("expires_on", models.DateField(blank=True, null=True)),
                ("renewal_url", models.CharField(blank=True, default="", max_length=1000)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"verbose_name": "subscription", "verbose_name_plural": "subscription"},
        ),
        migrations.CreateModel(
            name="SubscriptionLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("changed_at", models.DateTimeField(auto_now_add=True)),
                ("username", models.CharField(blank=True, default="", max_length=150)),
                ("source", models.CharField(choices=[("install", "Install (.env)"), ("api", "Renewal API"), ("master", "Master login")], max_length=10)),
                ("old_date", models.DateField(blank=True, null=True)),
                ("new_date", models.DateField(blank=True, null=True)),
                ("url", models.CharField(blank=True, default="", max_length=1000)),
                ("note", models.CharField(blank=True, default="", max_length=255)),
            ],
            options={"ordering": ["-changed_at", "-id"]},
        ),
    ]
