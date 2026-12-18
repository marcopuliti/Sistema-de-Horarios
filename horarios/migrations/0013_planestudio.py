import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1/3: crea PlanEstudio y agrega Materia.plan (opcional por ahora).
    Materia.carrera pasa a opcional para que la migración se pueda revertir."""

    dependencies = [
        ('horarios', '0012_director_carrera'),
    ]

    operations = [
        migrations.CreateModel(
            name='PlanEstudio',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('codigo', models.CharField(blank=True, help_text='Puede quedar vacío por ahora. No se puede repetir dentro de la misma carrera.', max_length=30, verbose_name='Código del plan')),
                ('carrera', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='planes', to='horarios.carrera', verbose_name='Carrera')),
            ],
            options={
                'verbose_name': 'Plan de estudios',
                'verbose_name_plural': 'Planes de estudios',
                'ordering': ['carrera__nombre', 'codigo', 'pk'],
                'constraints': [models.UniqueConstraint(condition=models.Q(('codigo', ''), _negated=True), fields=('carrera', 'codigo'), name='plan_codigo_unico_por_carrera')],
            },
        ),
        migrations.AddField(
            model_name='materia',
            name='plan',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='materias', to='horarios.planestudio', verbose_name='Plan de estudios'),
        ),
        migrations.AlterField(
            model_name='materia',
            name='carrera',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='materias', to='horarios.carrera', verbose_name='Carrera'),
        ),
    ]
