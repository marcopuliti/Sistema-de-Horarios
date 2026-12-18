from django.db import migrations

GRUPOS = ('editor', 'manager')


def quitar_grupos(apps, schema_editor):
    """Solo quedan los roles admin y director. Si alguien todavía estaba en editor/manager,
    se avisa en lugar de dejarlo sin rol en silencio."""
    Group = apps.get_model('auth', 'Group')
    con_usuarios = [g.name for g in Group.objects.filter(name__in=GRUPOS) if g.user_set.exists()]
    if con_usuarios:
        raise RuntimeError(f'Hay usuarios en los grupos {con_usuarios}: pasalos a admin o director antes de migrar.')
    Group.objects.filter(name__in=GRUPOS).delete()


def recrear_grupos(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for nombre in GRUPOS:
        Group.objects.get_or_create(name=nombre)


class Migration(migrations.Migration):

    dependencies = [
        ('horarios', '0022_quitar_asignaciones_y_perfil_editor'),
    ]

    operations = [
        migrations.RunPython(quitar_grupos, recrear_grupos),
    ]
