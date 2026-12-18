"""
Crea cuentas de directores de carrera a partir de un Excel (.xlsx) o CSV.

Columnas (fila de encabezados, sin importar mayúsculas ni acentos):

    Carrera | Nombre | Apellido (opcional) | Email

- Carrera: código (p. ej. 03062) o nombre completo tal como está en el sistema.
- Nombre: si no hay columna Apellido, se separa solo: "Apellido, Nombre" o con el
  apellido en MAYÚSCULAS ("Roberto KIESSLING"). Los títulos (Dr., Mg., Ing., ...) se quitan.
- Email: usuario y contraseña inicial; al ingresar el sistema obliga a cambiarla.

Si la cuenta ya existe se le agrega el rol director y la carrera, sin tocar su contraseña.

Uso:
    python manage.py importar_directores directores.xlsx --dry-run
    python manage.py importar_directores directores.xlsx [--creado-por admin]
"""

import csv
import re

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from horarios.management.commands.importar_docentes import normalizar, separar_nombre
from horarios.models import Carrera, DirectorCarrera, PerfilEditor

COLUMNAS = {
    'carrera':  {'carrera'},
    'nombre':   {'nombre', 'director', 'directora', 'nombre y apellido', 'apellido y nombre'},
    'apellido': {'apellido', 'apellidos'},
    'email':    {'email', 'e-mail', 'mail', 'correo', 'correo electronico'},
}
OBLIGATORIAS = ('carrera', 'nombre', 'email')

TITULOS = re.compile(r'^(?:(?:mg|mcs|msc|ms|ing|dr|dra|lic|prof|profa|arq|tec|sr|sra)\.?\s+)+', re.IGNORECASE)


def _capitalizar(texto):
    return texto.title() if texto.isupper() else texto


def separar_nombre_director(nombre):
    """'Mg. Ing. Roberto KIESSLING DURAN' → ('Roberto', 'Kiessling Duran')."""
    nombre = TITULOS.sub('', re.sub(r'\s+', ' ', nombre or '').strip())
    if ',' in nombre:
        nombres, apellido = separar_nombre(nombre)
        return _capitalizar(nombres), _capitalizar(apellido)
    palabras = nombre.split(' ')
    mayus = [i for i, p in enumerate(palabras) if len(p) > 1 and p.isupper()]
    if mayus and mayus[0] > 0:
        return ' '.join(palabras[:mayus[0]]), _capitalizar(' '.join(palabras[mayus[0]:]))
    return nombre[:150], ''


class Command(BaseCommand):
    help = 'Crea cuentas de directores de carrera desde un Excel/CSV (carrera, nombre, email)'

    def add_arguments(self, parser):
        parser.add_argument('archivo', help='Ruta al .xlsx o .csv')
        parser.add_argument('--creado-por', help='Username del admin que figura como creador de las cuentas')
        parser.add_argument('--dry-run', action='store_true', help='Muestra lo que haría sin guardar nada')

    def _leer_filas(self, archivo):
        if archivo.lower().endswith('.csv'):
            with open(archivo, encoding='utf-8-sig', newline='') as f:
                muestra = f.read(4096)
                f.seek(0)
                dialecto = csv.Sniffer().sniff(muestra, delimiters=',;\t')
                filas = list(csv.reader(f, dialecto))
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
            if all(c in indices for c in OBLIGATORIAS):
                datos = []
                for n, f in enumerate(filas[i + 1:], start=i + 2):
                    valores = {c: str(f[idx]).strip() if idx < len(f) and f[idx] is not None else ''
                               for c, idx in indices.items()}
                    valores.setdefault('apellido', '')
                    if any(valores.values()):
                        datos.append((n, valores))
                return datos
        raise CommandError('No encontré la fila de encabezados: hacen falta "Carrera", "Nombre" y "Email".')

    def handle(self, *args, **options):
        filas = self._leer_filas(options['archivo'])
        dry_run = options['dry_run']

        creado_por = None
        if options.get('creado_por'):
            creado_por = User.objects.filter(username=options['creado_por']).first()
            if creado_por is None:
                raise CommandError(f'No existe el usuario "{options["creado_por"]}".')
        try:
            grupo = Group.objects.get(name='director')
        except Group.DoesNotExist:
            raise CommandError('No existe el grupo "director". Corré primero: python manage.py migrate')

        carreras = {}
        for c in Carrera.objects.all():
            carreras[normalizar(c.codigo)] = c
            carreras[normalizar(c.nombre)] = c

        creados, existentes, vinculos, problemas, avisos = [], [], 0, [], []

        with transaction.atomic():
            for n, fila in filas:
                email = fila['email'].lower()
                try:
                    validate_email(email)
                except ValidationError:
                    problemas.append(f'Fila {n}: email inválido "{fila["email"]}".')
                    continue
                carrera = carreras.get(normalizar(fila['carrera']))
                if carrera is None:
                    problemas.append(f'Fila {n}: no encontré la carrera "{fila["carrera"]}" '
                                     f'(usá el código o el nombre completo).')
                    continue

                usuario = User.objects.filter(username__iexact=email).first()
                if usuario is None:
                    por_email = list(User.objects.filter(email__iexact=email)[:2])
                    if len(por_email) > 1:
                        problemas.append(f'Fila {n}: hay más de una cuenta con el email {email}.')
                        continue
                    usuario = por_email[0] if por_email else None

                if usuario is None:
                    if fila['apellido']:
                        nombre, apellido = TITULOS.sub('', fila['nombre']).strip(), fila['apellido']
                    else:
                        nombre, apellido = separar_nombre_director(fila['nombre'])
                    usuario = User(username=email, email=email,
                                   first_name=nombre[:150], last_name=apellido[:150])
                    usuario.set_password(email)
                    usuario.save()
                    PerfilEditor.objects.create(usuario=usuario, creado_por=creado_por)
                    creados.append(f'{email}  ({usuario.get_full_name()})  → {carrera.codigo} {carrera.nombre}')
                else:
                    existentes.append(f'{usuario.username}  → {carrera.codigo} {carrera.nombre}')
                usuario.groups.add(grupo)

                otros = DirectorCarrera.objects.filter(carrera=carrera).exclude(usuario=usuario)
                if otros.exists():
                    nombres = ', '.join(d.usuario.username for d in otros.select_related('usuario'))
                    avisos.append(f'Fila {n}: {carrera.nombre} ya tenía como director/a a {nombres}; '
                                  f'quedan ambos.')
                _, creado = DirectorCarrera.objects.get_or_create(usuario=usuario, carrera=carrera)
                vinculos += creado

            if dry_run:
                transaction.set_rollback(True)

        out = self.stdout
        out.write('')
        if dry_run:
            out.write(self.style.WARNING('MODO PRUEBA (--dry-run): no se guardó nada.'))
        out.write(self.style.SUCCESS(f'Cuentas nuevas ({len(creados)}):'))
        for c in creados:
            out.write(f'  + {c}')
        if existentes:
            out.write(f'Cuentas existentes a las que se suma el rol director ({len(existentes)}):')
            for e in existentes:
                out.write(f'  = {e}')
        out.write(self.style.SUCCESS(f'Vínculos director–carrera nuevos: {vinculos}'))
        for titulo, lista, estilo in (('Avisos', avisos, self.style.WARNING),
                                      ('Filas no procesadas', problemas, self.style.ERROR)):
            if lista:
                out.write('')
                out.write(estilo(f'{titulo} ({len(lista)}):'))
                for x in lista:
                    out.write(f'  - {x}')
