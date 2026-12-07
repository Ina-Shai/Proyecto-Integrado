from django.db import migrations, models
from django.db.models.functions import Lower


class Migration(migrations.Migration):
    dependencies = [
        ("cuentas", "0012_alter_grupoorganizacional_rol"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="rolsistema",
            constraint=models.UniqueConstraint(
                Lower("nombre"),
                name="cuentas_rol_nombre_unico_ci",
            ),
        ),
    ]
