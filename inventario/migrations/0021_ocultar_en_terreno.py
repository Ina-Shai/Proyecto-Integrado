from django.db import migrations


def ocultar(apps, schema_editor):
    """'En terreno' se creó para talleres fuera del salón; mientras no exista ese módulo se oculta."""
    Ubicacion = apps.get_model("inventario", "Ubicacion")
    Ubicacion.objects.filter(nombre="En terreno").update(activa=False)


class Migration(migrations.Migration):
    dependencies = [("inventario", "0020_retirar_modelo_anterior")]
    operations = [migrations.RunPython(ocultar, migrations.RunPython.noop)]
