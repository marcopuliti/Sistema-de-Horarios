"""Pantallas para el televisor de la facultad: horarios del curso de ingreso en Matemática con
estilo de tablero de aeropuerto. Se generan como imágenes JPG Full HD (1920×1080), que cualquier
televisor muestra desde un pendrive en modo presentación de fotos."""

import io
import os
import zipfile
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ANCHO, ALTO = 1920, 1080
FONDO = (11, 15, 20)
FONDO_ALTERNO = (20, 27, 36)
ROJO = (159, 29, 21)
AMBAR = (255, 190, 30)
BLANCO = (240, 240, 240)
GRIS = (150, 156, 165)

ALTO_FILA = 66
Y_FILAS = 246
Y_PIE = 1010
FILAS_POR_PANTALLA = (Y_PIE - 10 - Y_FILAS) // ALTO_FILA   # 11

COLUMNAS = [  # (título, x inicial, ancho)
    ('CARRERA', 40, 860),
    ('DÍA', 920, 250),
    ('HORARIO', 1185, 320),
    ('AULA', 1520, 360),
]

EMBLEMA = Path(__file__).parent / 'static' / 'horarios' / 'img' / 'emblema_fcfmyn_blanco.png'

ABREVIATURAS = [
    ('Tecnicatura Universitaria en ', 'Tec. Univ. en '),
    ('Licenciatura en ', 'Lic. en '),
    ('Profesorado en ', 'Prof. en '),
    ('Profesorado Universitario en ', 'Prof. Univ. en '),
    ('Ingeniería en ', 'Ing. en '),
    ('Ingeniería ', 'Ing. '),
    ('Ciencias ', 'Cs. '),
    (' con Orientación en ', ' – '),
]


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


def filas_matematica():
    """Una fila por bloque del curso de Matemática, agrupadas por carrera (orden alfabético).
    Las carreras sin horario cargado aparecen con 'A confirmar'."""
    from .models import BloqueIngreso, Carrera, HorarioBloque
    orden_dia = {d: i for i, (d, _) in enumerate(HorarioBloque.DIA_CHOICES)}
    dias = dict(HorarioBloque.DIA_CHOICES)
    grupos = []
    carreras = Carrera.objects.order_by('nombre').prefetch_related('bloques_ingreso__aula')
    for carrera in carreras:
        bloques = sorted((b for b in carrera.bloques_ingreso.all() if b.tipo == BloqueIngreso.MATEMATICA),
                         key=lambda b: (orden_dia.get(b.dia_semana, 99), b.hora_inicio))
        filas = [{
            'carrera': carrera.nombre,
            'dia': dias[b.dia_semana].upper(),
            'horario': f'{b.hora_inicio:%H:%M} – {b.hora_fin:%H:%M}',
            'aula': b.aula,
        } for b in bloques] or [{'carrera': carrera.nombre, 'dia': '', 'horario': 'A CONFIRMAR', 'aula': None,
                                 'sin_horario': True}]
        grupos.append(filas)
    return grupos


def _llenar(grupos, limite):
    pantallas, actual = [], []
    for filas in grupos:
        if actual and len(actual) + len(filas) > limite:
            pantallas.append(actual)
            actual = []
        while len(filas) > limite:
            pantallas.append(filas[:limite])
            filas = filas[limite:]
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


def _texto_aula(draw, aula, fuente, ancho):
    if aula is None:
        return ''
    for texto in (f'{aula.nombre} · {aula.lugar}', f'{aula.nombre} · {aula.ubicacion}', aula.nombre):
        if draw.textlength(texto, font=fuente) <= ancho:
            return texto
    return _ajustar(draw, aula.nombre, fuente, ancho)


def dibujar_pantalla(filas, numero, total, titulo, subtitulo='Curso de ingreso en Matemática · Horarios por carrera'):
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
    d.text((x_titulo, 100), subtitulo, font=_fuente(30), fill=(255, 225, 220))
    if total > 1:
        pagina = f'{numero}/{total}'
        f = _fuente(40, True)
        d.text((ANCHO - 40 - d.textlength(pagina, font=f), 52), pagina, font=f, fill=BLANCO)

    # Títulos de columnas
    f_col = _fuente(28, True)
    for nombre, x, _ in COLUMNAS:
        d.text((x, 184), nombre, font=f_col, fill=AMBAR)
    d.line([40, 230, ANCHO - 40, 230], fill=AMBAR, width=3)

    # Filas
    f_carrera, f_dato, f_aula = _fuente(33, True), _fuente(34, True), _fuente(30)
    anterior, grupo = None, -1
    for i, fila in enumerate(filas):
        y = Y_FILAS + i * ALTO_FILA
        nueva_carrera = fila['carrera'] != anterior
        if nueva_carrera:
            grupo += 1
        if grupo % 2:  # sombreado alternado por carrera (todas sus filas iguales)
            d.rectangle([20, y - 6, ANCHO - 20, y + ALTO_FILA - 6], fill=FONDO_ALTERNO)
        if nueva_carrera:
            if i:
                d.line([40, y - 7, ANCHO - 40, y - 7], fill=(55, 62, 72), width=2)
            (_, x, ancho) = COLUMNAS[0]
            d.text((x, y + 6), _ajustar(d, abreviar_carrera(fila['carrera']), f_carrera, ancho),
                   font=f_carrera, fill=BLANCO)
        anterior = fila['carrera']
        d.text((COLUMNAS[1][1], y + 5), fila['dia'], font=f_dato, fill=AMBAR)
        d.text((COLUMNAS[2][1], y + 5), fila['horario'], font=f_dato, fill=AMBAR)
        d.text((COLUMNAS[3][1], y + 8), _texto_aula(d, fila['aula'], f_aula, COLUMNAS[3][2]), font=f_aula, fill=BLANCO)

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


def generar_pantallas(titulo):
    paginas = paginar(filas_matematica())
    return [dibujar_pantalla(filas, i, len(paginas), titulo) for i, filas in enumerate(paginas, start=1)]


def zip_pantallas(titulo):
    """ZIP con ingreso_01.jpg, ingreso_02.jpg… (el televisor las muestra en orden de nombre)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for i, img in enumerate(generar_pantallas(titulo), start=1):
            jpg = io.BytesIO()
            img.save(jpg, 'JPEG', quality=92)
            zf.writestr(f'ingreso_{i:02d}.jpg', jpg.getvalue())
    return buffer.getvalue()


def titulo_por_defecto(hoy=None):
    """El ingreso es a principio de año: desde julio se prepara el del año siguiente."""
    hoy = hoy or date.today()
    return f'Ingreso {hoy.year + 1 if hoy.month >= 7 else hoy.year}'
