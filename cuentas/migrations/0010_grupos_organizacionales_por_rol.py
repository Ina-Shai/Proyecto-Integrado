from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def migrar_grupos_organizacionales(apps, schema_editor):
    GrupoOrganizacional = apps.get_model("cuentas", "GrupoOrganizacional")
    RolSistema = apps.get_model("cuentas", "RolSistema")
    Usuario = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    alias = schema_editor.connection.alias

    for grupo in GrupoOrganizacional.objects.using(alias).all():
        rol = RolSistema.objects.using(alias).filter(
            grupo_id=grupo.grupo_django_id
        ).first()
        if rol is None:
            raise RuntimeError(
                f"El grupo organizacional {grupo.codigo} no tiene un rol asociado."
            )
        grupo.rol_id = rol.pk
        grupo.save(using=alias, update_fields=("rol",))
        usuarios_ids = Usuario.objects.using(alias).filter(
            groups__pk=grupo.grupo_django_id
        ).values_list("pk", flat=True)
        grupo.usuarios.add(*usuarios_ids)


class Migration(migrations.Migration):
    dependencies = [
        ("cuentas", "0009_grupos_organizacionales_base"),
    ]

    operations = [
        migrations.AddField(
            model_name="grupoorganizacional",
            name="rol",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="grupos_organizacionales",
                to="cuentas.rolsistema",
            ),
        ),
        migrations.AddField(
            model_name="grupoorganizacional",
            name="usuarios",
            field=models.ManyToManyField(
                blank=True,
                related_name="grupos_organizacionales",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(migrar_grupos_organizacionales),
        migrations.AlterField(
            model_name="grupoorganizacional",
            name="rol",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="grupos_organizacionales",
                to="cuentas.rolsistema",
            ),
        ),
        migrations.RemoveField(
            model_name="grupoorganizacional",
            name="grupo_django",
        ),
    ]
