import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3/3: la materia ya no apunta a la carrera sino a su plan (obligatorio)."""

    dependencies = [
        ('horarios', '0014_materias_a_planes'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='materia',
            name='carrera',
        ),
        migrations.AlterField(
            model_name='materia',
            name='plan',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='materias', to='horarios.planestudio', verbose_name='Plan de estudios'),
        ),
    ]
