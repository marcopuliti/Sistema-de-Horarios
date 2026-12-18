from django.db import migrations, models


def copiar_duracion(apps, schema_editor):
    """Cada plan arranca con la duración que tenía su carrera."""
    PlanEstudio = apps.get_model('horarios', 'PlanEstudio')
    for plan in PlanEstudio.objects.select_related('carrera'):
        plan.duracion_anos = plan.carrera.duracion_anos
        plan.save(update_fields=['duracion_anos'])


def devolver_duracion(apps, schema_editor):
    """Reverso: la carrera vuelve a tener la duración de su plan más largo."""
    Carrera = apps.get_model('horarios', 'Carrera')
    for carrera in Carrera.objects.all():
        duraciones = list(carrera.planes.values_list('duracion_anos', flat=True))
        if duraciones:
            carrera.duracion_anos = max(duraciones)
            carrera.save(update_fields=['duracion_anos'])


class Migration(migrations.Migration):
    """Paso 1/2: la duración pasa a ser de cada plan de estudios."""

    dependencies = [
        ('horarios', '0026_consultas_ingreso'),
    ]

    operations = [
        migrations.AddField(
            model_name='planestudio',
            name='duracion_anos',
            field=models.PositiveSmallIntegerField(choices=[(1, '1 año'), (2, '2 años'), (3, '3 años'), (4, '4 años'), (5, '5 años')], default=5, help_text='Cantidad de años del plan.', verbose_name='Duración'),
        ),
        migrations.RunPython(copiar_duracion, devolver_duracion),
    ]
