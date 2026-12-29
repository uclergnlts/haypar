from django.db import migrations

from apps.catalog import seed


def forward(apps, schema_editor):
    seed.apply_districts(apps.get_model("catalog", "Province"), apps.get_model("catalog", "District"))


class Migration(migrations.Migration):
    dependencies = [("catalog", "0003_districts")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
