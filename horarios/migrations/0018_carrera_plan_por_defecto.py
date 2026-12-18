import django.db.models.deletion
from django.db import migrations, models


def copiar_de_planes(apps, schema_editor):
    """El plan marcado con por_defecto pasa a ser Carrera.plan_por_defecto."""
    Carrera = apps.get_model('horarios', 'Carrera')
    PlanEstudio = apps.get_model('horarios', 'PlanEstudio')
    for plan in PlanEstudio.objects.filter(por_defecto=True).order_by('pk'):
        Carrera.objects.filter(pk=plan.carrera_id).update(plan_por_defecto=plan)


def copiar_a_planes(apps, schema_editor):
    Carrera = apps.get_model('horarios', 'Carrera')
    PlanEstudio = apps.get_model('horarios', 'PlanEstudio')
    for carrera in Carrera.objects.exclude(plan_por_defecto__isnull=True):
        PlanEstudio.objects.filter(pk=carrera.plan_por_defecto_id).update(por_defecto=True)


class Migration(migrations.Migration):
    """Paso 1/2: el plan por defecto pasa de ser una casilla en cada plan a un campo de la carrera."""

    dependencies = [
        ('horarios', '0017_plan_por_defecto'),
    ]

    operations = [
        migrations.AddField(
            model_name='carrera',
            name='plan_por_defecto',
            field=models.ForeignKey(blank=True, help_text='Plan que se muestra en la página pública del plan de estudios.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='horarios.planestudio', verbose_name='Plan por defecto'),
        ),
        migrations.RunPython(copiar_de_planes, copiar_a_planes),
    ]
