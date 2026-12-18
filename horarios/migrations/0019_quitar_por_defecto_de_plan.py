from django.db import migrations


class Migration(migrations.Migration):
    """Paso 2/2: se quita la casilla vieja de PlanEstudio."""

    dependencies = [
        ('horarios', '0018_carrera_plan_por_defecto'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='planestudio',
            name='por_defecto',
        ),
    ]
