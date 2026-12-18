from django.db import migrations


def materias_a_planes(apps, schema_editor):
    """Crea un plan (sin código) por carrera y mueve cada materia al plan de su carrera."""
    Carrera = apps.get_model('horarios', 'Carrera')
    PlanEstudio = apps.get_model('horarios', 'PlanEstudio')
    Materia = apps.get_model('horarios', 'Materia')

    for carrera in Carrera.objects.all():
        plan = PlanEstudio.objects.filter(carrera=carrera).order_by('pk').first()
        if plan is None:
            plan = PlanEstudio.objects.create(carrera=carrera, codigo='')
        Materia.objects.filter(carrera=carrera, plan__isnull=True).update(plan=plan)

    sin_plan = Materia.objects.filter(plan__isnull=True).count()
    if sin_plan:
        raise RuntimeError(f'{sin_plan} materias quedaron sin plan; revisar antes de continuar.')


def planes_a_carreras(apps, schema_editor):
    """Reverso: vuelve a completar Materia.carrera a partir del plan."""
    Materia = apps.get_model('horarios', 'Materia')
    for materia in Materia.objects.select_related('plan').filter(plan__isnull=False):
        materia.carrera_id = materia.plan.carrera_id
        materia.save(update_fields=['carrera'])


class Migration(migrations.Migration):
    """Paso 2/3: migración de datos."""

    dependencies = [
        ('horarios', '0013_planestudio'),
    ]

    operations = [
        migrations.RunPython(materias_a_planes, planes_a_carreras),
    ]
