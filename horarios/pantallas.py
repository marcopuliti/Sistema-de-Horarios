"""Pantallas para el televisor de la facultad, con estilo de tablero de aeropuerto. Se generan
como imágenes JPG Full HD (1920×1080), que cualquier televisor muestra desde un pendrive en
modo presentación de fotos. Hay dos contenidos (CONTENIDOS):

- 'ingreso': curso de ingreso en Matemática, una fila por bloque agrupada por carrera.
- 'primer_anio': horarios de 1° año, 1° cuatrimestre (y anuales) de cada carrera, como una
  agenda semanal: una fila de título por carrera y debajo día, horario, materia y aula.
"""

import io
import os
import zipfile
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ANCHO, ALTO = 1920, 1080
FONDO = (11, 15, 20)
FONDO_ALTERNO = (20, 27, 36)
FONDO_TITULO = (52, 18, 15)
ROJO = (159, 29, 21)
AMBAR = (255, 190, 30)
BLANCO = (240, 240, 240)
GRIS = (150, 156, 165)
DIVISOR = (55, 62, 72)

ALTO_FILA = 66
Y_FILAS = 246
Y_PIE = 1010
FILAS_POR_PANTALLA = (Y_PIE - 10 - Y_FILAS) // ALTO_FILA   # 11

EMBLEMA = Path(__file__).parent / 'static' / 'horarios' / 'img' / 'emblema_fcfmyn_blanco.png'

ABREVIATURAS = [
    ('Tecnicatura Universitaria en ', 'Tec. Univ. en '),
    ('Licenciatura en ', 'Lic. en '),
    ('Profesorado Universitario en ', 'Prof. Univ. en '),
    ('Profesorado en ', 'Prof. en '),
    ('Ingeniería en ', 'Ing. en '),
    ('Ingeniería ', 'Ing. '),
    ('Ciencias ', 'Cs. '),
    (' con Orientación en ', ' – '),
    ('Sistemas de Información Geográfica', 'SIG'),
]

# Columnas de cada contenido: (título, clave de la fila, x, ancho, color, negrita, tamaño)
CONTENIDOS = {
    'ingreso': {
        'nombre': 'Ingreso – curso de Matemática',
        'archivo': 'ingreso',
        'subtitulo': 'Curso de ingreso en Matemática · Horarios por carrera',
        'columnas': [
            ('CARRERA', 'principal', 40, 860, BLANCO, True, 33),
            ('DÍA', 'dia', 920, 250, AMBAR, True, 34),
            ('HORARIO', 'horario', 1185, 320, AMBAR, True, 34),
            ('AULA', 'aula', 1520, 360, BLANCO, False, 30),
        ],
    },
    'primer_anio': {
        'nombre': '1° año – 1° cuatrimestre',
        'archivo': 'primer_anio',
        'subtitulo': 'Horarios de 1° año · 1° cuatrimestre (incluye materias anuales)',
        'columnas': [
            ('DÍA', 'principal', 40, 250, AMBAR, True, 34),
            ('HORARIO', 'horario', 305, 320, AMBAR, True, 34),
            ('MATERIA', 'materia', 640, 820, BLANCO, True, 31),
            ('AULA', 'aula', 1480, 400, BLANCO, False, 30),
        ],
    },
}


def _fuente(tamano, negrita=False):
    """Bitstream Vera (viene con reportlab, dependencia de xhtml2pdf): tiene acentos y ñ."""
    try:
        import reportlab
        nombre = 'VeraBd.ttf' if negrita else 'Vera.ttf'
        return ImageFont.truetype(os.path.join(os.path.dirname(reportlab.__file__), 'fonts', nombre), tamano)
    except (ImportError, OSError):
        return ImageFont.load_default(size=tamano)


def abreviar_carrera(nombre):
    for largo, corto in ABREVIATURAS:
        nombre = nombre.replace(largo, corto)
    return nombre


def _ajustar(draw, texto, fuente, ancho):
    """Recorta el texto con '…' para que entre en `ancho` píxeles."""
    if draw.textlength(texto, font=fuente) <= ancho:
        return texto
    while texto and draw.textlength(texto + '…', font=fuente) > ancho:
        texto = texto[:-1]
    return texto.rstrip() + '…'


