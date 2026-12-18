"""
Aplica la fila del año en curso de los planes de transición a los años en dictado de cada plan.
El sitio ya lo hace solo una vez por día; este comando sirve para forzarlo o para probar otro año.

Uso:
    python manage.py aplicar_transiciones
    python manage.py aplicar_transiciones --anio 2027
"""

from django.core.management.base import BaseCommand

from horarios.transicion import aplicar_planes_de_transicion, anio_actual


class Command(BaseCommand):
    help = 'Aplica la fila del año en curso de los planes de transición'

    def add_arguments(self, parser):
        parser.add_argument('--anio', type=int, help='Año calendario a aplicar (por defecto, el actual)')

    def handle(self, *args, **options):
        anio = options.get('anio') or anio_actual()
        n = aplicar_planes_de_transicion(anio=anio)
        self.stdout.write(self.style.SUCCESS(f'Año {anio}: {n} plan(es) actualizado(s).'))
