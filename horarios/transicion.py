"""Planes de transición: la fila del año calendario en curso define qué años de cada plan
se dictan (PlanEstudio.dicta_ano_N). Se aplica al guardar la tabla y una vez por día."""

import logging

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from .models import ANOS_POSIBLES, PlanTransicion, TransicionDictado

log = logging.getLogger(__name__)


def anio_actual():
    return timezone.localdate().year


def fila_vigente(transicion, anio=None):
    """{plan_id: celda} de la fila del año pedido (o del actual); vacío si no hay fila."""
    anio = anio or anio_actual()
    return {c.plan_id: c for c in transicion.celdas.filter(anio=anio).select_related('plan')}


@transaction.atomic
def aplicar_planes_de_transicion(anio=None, carrera=None):
    """Copia la fila de `anio` (por defecto el actual) de cada plan de transición a los años en
    dictado de sus planes. Los planes sin celda ese año, o las carreras sin fila para ese año,
    no se tocan. Devuelve la cantidad de planes modificados."""
    anio = anio or anio_actual()
    transiciones = PlanTransicion.objects.select_related('carrera')
    if carrera is not None:
        transiciones = transiciones.filter(carrera=carrera)
    modificados = 0
    for transicion in transiciones:
        celdas = TransicionDictado.objects.filter(transicion=transicion, anio=anio).select_related('plan')
        for celda in celdas:
            plan = celda.plan
            cambios = [f'dicta_ano_{a}' for a in ANOS_POSIBLES
                       if getattr(plan, f'dicta_ano_{a}') != getattr(celda, f'dicta_ano_{a}')]
            if cambios:
                for campo in cambios:
                    setattr(plan, campo, getattr(celda, campo))
                plan.save(update_fields=cambios)
                modificados += 1
        if celdas.exists() and transicion.anio_aplicado != anio:
            transicion.anio_aplicado = anio
            transicion.save(update_fields=['anio_aplicado'])
    return modificados


class AplicarTransicionesMiddleware:
    """Una vez por día (y por proceso) aplica la fila del año en curso: así, al empezar
    un año nuevo, los años en dictado cambian solos sin que nadie toque nada."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clave = f'transiciones-aplicadas-{timezone.localdate().isoformat()}'
        if not cache.get(clave):
            try:
                aplicar_planes_de_transicion()
            except Exception:  # nunca romper una página por esto
                log.exception('No se pudieron aplicar los planes de transición')
            else:
                cache.set(clave, True, 60 * 60 * 24)
        return self.get_response(request)