def _orden_dia():
    from .models import HorarioBloque
    return ({d: i for i, (d, _) in enumerate(HorarioBloque.DIA_CHOICES)}, dict(HorarioBloque.DIA_CHOICES))


# ─── Datos ────────────────────────────────────────────────────────────────────

def filas_matematica():
    """Una fila por bloque del curso de Matemática, agrupadas por carrera (orden alfabético).
    Las carreras sin horario cargado aparecen con 'A CONFIRMAR'."""
    from .models import BloqueIngreso, Carrera
    orden_dia, dias = _orden_dia()
    grupos = []
    for carrera in Carrera.objects.order_by('nombre').prefetch_related('bloques_ingreso__aula'):
        bloques = sorted((b for b in carrera.bloques_ingreso.all() if b.tipo == BloqueIngreso.MATEMATICA),
                         key=lambda b: (orden_dia.get(b.dia_semana, 99), b.hora_inicio))
        # Comisiones del mismo día y horario en distintas aulas: una sola fila con todas las aulas
        franjas = {}
        for b in bloques:
            aulas = franjas.setdefault((b.dia_semana, b.hora_inicio, b.hora_fin), [])
            if b.aula and b.aula not in aulas:
                aulas.append(b.aula)
        filas = [{
            'principal': carrera.nombre, 'carrera': carrera.nombre,
            'dia': dias[dia].upper(),
            'horario': f'{inicio:%H:%M} – {fin:%H:%M}',
            'aula': aulas,
        } for (dia, inicio, fin), aulas in franjas.items()] or [{'principal': carrera.nombre, 'carrera': carrera.nombre, 'dia': '',
                                 'horario': 'A CONFIRMAR', 'aula': None}]
        grupos.append(filas)
    return grupos


def filas_primer_anio():
    """Por carrera (y por plan, si dos planes dictan 1° año): una fila de título y su semana de
    1° año, 1° cuatrimestre más las anuales, ordenada por día y hora. Las materias sin horario
    van al final con 'A CONFIRMAR'."""
    from .models import Carrera, Materia
    orden_dia, dias = _orden_dia()
    grupos = []
    for carrera in Carrera.objects.order_by('nombre').prefetch_related('planes'):
        planes = [p for p in carrera.planes.all() if p.dicta(1)]
        for plan in planes:
            titulo = abreviar_carrera(carrera.nombre)
            if len(planes) > 1:
                titulo += f' · {plan.nombre_corto}'
            materias = (Materia.objects.filter(plan=plan, ano=1, cuatrimestre__in=[1, 3])
                        .select_related('horario').prefetch_related('horario__bloques__aula').order_by('nombre'))
            bloques, sin_horario = [], []
            for m in materias:
                nombre = m.nombre + (' (anual)' if m.cuatrimestre == 3 else '')
                horario = getattr(m, 'horario', None)
                lista = list(horario.bloques.all()) if horario else []
                if not lista:
                    sin_horario.append(nombre)
                bloques += [(b, nombre) for b in lista]
            bloques.sort(key=lambda par: (orden_dia.get(par[0].dia_semana, 99), par[0].hora_inicio))
            filas = [{'titulo': titulo}]
            filas += [{
                'principal': dias[b.dia_semana].upper(),
                'horario': f'{b.hora_inicio:%H:%M} – {b.hora_fin:%H:%M}',
                'materia': nombre, 'aula': b.aula,
            } for b, nombre in bloques]
            # principal ' ': no se ve en la columna DÍA pero separa estas filas del último día
            filas += [{'principal': ' ', 'horario': 'A CONFIRMAR', 'materia': nombre, 'aula': None}
                      for nombre in sin_horario]
            if len(filas) == 1:
                filas.append({'principal': ' ', 'horario': 'A CONFIRMAR', 'materia': 'Horarios a confirmar', 'aula': None})
            grupos.append(filas)
    return grupos


