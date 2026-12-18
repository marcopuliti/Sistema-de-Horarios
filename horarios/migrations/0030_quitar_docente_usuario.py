from django.db import migrations


class Migration(migrations.Migration):
    """Paso 2/2: se quita el vínculo de la materia con un usuario como docente."""

    dependencies = [
        ('horarios', '0029_docente_texto'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='materia',
            name='docente',
        ),
    ]
