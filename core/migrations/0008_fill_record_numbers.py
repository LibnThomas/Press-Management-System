"""Give every existing record its number in the new form, keeping its running number:
invoice 12 -> INV-0012, work order 31 -> WO-0031, quote 7 -> QT-0007, customer 5 -> CUS-0005 …
Instant bill items CP12 -> CP-0012, and the order lines of bills show the order's number (WO-0031).
Each series then continues after the highest number in use (quotes and work orders separately)."""
from django.db import migrations

# the old running-number counters, so numbers that were already given out are never used again
COUNTERS = {"invoice": "invoice", "customer": "customer", "employee": "employee", "paper_supplier": "paper_supplier",
            "paper_product": "paper_product", "ink_supplier": "ink_supplier", "printing_provider": "printing_provider",
            "material_supplier": "material_supplier", "instant": "instant_bill"}


def forwards(apps, schema_editor):
    from core import numbering

    Counter = apps.get_model("core", "Counter")
    for key in numbering.KEYS:
        fmt = numbering.get_format(key, apps)
        counter = Counter.objects.filter(name=COUNTERS[key]).first() if key in COUNTERS else None
        if counter and counter.next_value > fmt.next_number:
            fmt.next_number = counter.next_value
            fmt.save(update_fields=["next_number"])
    numbering.fill_missing(apps)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_numberformat"),
        ("customers", "0002_customer_code"),
        ("accounts", "0003_employee_code"),
        ("suppliers", "0002_record_numbers"),
        ("orders", "0002_record_numbers"),
        ("billing", "0002_record_numbers"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
