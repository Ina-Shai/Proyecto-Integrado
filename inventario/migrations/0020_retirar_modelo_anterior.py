from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0019_migrar_datos_al_modelo_nuevo"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="entrada",
            name="lote",
        ),
        migrations.RemoveField(
            model_name="entrada",
            name="producto",
        ),
        migrations.RemoveField(
            model_name="entrada",
            name="responsable",
        ),
        migrations.RemoveField(
            model_name="salida",
            name="lote",
        ),
        migrations.RemoveField(
            model_name="salida",
            name="producto",
        ),
        migrations.RemoveField(
            model_name="salida",
            name="responsable",
        ),
        migrations.RemoveField(
            model_name="lote",
            name="estado",
        ),
        migrations.RemoveField(
            model_name="lote",
            name="existencias",
        ),
        migrations.RemoveField(
            model_name="lote",
            name="ubicacion",
        ),
        migrations.RemoveField(
            model_name="producto",
            name="estado",
        ),
        migrations.RemoveField(
            model_name="producto",
            name="stock",
        ),
        migrations.DeleteModel(
            name="Entrada",
        ),
        migrations.DeleteModel(
            name="Salida",
        ),
    ]