def grupos_de(contenido):
    return filas_primer_anio() if contenido == 'primer_anio' else filas_matematica()


# ─── Reparto en pantallas ─────────────────────────────────────────────────────

def _llenar(grupos, limite):
    pantallas, actual = [], []
    for filas in grupos:
        if actual and len(actual) + len(filas) > limite:
            pantallas.append(actual)
            actual = []
        while len(filas) > limite:
            parte, filas = filas[:limite], filas[limite:]
            pantallas.append(parte)
            if parte[0].get('titulo') and filas:   # el resto de la carrera sigue con su título
                filas = [{'titulo': parte[0]['titulo'] + ' (cont.)'}] + filas
        actual.extend(filas)
    if actual or not pantallas:
        pantallas.append(actual)
    return pantallas


def paginar(grupos, por_pantalla=FILAS_POR_PANTALLA):
    """Reparte las filas en pantallas sin partir una carrera entre dos (salvo que no entre en una)
    y de forma pareja: mejor 4 pantallas de 9 filas que 3 llenas y una casi vacía."""
    minimo = _llenar(grupos, por_pantalla)
    total = sum(len(f) for f in grupos)
    if len(minimo) <= 1:
        return minimo
    objetivo = -(-total // len(minimo))  # techo
    for limite in range(objetivo, por_pantalla + 1):
        parejo = _llenar(grupos, limite)
        if len(parejo) == len(minimo):
            return parejo
    return minimo


# ─── Dibujo ───────────────────────────────────────────────────────────────────

def _opciones_varias_aulas(aulas):
    """Textos posibles para varias aulas (comisiones), del más completo al más corto:
    'Aulas 51 / 57 / 58 · Bloque II' (si comparten edificio) y 'Aulas 51 / 57 / 58'."""
    nombres = [a.nombre for a in aulas]
    if all(n.lower().startswith('aula ') for n in nombres):
        corto = 'Aulas ' + ' / '.join(n[5:] for n in nombres)
    else:
        corto = ' / '.join(nombres)
    edificios = {a.ubicacion for a in aulas}
    return ([f'{corto} · {edificios.pop()}'] if len(edificios) == 1 else []) + [corto]


def _texto_aula(draw, aula, fuente, ancho):
    if isinstance(aula, list):  # lista de aulas de una franja
        if not aula:
            return ''
        if len(aula) > 1:
            opciones = _opciones_varias_aulas(aula)
            for texto in opciones:
                if draw.textlength(texto, font=fuente) <= ancho:
                    return texto
            return _ajustar(draw, opciones[-1], fuente, ancho)
        aula = aula[0]
    if aula is None:
        return ''
    for texto in (f'{aula.nombre} · {aula.lugar}', f'{aula.nombre} · {aula.ubicacion}', aula.nombre):
        if draw.textlength(texto, font=fuente) <= ancho:
            return texto
    return _ajustar(draw, aula.nombre, fuente, ancho)


def dibujar_pantalla(filas, numero, total, titulo, contenido='ingreso'):
    config = CONTENIDOS[contenido]
    img = Image.new('RGB', (ANCHO, ALTO), FONDO)
    d = ImageDraw.Draw(img)

    # Encabezado rojo con el emblema de la facultad
    d.rectangle([0, 0, ANCHO, 150], fill=ROJO)
    x_titulo = 40
    if EMBLEMA.exists():
        emblema = Image.open(EMBLEMA).convert('RGBA')
        emblema.thumbnail((140, 112))
        img.paste(emblema, (40, (150 - emblema.height) // 2), emblema)
        x_titulo = 40 + emblema.width + 30
    d.text((x_titulo, 22), titulo.upper(), font=_fuente(64, True), fill=BLANCO)
    d.text((x_titulo, 100), config['subtitulo'], font=_fuente(30), fill=(255, 225, 220))
    if total > 1:
        pagina = f'{numero}/{total}'
        f = _fuente(40, True)
        d.text((ANCHO - 40 - d.textlength(pagina, font=f), 52), pagina, font=f, fill=BLANCO)

    # Títulos de columnas
    f_col = _fuente(28, True)
    for nombre, _, x, *_ in config['columnas']:
        d.text((x, 184), nombre, font=f_col, fill=AMBAR)
    d.line([40, 230, ANCHO - 40, 230], fill=AMBAR, width=3)

    # Filas: el sombreado alterna cuando cambia la primera columna (carrera o día)
    fuentes = {(n, t): _fuente(t, n) for *_, n, t in config['columnas']}
    f_titulo = _fuente(34, True)
    anterior, bloque = None, -1
    for i, fila in enumerate(filas):
        y = Y_FILAS + i * ALTO_FILA
        if 'titulo' in fila:
            d.rectangle([20, y - 6, ANCHO - 20, y + ALTO_FILA - 6], fill=FONDO_TITULO)
            d.rectangle([20, y - 6, 28, y + ALTO_FILA - 6], fill=ROJO)
            d.text((44, y + 6), _ajustar(d, fila['titulo'], f_titulo, ANCHO - 100), font=f_titulo, fill=BLANCO)
            anterior, bloque = None, -1
            continue
        cambia = fila['principal'] != anterior
        if cambia:
            bloque += 1
        if bloque % 2:
            d.rectangle([20, y - 6, ANCHO - 20, y + ALTO_FILA - 6], fill=FONDO_ALTERNO)
        if cambia and anterior is not None:
            d.line([40, y - 7, ANCHO - 40, y - 7], fill=DIVISOR, width=2)
        for _, clave, x, ancho, color, negrita, tamano in config['columnas']:
            fuente = fuentes[(negrita, tamano)]
            if clave == 'principal':
                if not cambia:
                    continue
                valor = abreviar_carrera(fila['principal']) if contenido == 'ingreso' else fila['principal']
            elif clave == 'aula':
                valor = _texto_aula(d, fila.get('aula'), fuente, ancho)
            else:
                valor = fila.get(clave, '')
            d.text((x, y + 6), _ajustar(d, valor, fuente, ancho), font=fuente, fill=color)
        anterior = fila['principal']

    if not filas:
        f = _fuente(40, True)
        msg = 'Horarios a confirmar'
        d.text(((ANCHO - d.textlength(msg, font=f)) // 2, 500), msg, font=f, fill=AMBAR)

    # Pie
    d.line([40, Y_PIE, ANCHO - 40, Y_PIE], fill=ROJO, width=3)
    f_pie = _fuente(26)
    d.text((40, Y_PIE + 22), 'Facultad de Ciencias Físico Matemáticas y Naturales · UNSL', font=f_pie, fill=GRIS)
    actualizado = f'Actualizado: {date.today():%d/%m/%Y}'
    d.text((ANCHO - 40 - d.textlength(actualizado, font=f_pie), Y_PIE + 22), actualizado, font=f_pie, fill=GRIS)
    return img


def generar_pantallas(titulo, contenido='ingreso'):
    paginas = paginar(grupos_de(contenido))
    return [dibujar_pantalla(filas, i, len(paginas), titulo, contenido) for i, filas in enumerate(paginas, start=1)]


def zip_pantallas(titulo, contenido='ingreso'):
    """ZIP con <contenido>_01.jpg, _02.jpg… (el televisor las muestra en orden de nombre)."""
    prefijo = CONTENIDOS[contenido]['archivo']
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for i, img in enumerate(generar_pantallas(titulo, contenido), start=1):
            jpg = io.BytesIO()
            img.save(jpg, 'JPEG', quality=92)
            zf.writestr(f'{prefijo}_{i:02d}.jpg', jpg.getvalue())
    return buffer.getvalue()


def _anio_lectivo(hoy=None):
    """Desde julio se preparan las pantallas del año siguiente (el ingreso y el 1° cuatrimestre
    son a principio de año)."""
    hoy = hoy or date.today()
    return hoy.year + 1 if hoy.month >= 7 else hoy.year


def titulo_por_defecto(hoy=None, contenido='ingreso'):
    anio = _anio_lectivo(hoy)
    if contenido == 'primer_anio':
        return f'1° año · 1° cuatrimestre {anio}'
    return f'Ingreso {anio}'
