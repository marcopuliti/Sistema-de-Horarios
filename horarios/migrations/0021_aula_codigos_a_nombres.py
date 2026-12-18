from django.db import migrations

EDIFICIOS = {
    'bloque_i': 'Bloque I',
    'bloque_ii': 'Bloque II',
    'bloque_iii': 'Bloque III',
    'bloque_iv': 'Bloque IV',
    'rectorado': 'Rectorado',
    'barco': 'Barco',
    'chacabuco': 'Chacabuco y Pedernera',
    'normal': 'Escuela Normal Mixta',
    'comedor': 'Comedor Universitario',
}
PLANTAS = {'pb': 'Planta baja', 'p1': '1° Piso', 'p2': '2° Piso', 'p3': '3° Piso'}


def codigos_a_nombres(apps, schema_editor):
    """Edificio y planta dejan de ser códigos ('bloque_ii', 'pb') y pasan a ser el nombre visible."""
    Aula = apps.get_model('horarios', 'Aula')
    for aula in Aula.objects.all():
        aula.ubicacion = EDIFICIOS.get(aula.ubicacion, aula.ubicacion)
        aula.planta = PLANTAS.get(aula.planta, aula.planta)
        aula.save(update_fields=['ubicacion', 'planta'])


def nombres_a_codigos(apps, schema_editor):
    Aula = apps.get_model('horarios', 'Aula')
    edificios = {v: k for k, v in EDIFICIOS.items()}
    plantas = {v: k for k, v in PLANTAS.items()}
    for aula in Aula.objects.all():
        aula.ubicacion = edificios.get(aula.ubicacion, aula.ubicacion)
        aula.planta = plantas.get(aula.planta, aula.planta)
        aula.save(update_fields=['ubicacion', 'planta'])


class Migration(migrations.Migration):

    dependencies = [
        ('horarios', '0020_aula_texto_libre_y_aprobacion'),
    ]

    operations = [
        migrations.RunPython(codigos_a_nombres, nombres_a_codigos),
    ]
