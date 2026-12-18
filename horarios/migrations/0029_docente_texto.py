from django.db import migrations, models


def copiar_docente(apps, schema_editor):
    """Si alguna materia tenía un usuario como docente, se copia su nombre y email."""
    Materia = apps.get_model('horarios', 'Materia')
    for m in Materia.objects.exclude(docente__isnull=True).select_related('docente'):
        u = m.docente
        m.docente_nombre = (f'{u.first_name} {u.last_name}'.strip() or u.username)[:150]
        m.docente_email = u.email or ''
        m.save(update_fields=['docente_nombre', 'docente_email'])


class Migration(migrations.Migration):
    """Paso 1/2: el docente responsable pasa a ser texto (nombre y email) cargado por el director."""

    dependencies = [
        ('horarios', '0028_quitar_duracion_de_carrera'),
    ]

    operations = [
        migrations.AddField(
            model_name='materia',
            name='docente_nombre',
            field=models.CharField(blank=True, max_length=150, verbose_name='Docente responsable'),
        ),
        migrations.AddField(
            model_name='materia',
            name='docente_email',
            field=models.EmailField(blank=True, max_length=254, verbose_name='Email de contacto del docente'),
        ),
        migrations.RunPython(copiar_docente, migrations.RunPython.noop),
    ]
