from django.db import migrations

from apps.catalog import seed


def forward(apps, schema_editor):
    seed.apply(apps.get_model("catalog", "Province"), apps.get_model("catalog", "Species"), apps.get_model("catalog", "Breed"))


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
