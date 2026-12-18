from django.db import migrations


class Migration(migrations.Migration):
    """Paso 2/2: la carrera ya no tiene duración propia."""

    dependencies = [
        ('horarios', '0027_duracion_en_plan'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='carrera',
            name='duracion_anos',
        ),
    ]
