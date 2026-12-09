from django.db import migrations

UNIDADES = [("Gramo", "g"), ("Kilogramo", "kg"), ("Mililitro", "ml"), ("Litro", "l"), ("Unidad", "un")]


def crear_unidades(apps, schema_editor):
    """Una instalación nueva queda con las unidades básicas; si ya existen, no se toca nada."""
    UnidadMedida = apps.get_model("inventario", "UnidadMedida")
    for nombre, simbolo in UNIDADES:
        existe = (UnidadMedida.objects.filter(simbolo__iexact=simbolo).exists()
                  or UnidadMedida.objects.filter(nombre=nombre).exists())
        if not existe:
            UnidadMedida.objects.create(nombre=nombre, simbolo=simbolo)


class Migration(migrations.Migration):
    dependencies = [("inventario", "0025_subcategoria_producto")]
    operations = [migrations.RunPython(crear_unidades, migrations.RunPython.noop)]
