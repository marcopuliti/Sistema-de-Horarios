"""
Carga aulas desde un archivo .xlsx, .csv o .tsv (por ejemplo, pegado desde una planilla).

Columnas (fila de encabezados, sin importar mayúsculas ni acentos):

    Edificio | Planta | Aula

- Edificio: si coincide con uno existente (por nombre o abreviatura, p. ej. "Comedor Univ."),
  se usa ese; si no, se crea como edificio nuevo.
- Planta: "Planta baja", "PB", "1° Piso", "2do piso", ... (puede quedar vacía).
- Aula: número o nombre, tal cual se mostrará ("Aula 51", "Aula Magna", ...).

Las aulas que ya existen (mismo edificio, planta y nombre) no se duplican.

Uso:
    python manage.py importar_aulas aulas.tsv --dry-run
    python manage.py importar_aulas aulas.xlsx
"""

import csv
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from horarios.utils import limpiar, normalizar
from horarios.models import Aula

COLUMNAS = {
    'edificio': {'edificio', 'ubicacion', 'bloque', 'lugar'},
    'planta':   {'planta', 'piso'},
    'aula':     {'aula', 'nombre', 'numero', 'numero / nombre'},
}


def _sin_puntuacion(texto):
    return re.sub(r'[^\w\s]', '', normalizar(texto)).strip()


def buscar_ubicacion(texto, existentes):
    """Devuelve el edificio tal como ya está escrito en el sistema si coincide (por nombre o
    por abreviaturas con punto: 'Comedor Univ.' → 'Comedor Universitario'); si no, el texto
    limpio como edificio nuevo. Solo las palabras que terminan en punto se toman como
    abreviatura, para que 'Bloque I' no coincida con 'Bloque II'."""
    if not _sin_puntuacion(texto):
        return None
    for edificio in existentes:
        if _sin_puntuacion(edificio) == _sin_puntuacion(texto):
            return edificio
    tokens = [(_sin_puntuacion(t), t.endswith('.')) for t in limpiar(texto).split(' ')]
    candidatos = []
    for edificio in existentes:
        palabras = _sin_puntuacion(edificio).split()
        if len(palabras) == len(tokens) and all(
                (palabra.startswith(tok) if abreviada else palabra == tok)
                for (tok, abreviada), palabra in zip(tokens, palabras)):
            candidatos.append(edificio)
    return candidatos[0] if len(candidatos) == 1 else limpiar(texto)


def buscar_planta(texto):
    """'Planta baja'/'PB' → 'Planta baja'; '2° Piso'/'2do piso'/'segundo piso' → '2° Piso';
    vacío → ''; otro texto ('Subsuelo') se conserva tal cual."""
    t = normalizar(texto)
    if not t:
        return ''
    if 'baja' in t or t in ('pb', 'p.b.', 'p. b.'):
        return 'Planta baja'
    palabras = {'primer': 1, 'primero': 1, 'segundo': 2, 'tercer': 3, 'tercero': 3, 'cuarto': 4}
    m = re.search(r'\d+', t)
    numero = int(m.group()) if m else next((n for p, n in palabras.items() if p in t), None)
    if numero and 'piso' in t or (numero and t.strip('°º. ').isdigit()):
        return f'{numero}° Piso'
    return limpiar(texto)


class Command(BaseCommand):
    help = 'Carga aulas desde un Excel/CSV/TSV con columnas Edificio, Planta y Aula'

    def add_arguments(self, parser):
        parser.add_argument('archivo', help='Ruta al .xlsx, .csv o .tsv')
        parser.add_argument('--dry-run', action='store_true', help='Muestra lo que haría sin guardar nada')

    def _leer_filas(self, archivo):
        if archivo.lower().endswith(('.csv', '.tsv', '.txt')):
            with open(archivo, encoding='utf-8-sig', newline='') as f:
                muestra = f.read(4096)
                f.seek(0)
                filas = list(csv.reader(f, csv.Sniffer().sniff(muestra, delimiters=',;\t')))
        else:
            import openpyxl
            try:
                wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
            except Exception as e:
                raise CommandError(f'No se pudo abrir {archivo}: {e}')
            filas = list(wb.worksheets[0].iter_rows(values_only=True))

        for i, fila in enumerate(filas[:10]):
            indices = {}
            for col, valor in enumerate(fila):
                for campo, alias in COLUMNAS.items():
                    if normalizar(valor) in alias and campo not in indices:
                        indices[campo] = col
            if {'edificio', 'aula'} <= indices.keys():
                datos = []
                for n, f in enumerate(filas[i + 1:], start=i + 2):
                    valores = {c: str(f[idx]).strip() if idx < len(f) and f[idx] is not None else ''
                               for c, idx in indices.items()}
                    valores.setdefault('planta', '')
                    if any(valores.values()):
                        datos.append((n, valores))
                return datos
        raise CommandError('No encontré la fila de encabezados: hacen falta "Edificio" y "Aula" (y opcionalmente "Planta").')

    def handle(self, *args, **options):
        filas = self._leer_filas(options['archivo'])
        creadas, existentes, problemas = [], [], []

        with transaction.atomic():
            for n, fila in filas:
                ubicacion = buscar_ubicacion(fila['edificio'], sorted(set(
                    Aula.objects.values_list('ubicacion', flat=True))))
                if ubicacion is None:
                    problemas.append(f'Fila {n}: falta el edificio.')
                    continue
                planta = buscar_planta(fila['planta'])
                nombre = re.sub(r'\s+', ' ', fila['aula']).strip()
                if not nombre:
                    problemas.append(f'Fila {n}: falta el nombre del aula.')
                    continue
                aula, creada = Aula.objects.get_or_create(ubicacion=ubicacion, planta=planta, nombre=nombre)
                (creadas if creada else existentes).append(str(aula))

            if options['dry_run']:
                transaction.set_rollback(True)

        out = self.stdout
        if options['dry_run']:
            out.write(self.style.WARNING('MODO PRUEBA (--dry-run): no se guardó nada.'))
        out.write(self.style.SUCCESS(f'Aulas nuevas ({len(creadas)}):'))
        for a in creadas:
            out.write(f'  + {a}')
        if existentes:
            out.write(f'Ya existían ({len(existentes)}):')
            for a in existentes:
                out.write(f'  = {a}')
        if problemas:
            out.write(self.style.ERROR(f'Filas no procesadas ({len(problemas)}):'))
            for p in problemas:
                out.write(f'  - {p}')
