import io
from django.shortcuts import render, get_object_or_404, redirect
from django.db import transaction
from django.urls import reverse, reverse_lazy
from django.contrib import messages
from django.contrib.auth.views import PasswordChangeView
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.contrib.auth.models import User
from django.db.models import Count, Prefetch, Q
from .models import (
    Carrera, Materia, Horario, HorarioBloque, Aula, PlanEstudio, PlanTransicion, TransicionDictado, BloqueIngreso, ConsultaIngreso,
    q_materias_en_dictado,
)
from .transicion import aplicar_planes_de_transicion, anio_actual, fila_vigente
from .forms import (
    CarreraForm, MateriaForm, HorarioForm, HorarioBloqueFormSet, AulaForm, PlanEstudioForm,
    HorarioFiltroForm, bloques_ingreso_formset, ConsultaIngresoForm,
    UsuarioCrearForm, UsuarioEditarForm, CambiarPasswordForm,
)
from .middleware import SESSION_DEBE_CAMBIAR_PASSWORD
from .decorators import (
    admin_required, director_or_admin_required, panel_required,
    is_admin, is_director, is_coordinador_ingreso, puede_editar_ingreso,
    filtro_materias_editables, puede_editar_materia,
)

DIA_ORDER = {d: i for i, (d, _) in enumerate(HorarioBloque.DIA_CHOICES)}


# ─── Cuenta propia ────────────────────────────────────────────────────────────

class CambiarPasswordView(PasswordChangeView):
    form_class = CambiarPasswordForm
    template_name = 'horarios/password_change.html'
    success_url = reverse_lazy('home')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['forzado'] = bool(self.request.session.get(SESSION_DEBE_CAMBIAR_PASSWORD))
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.pop(SESSION_DEBE_CAMBIAR_PASSWORD, None)
        messages.success(self.request, 'Contraseña actualizada correctamente.')
        return response

    def get_success_url(self):
        if self.request.user.is_superuser or self.request.user.groups.exists():
            return reverse('panel_dashboard')
        return super().get_success_url()


# ─── Vistas públicas ──────────────────────────────────────────────────────────

def home(request):
    carreras = (Carrera.objects.annotate(n_materias=Count('planes__materias'))
                .prefetch_related('planes').order_by('nombre'))
    return render(request, 'horarios/home.html', {'carreras': carreras})


def plan_estudio(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)
    # El plan por defecto primero en el selector
    planes = sorted(carrera.planes.order_by('codigo', 'pk'),
                    key=lambda p: p.pk != carrera.plan_por_defecto_id)

    # Plan elegido por el usuario (?plan=<id>) o, si no, el plan por defecto
    plan_sel = None
    plan_param = request.GET.get('plan', '')
    if plan_param.isdigit():
        plan_sel = next((p for p in planes if p.pk == int(plan_param)), None)
    if plan_sel is None:
        plan_sel = carrera.plan_a_mostrar()

    materias = Materia.objects.filter(plan=plan_sel).order_by('ano', 'cuatrimestre', 'nombre')

    # Construir estructura: {ano: {1: [...], 2: [...], 3: [...]}} con los años del plan elegido
    anos_plan = range(1, (plan_sel.duracion_anos if plan_sel else 0) + 1)
    plan = {ano: {1: [], 2: [], 3: []} for ano in anos_plan}
    for m in materias:
        if m.ano in plan:
            plan[m.ano][m.cuatrimestre].append(m)

    # Convertir a lista ordenada para el template
    anos = [
        {
            'numero':    ano,
            'primer':    plan[ano][1],
            'segundo':   plan[ano][2],
            'anual':     plan[ano][3],
            'total':     len(plan[ano][1]) + len(plan[ano][2]) + len(plan[ano][3]),
            'en_dictado': plan_sel.dicta(ano) if plan_sel else False,
        }
        for ano in anos_plan
    ]

    return render(request, 'horarios/plan_estudio.html', {
        'carrera':       carrera,
        'anos':          anos,
        'total_materias': materias.count(),
        'planes':        planes,
        'plan_sel':      plan_sel,
    })


_CAL_PX_PER_HOUR = 80
_CAL_COLORS = [
    'cal-blue', 'cal-green', 'cal-red', 'cal-orange',
    'cal-purple', 'cal-teal', 'cal-pink', 'cal-indigo',
]
_DIA_DISPLAY = dict(HorarioBloque.DIA_CHOICES)


def aula_list(request):
    # Las aulas propuestas que todavía no revisó un admin no se listan
    aulas = Aula.objects.filter(aprobada=True).annotate(n_bloques=Count('bloques'))
    return render(request, 'horarios/aula_list.html', {'aulas': aulas})


def aula_detail(request, pk):
    aula = get_object_or_404(Aula, pk=pk)

    bloques = (
        HorarioBloque.objects
        .filter(aula=aula)
        .select_related('horario__materia')
        .order_by('dia_semana', 'hora_inicio')
    )

    # Agrupar bloques por (dia, inicio, fin, nombre de materia) para fusionar
    # materias homónimas de distintas carreras en una sola entrada visual.
    merged = {}
    for bloque in bloques:
        h = bloque.horario
        key = (bloque.dia_semana, bloque.hora_inicio, bloque.hora_fin, h.materia.nombre)
        if key not in merged:
            merged[key] = {
                'materia':     h.materia.nombre,
                'hora_inicio': bloque.hora_inicio,
                'hora_fin':    bloque.hora_fin,
                '_docentes':   {h.materia.docente_nombre.strip().lower()},
                '_docente_obj': h.materia.docente_nombre.strip(),
            }
        else:
            merged[key]['_docentes'].add(h.materia.docente_nombre.strip().lower())

    bloques_por_dia = {}
    for (dia, *_), entry in merged.items():
        # Mostrar docente solo si todos los fusionados tienen el mismo
        docentes = entry['_docentes'] - {''}
        if len(docentes) == 1:
            entry['docente'] = entry['_docente_obj']
        else:
            entry['docente'] = ''
        del entry['_docentes']
        del entry['_docente_obj']
        bloques_por_dia.setdefault(dia, []).append(entry)

    todos = [b for lista in bloques_por_dia.values() for b in lista]
    min_min, total_height, time_labels = _rango_grilla(todos)
    horarios_agrupados = _posicionar(bloques_por_dia, min_min)

    return render(request, 'horarios/aula_detail.html', {
        'aula':              aula,
        'hay_bloques':       bool(todos),
        'horarios_agrupados': horarios_agrupados,
        'time_labels':       time_labels,
        'total_height':      total_height,
    })


def _entero(valor, por_defecto):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return por_defecto


def _bloques_por_dia(horarios):
    """{dia: [entrada, ...]} con los bloques de los horarios dados, ordenados por hora. Las
    comisiones (misma materia, mismo día y horario, distinta aula) quedan en una sola entrada."""
    bloques_por_dia = {}
    for h in horarios:
        for bloque in h.bloques.all():
            bloques_por_dia.setdefault(bloque.dia_semana, []).append({
                'materia': h.materia.nombre,
                'docente': h.materia.docente_nombre,
                'docente_email': h.materia.docente_email,
                'aulas': [bloque.aula] if bloque.aula else [],
                'primer_dia': h.primer_dia_actividades,
                'hora_inicio': bloque.hora_inicio,
                'hora_fin': bloque.hora_fin,
            })
    return _fusionar_comisiones(bloques_por_dia)


def _fusionar_comisiones(bloques_por_dia):
    """Junta las entradas con la misma materia, día y horario (comisiones en distintas aulas)
    en una sola con todas sus aulas; así no se dibujan una encima de la otra."""
    resultado = {}
    for dia, entradas in bloques_por_dia.items():
        por_clave = {}
        for e in entradas:
            clave = (e['materia'], e['hora_inicio'], e['hora_fin'])
            if clave not in por_clave:
                por_clave[clave] = {**e, 'aulas': list(e.get('aulas', []))}
                continue
            unida = por_clave[clave]
            for aula in e.get('aulas', []):
                if all(a.pk != aula.pk for a in unida['aulas']):
                    unida['aulas'].append(aula)
            if unida.get('docente') != e.get('docente'):
                unida['docente'] = ''
        resultado[dia] = sorted(por_clave.values(), key=lambda b: (b['hora_inicio'], b['hora_fin']))
    return resultado


def _minutos(t):
    return t.hour * 60 + t.minute


_CAL_INICIO, _CAL_FIN = 8 * 60, 20 * 60  # la grilla muestra siempre de 8 a 20


def _rango_grilla(entradas):
    """(min_min, total_height, time_labels): de 8:00 a 20:00, estirado si algún bloque queda afuera."""
    min_min = min([_CAL_INICIO] + [_minutos(b['hora_inicio']) // 60 * 60 for b in entradas])
    max_min = max([_CAL_FIN] + [(_minutos(b['hora_fin']) + 59) // 60 * 60 for b in entradas])
    total_height = (max_min - min_min) * _CAL_PX_PER_HOUR // 60
    time_labels = [
        {'label': f"{h:02d}:00", 'top': (h * 60 - min_min) * _CAL_PX_PER_HOUR // 60}
        for h in range(min_min // 60, max_min // 60 + 1)
    ]
    return min_min, total_height, time_labels


def _repartir_carriles(bloques):
    """Bloques del mismo día que se superponen van lado a lado: a cada uno le asigna `izq` y
    `ancho` (porcentajes como texto con punto, para el CSS) y `carriles` (cuántos comparten)."""
    def cerrar(grupo):
        carriles = max(b['_carril'] for b in grupo) + 1
        for b in grupo:
            b['carriles'] = carriles
            b['izq'] = f"{b['_carril'] * 100 / carriles:.3f}"
            b['ancho'] = f"{100 / carriles:.3f}"

    grupo, fines, fin_grupo = [], [], None
    for b in sorted(bloques, key=lambda b: (b['hora_inicio'], b['hora_fin'])):
        inicio, fin = _minutos(b['hora_inicio']), _minutos(b['hora_fin'])
        if grupo and inicio >= fin_grupo:
            cerrar(grupo)
            grupo, fines, fin_grupo = [], [], None
        carril = next((i for i, f in enumerate(fines) if f <= inicio), len(fines))
        if carril == len(fines):
            fines.append(fin)
        else:
            fines[carril] = fin
        b['_carril'] = carril
        grupo.append(b)
        fin_grupo = fin if fin_grupo is None else max(fin_grupo, fin)
    if grupo:
        cerrar(grupo)


def _posicionar(bloques_por_dia, min_min):
    """Calcula top/height/color de cada bloque relativo al inicio de la grilla (min_min), qué
    líneas entran (aulas, edificio, docente) y reparte lado a lado los que se superponen."""
    todos = [b for bloques in bloques_por_dia.values() for b in bloques]
    materias_unicas = sorted({b['materia'] for b in todos})
    color_map = {m: _CAL_COLORS[i % len(_CAL_COLORS)] for i, m in enumerate(materias_unicas)}
    for b in todos:
        inicio, fin = _minutos(b['hora_inicio']), _minutos(b['hora_fin'])
        b['top'] = (inicio - min_min) * _CAL_PX_PER_HOUR // 60
        b['height'] = max(28, (fin - inicio) * _CAL_PX_PER_HOUR // 60)
        b['color'] = color_map[b['materia']]
        aulas = b.setdefault('aulas', [])
        lugares = {a.lugar for a in aulas}
        b['lugar'] = lugares.pop() if len(lugares) == 1 else ''
        b['aulas_texto'] = ' / '.join(a.nombre for a in aulas)
        b['aulas_completas'] = ', '.join(str(a) for a in aulas)
        # Alto de cada línea ≈ 15 px (nombre 16, más 8 de margen): nombre y horario siempre
        usado = 8 + 16 + 15 + 15 * len(aulas)
        b['mostrar_lugar'] = bool(b['lugar']) and b['height'] >= usado + 15
        usado += 15 if b['mostrar_lugar'] else 0
        b['mostrar_docente'] = bool(b.get('docente')) and b['height'] >= usado + 15
    for bloques in bloques_por_dia.values():
        _repartir_carriles(bloques)
    # Siempre todos los días de la semana, tengan bloques o no
    return [
        {'dia': dia, 'dia_display': _DIA_DISPLAY[dia], 'bloques': bloques_por_dia.get(dia, [])}
        for dia, _ in HorarioBloque.DIA_CHOICES
    ]


def carrera_detail(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)

    # Planes de la carrera (como mucho dos): primero el plan por defecto
    por_defecto = carrera.plan_a_mostrar()
    planes = sorted(carrera.planes.all(), key=lambda p: (por_defecto is None or p.pk != por_defecto.pk, p.pk))
    varios_planes = len(planes) > 1

    # Pestañas: solo los años que dicta algún plan (si no dicta ninguno, todos)
    anos_dictados = sorted({a for p in planes for a in p.anos_dictados})
    duracion = max((p.duracion_anos for p in planes), default=1)
    ano_range = anos_dictados or list(range(1, duracion + 1))
    ano_tabs = [
        {'ano': a, 'planes': [p.nombre_corto for p in planes if p.dicta(a)] if varios_planes else []}
        for a in ano_range
    ]

    ano = _entero(request.GET.get('ano'), ano_range[0])
    ano = max(1, min(ano, duracion))
    cuatrimestre = max(1, min(_entero(request.GET.get('cuatrimestre'), 1), 2))

    # Una columna por cada plan que dicta este año. Incluir anuales (cuatrimestre=3).
    planes_que_dictan = [p for p in planes if p.dicta(ano)]
    horarios = list(
        Horario.objects
        .filter(
            materia__plan__in=planes_que_dictan,
            materia__ano=ano,
            materia__cuatrimestre__in=[cuatrimestre, 3],
        )
        .select_related('materia__plan')
        .prefetch_related('bloques')
    )
    por_plan = {p.pk: _bloques_por_dia([h for h in horarios if h.materia.plan_id == p.pk])
                for p in planes_que_dictan}

    # Mismo rango horario en todas las columnas (de 8 a 20, o más si hace falta) para que queden alineadas
    todos = [b for dias in por_plan.values() for bloques in dias.values() for b in bloques]
    min_min, total_height, time_labels = _rango_grilla(todos)

    columnas = []
    for plan in planes_que_dictan:
        horarios_plan = [h for h in horarios if h.materia.plan_id == plan.pk]
        columnas.append({
            'plan': plan,
            'es_por_defecto': por_defecto is not None and plan.pk == por_defecto.pk,
            'horarios_agrupados': _posicionar(por_plan[plan.pk], min_min),
            'hay_bloques': any(por_plan[plan.pk].values()),
            # Materias con su docente responsable, contacto e inicio de actividades
            'materias': sorted(
                [{'materia': h.materia.nombre, 'docente': h.materia.docente_nombre,
                  'email': h.materia.docente_email, 'fecha': h.primer_dia_actividades} for h in horarios_plan],
                key=lambda x: (x['fecha'], x['materia']),
            ),
        })

    return render(request, 'horarios/carrera_detail.html', {
        'carrera': carrera,
        'ano': ano,
        'cuatrimestre': cuatrimestre,
        'ano_tabs': ano_tabs,
        'columnas': columnas,
        'dos_columnas': len(columnas) > 1,
        'varios_planes': varios_planes,
        'time_labels': time_labels,
        'total_height': total_height,
    })


# ─── Ingreso ──────────────────────────────────────────────────────────────────

def _calendario_ingreso(bloques, consultas=()):
    """Arma la grilla semanal (mismo formato que el calendario de carrera) para los bloques de
    ingreso de una carrera y las clases de consulta (comunes a todas). Las comisiones del mismo
    horario en distintas aulas quedan en un solo bloque con todas las aulas."""
    bloques_por_dia = {}
    for b in bloques:
        bloques_por_dia.setdefault(b.dia_semana, []).append({
            'materia': b.get_tipo_display(), 'docente': '', 'aulas': [b.aula] if b.aula else [],
            'hora_inicio': b.hora_inicio, 'hora_fin': b.hora_fin,
        })
    for c in consultas:
        bloques_por_dia.setdefault(c.dia_semana, []).append({
            'materia': 'Clase de consulta', 'docente': '', 'aulas': list(c.aulas.all()),
            'hora_inicio': c.hora_inicio, 'hora_fin': c.hora_fin,
        })
    bloques_por_dia = _fusionar_comisiones(bloques_por_dia)
    todos = [b for lista in bloques_por_dia.values() for b in lista]
    if not todos:
        return None
    min_min, total_height, time_labels = _rango_grilla(todos)
    return {'dias': _posicionar(bloques_por_dia, min_min), 'total_height': total_height, 'time_labels': time_labels}


def _agrupar_comisiones(bloques):
    """Bloques de ingreso del mismo día y horario → una línea con todas sus aulas (comisiones)."""
    grupos = {}
    for b in bloques:
        g = grupos.setdefault((b.dia_semana, b.hora_inicio, b.hora_fin), {
            'dia_clave': b.dia_semana, 'dia': b.get_dia_semana_display(),
            'hora_inicio': b.hora_inicio, 'hora_fin': b.hora_fin, 'aulas': []})
        if b.aula and b.aula not in g['aulas']:
            g['aulas'].append(b.aula)
    return sorted(grupos.values(), key=lambda g: (DIA_ORDER.get(g['dia_clave'], 99), g['hora_inicio']))


def ingreso_publico(request):
    carreras = Carrera.objects.annotate(
        n_matematica=Count('bloques_ingreso', filter=Q(bloques_ingreso__tipo=BloqueIngreso.MATEMATICA)),
    ).order_by('nombre')
    return render(request, 'horarios/ingreso.html', {'carreras': carreras})


def ingreso_carrera(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)
    bloques = list(carrera.bloques_ingreso.select_related('aula'))
    matematica = [b for b in bloques if b.tipo == BloqueIngreso.MATEMATICA]
    taller = next((b for b in bloques if b.tipo == BloqueIngreso.TALLER), None)
    consultas = _consultas_ordenadas()
    return render(request, 'horarios/ingreso_carrera.html', {
        'carrera': carrera,
        'matematica': _agrupar_comisiones(matematica),
        'consultas': consultas,
        'calendario': _calendario_ingreso(matematica, consultas),
        'taller': taller,
    })


def _consultas_ordenadas():
    consultas = ConsultaIngreso.objects.prefetch_related('aulas')
    return sorted(consultas, key=lambda c: (DIA_ORDER.get(c.dia_semana, 99), c.hora_inicio))


def _puede_coordinar_ingreso(user):
    return is_admin(user) or is_coordinador_ingreso(user)


def _parametros_pantallas(request):
    """(contenido, título) de las pantallas para el televisor, a partir de la URL."""
    from .pantallas import CONTENIDOS, titulo_por_defecto
    contenido = request.GET.get('contenido', 'ingreso')
    if contenido not in CONTENIDOS:
        contenido = 'ingreso'
    titulo = (request.GET.get('titulo') or '').strip()[:40] or titulo_por_defecto(contenido=contenido)
    return contenido, titulo


@panel_required
def ingreso_pantallas(request):
    """Imágenes para el televisor de la facultad (estilo tablero de aeropuerto): el curso de
    ingreso en Matemática o los horarios de 1° año, 1° cuatrimestre."""
    if not _puede_coordinar_ingreso(request.user):
        return HttpResponseForbidden('Solo Coordinación de ingreso o un administrador generan las pantallas.')
    from .pantallas import CONTENIDOS, grupos_de, paginar
    contenido, titulo = _parametros_pantallas(request)
    return render(request, 'horarios/admin_panel/ingreso/pantallas.html', {
        'titulo': titulo,
        'contenido': contenido,
        'contenidos': [(clave, c['nombre']) for clave, c in CONTENIDOS.items()],
        'paginas': range(1, len(paginar(grupos_de(contenido))) + 1),
        'prefijo_archivo': CONTENIDOS[contenido]['archivo'],
    })


@panel_required
def ingreso_pantalla_imagen(request, numero):
    if not _puede_coordinar_ingreso(request.user):
        return HttpResponseForbidden()
    from django.http import HttpResponse
    from .pantallas import generar_pantallas
    contenido, titulo = _parametros_pantallas(request)
    pantallas = generar_pantallas(titulo, contenido)
    if not 1 <= numero <= len(pantallas):
        raise Http404
    buffer = io.BytesIO()
    pantallas[numero - 1].save(buffer, 'JPEG', quality=85)
    return HttpResponse(buffer.getvalue(), content_type='image/jpeg')


@panel_required
def ingreso_pantallas_zip(request):
    if not _puede_coordinar_ingreso(request.user):
        return HttpResponseForbidden()
    from django.http import HttpResponse
    from django.utils.text import slugify
    from .pantallas import zip_pantallas
    contenido, titulo = _parametros_pantallas(request)
    response = HttpResponse(zip_pantallas(titulo, contenido), content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="pantallas_{slugify(titulo)}.zip"'
    return response


@panel_required
def consulta_list(request):
    if not _puede_coordinar_ingreso(request.user):
        return HttpResponseForbidden('Solo Coordinación de ingreso carga las clases de consulta.')
    return render(request, 'horarios/admin_panel/ingreso/consultas.html', {'consultas': _consultas_ordenadas()})


def _consulta_form(request, consulta=None):
    if not _puede_coordinar_ingreso(request.user):
        return HttpResponseForbidden('Solo Coordinación de ingreso carga las clases de consulta.')
    form = ConsultaIngresoForm(request.POST or None, instance=consulta, usuario=request.user)
    if form.is_valid():
        consulta = form.save()
        messages.success(request, f'{consulta} guardada. Se muestra en el horario de ingreso de todas las carreras.')
        nuevas = [a for a in consulta.aulas.all() if not a.aprobada]
        if form._aula_nueva and nuevas:
            messages.info(request, 'El aula nueva quedó registrada para que la revise un administrador; '
                                   'mientras tanto se muestra igual.')
        return redirect('consulta_list')
    seleccion = {str(v) for v in (form['aulas'].value() or [])}
    grupos = {}
    for aula in Aula.objects.all():
        grupos.setdefault(aula.ubicacion, []).append({'aula': aula, 'marcada': str(aula.pk) in seleccion})
    return render(request, 'horarios/admin_panel/ingreso/consulta_form.html', {
        'form': form,
        'object': consulta,
        'grupos_aulas': sorted(grupos.items()),
        **_sugerencias_aula(),
    })


@panel_required
def consulta_crear(request):
    return _consulta_form(request)


@panel_required
def consulta_editar(request, pk):
    return _consulta_form(request, get_object_or_404(ConsultaIngreso, pk=pk))


@panel_required
def consulta_eliminar(request, pk):
    if not _puede_coordinar_ingreso(request.user):
        return HttpResponseForbidden('Solo Coordinación de ingreso carga las clases de consulta.')
    consulta = get_object_or_404(ConsultaIngreso, pk=pk)
    if request.method == 'POST':
        nombre = str(consulta)
        consulta.delete()
        messages.success(request, f'{nombre} eliminada.')
    return redirect('consulta_list')


def _estado_ingreso(carreras):
    """Carreras con su curso de Matemática y su taller disciplinar, para los listados del panel."""
    carreras = list(carreras.order_by('nombre').prefetch_related('bloques_ingreso__aula'))
    for c in carreras:
        bloques = list(c.bloques_ingreso.all())
        c.matematica = sorted([b for b in bloques if b.tipo == BloqueIngreso.MATEMATICA],
                              key=lambda b: (DIA_ORDER.get(b.dia_semana, 99), b.hora_inicio))
        c.taller = next((b for b in bloques if b.tipo == BloqueIngreso.TALLER), None)
    return carreras


@panel_required
def ingreso_panel(request):
    """Resumen del ingreso: admin y Coordinación ven todas las carreras; un director, las suyas."""
    user = request.user
    carreras = Carrera.objects.all()
    if not (is_admin(user) or is_coordinador_ingreso(user)):
        carreras = carreras.filter(directores__usuario=user)
    return render(request, 'horarios/admin_panel/ingreso/list.html', {
        'carreras': _estado_ingreso(carreras),
        'puede_matematica': is_admin(user) or is_coordinador_ingreso(user),
        'consultas': _consultas_ordenadas(),
        'es_admin': is_admin(user),
        'es_director': is_director(user),
    })


@panel_required
def ingreso_editar(request, pk, tipo):
    carrera = get_object_or_404(Carrera, pk=pk)
    if tipo not in dict(BloqueIngreso.TIPO_CHOICES):
        raise Http404
    if not puede_editar_ingreso(request.user, carrera, tipo):
        return HttpResponseForbidden('No tenés permisos para cargar este horario.')
    es_matematica = tipo == BloqueIngreso.MATEMATICA
    FormSet = bloques_ingreso_formset(tipo)
    kwargs = {'instance': carrera, 'tipo': tipo, 'prefix': 'bloques', 'form_kwargs': {'usuario': request.user}}
    otras = Carrera.objects.exclude(pk=carrera.pk).order_by('nombre') if es_matematica else Carrera.objects.none()

    if request.method == 'POST':
        formset = FormSet(request.POST, **kwargs)
        if formset.is_valid():
            copiar_a = list(otras.filter(pk__in=request.POST.getlist('copiar_a')))
            with transaction.atomic():
                formset.save()
                bloques = list(carrera.bloques_ingreso.filter(tipo=tipo))
                for destino in copiar_a:  # mismo horario para otras carreras (misma comisión)
                    destino.bloques_ingreso.filter(tipo=tipo).delete()
                    BloqueIngreso.objects.bulk_create([
                        BloqueIngreso(carrera=destino, tipo=tipo, dia_semana=b.dia_semana,
                                      hora_inicio=b.hora_inicio, hora_fin=b.hora_fin, aula=b.aula)
                        for b in bloques
                    ])
            nombre = dict(BloqueIngreso.TIPO_CHOICES)[tipo]
            messages.success(request, f'{nombre} de {carrera.nombre} guardado.')
            if copiar_a:
                messages.success(request, 'También se copió a: ' + ', '.join(c.nombre for c in copiar_a) + '.')
            pendientes = {f.instance.aula for f in formset.forms
                          if getattr(f, '_aula_a_proponer', None) and f.instance.aula_id and not f.instance.aula.aprobada}
            for aula in pendientes:
                messages.info(request, f'El aula "{aula}" quedó registrada como nueva y la va a revisar '
                                       f'un administrador. Mientras tanto se muestra igual.')
            return redirect('ingreso_panel')
    else:
        formset = FormSet(**kwargs)

    aulas = [
        {'id': a.pk, 'edificio': a.ubicacion, 'planta': a.planta, 'nombre': a.nombre, 'pendiente': not a.aprobada}
        for a in Aula.objects.all()
    ]
    return render(request, 'horarios/admin_panel/ingreso/form.html', {
        'carrera': carrera,
        'tipo': tipo,
        'titulo': dict(BloqueIngreso.TIPO_CHOICES)[tipo],
        'es_matematica': es_matematica,
        'formset': formset,
        'aulas_json': aulas,
        'otras_carreras': otras,
        'copiar_marcadas': {int(x) for x in request.POST.getlist('copiar_a') if x.isdigit()},
    })


# ─── Panel dashboard ──────────────────────────────────────────────────────────

@panel_required
def panel_dashboard(request):
    user = request.user
    if is_admin(user):
        context = {
            'total_carreras': Carrera.objects.count(),
            'total_materias': Materia.objects.count(),
            'total_planes': PlanEstudio.objects.count(),
            'n_aulas_pendientes': Aula.objects.filter(aprobada=False).count(),
            'total_horarios': Horario.objects.count(),
            'total_usuarios': User.objects.count(),
            'is_admin_user': True,
        }
    elif is_coordinador_ingreso(user) and not is_director(user):
        context = {
            'is_admin_user': False,
            'is_ingreso_user': True,
            'carreras_ingreso': _estado_ingreso(Carrera.objects.all()),
            'n_consultas': ConsultaIngreso.objects.count(),
        }
    else:  # director (el decorador no deja entrar a nadie más)
        carreras = list(Carrera.objects.filter(directores__usuario=user).order_by('nombre'))
        for c in carreras:
            # Solo materias de los años que se están dictando en cada plan
            en_dictado = Materia.objects.filter(plan__carrera=c).filter(q_materias_en_dictado())
            c.n_materias = en_dictado.count()
            c.n_con_horario = en_dictado.filter(horario__isnull=False).count()
            c.n_sin_horario = c.n_materias - c.n_con_horario
            c.planes_info = [
                {'nombre': p.nombre_corto, 'anos': p.anos_dictados, 'por_defecto': p.pk == c.plan_por_defecto_id}
                for p in c.planes.order_by('codigo', 'pk')
            ]
            c.taller = c.bloques_ingreso.filter(tipo=BloqueIngreso.TALLER).select_related('aula').first()
        context = {
            'carreras_dirigidas': carreras,
            'is_admin_user': False,
            'is_director_user': True,
        }
    return render(request, 'horarios/admin_panel/dashboard.html', context)


# ─── Horarios: lista de materias con su estado ───────────────────────────────

@director_or_admin_required
def horario_materia_list(request):
    """Lista de materias filtrada por carrera/año/cuatrimestre para gestionar horarios."""
    user = request.user
    admin = is_admin(user)

    if admin:
        carreras = Carrera.objects.all()
    else:
        # Solo las carreras donde el usuario tiene algo para editar
        ids_editables = Materia.objects.filter(filtro_materias_editables(user)).values_list('id', flat=True)
        carreras = Carrera.objects.filter(planes__materias__id__in=ids_editables).distinct()

    datos = request.GET or None
    if datos is None and not admin and len(carreras) == 1:
        datos = {'carrera': carreras[0].pk}  # p. ej. un director con una sola carrera
    filtro = HorarioFiltroForm(datos, carreras=carreras)

    materias = None
    carrera_sel = None

    if filtro.is_valid():
        carrera_sel = filtro.cleaned_data.get('carrera')
        ano = filtro.cleaned_data.get('ano')
        cuatrimestre = filtro.cleaned_data.get('cuatrimestre')

        if carrera_sel:
            qs = Materia.objects.filter(plan__carrera=carrera_sel).select_related('plan__carrera')

            if not admin:
                ids_editables = Materia.objects.filter(filtro_materias_editables(user)).values_list('id', flat=True)
                qs = qs.filter(id__in=ids_editables)

            if ano:
                qs = qs.filter(ano=ano)
            if cuatrimestre:
                qs = qs.filter(cuatrimestre=cuatrimestre)
            if not filtro.cleaned_data.get('incluir_no_dictados'):
                qs = qs.filter(q_materias_en_dictado())

            # Anotar si cada materia tiene horario
            qs = qs.prefetch_related(
                Prefetch('horario', queryset=Horario.objects.prefetch_related('bloques'))
            )
            materias = qs.order_by('ano', 'cuatrimestre', 'nombre')

    return render(request, 'horarios/admin_panel/horario/materia_list.html', {
        'filtro': filtro,
        'materias': materias,
        'carrera_sel': carrera_sel,
        'varios_planes': carrera_sel is not None and carrera_sel.planes.count() > 1,
        'is_admin_user': admin,
    })


# ─── Editar/crear horario de una materia ─────────────────────────────────────

@director_or_admin_required
def horario_editar(request, materia_pk):
    materia = get_object_or_404(Materia.objects.select_related('plan__carrera'), pk=materia_pk)

    if not puede_editar_materia(request.user, materia):
        return HttpResponseForbidden("No tenés permisos para editar el horario de esta materia.")

    # Obtener o crear el Horario de esta materia
    horario = getattr(materia, 'horario', None)

    form_kwargs = {'usuario': request.user}
    if request.method == 'POST':
        form = HorarioForm(request.POST, instance=horario, materia=materia)
        formset = HorarioBloqueFormSet(request.POST, instance=horario or Horario(materia=materia),
                                       form_kwargs=form_kwargs)
        # Se guarda todo junto o nada: antes el horario quedaba creado aunque los bloques fallaran
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                horario_obj = form.save(commit=False)
                horario_obj.materia = materia
                horario_obj.save()
                materia.docente_nombre = form.cleaned_data['docente_nombre']
                materia.docente_email = form.cleaned_data['docente_email']
                materia.save(update_fields=['docente_nombre', 'docente_email'])
                formset.instance = horario_obj
                formset.save()
            messages.success(request, f'Horario de {materia.nombre} guardado.')
            pendientes = {f.instance.aula for f in formset.forms
                          if f._aula_a_proponer and f.instance.aula_id and not f.instance.aula.aprobada}
            for aula in pendientes:
                messages.info(request, f'El aula "{aula}" quedó registrada como nueva y la va a revisar '
                                       f'un administrador. Mientras tanto el horario la muestra igual.')
            url = reverse('horario_materia_list')
            return redirect(
                f"{url}?carrera={materia.carrera_id}"
                f"&ano={materia.ano}&cuatrimestre={materia.cuatrimestre}"
            )
    else:
        form = HorarioForm(instance=horario, materia=materia)
        formset = HorarioBloqueFormSet(instance=horario or Horario(materia=materia), form_kwargs=form_kwargs)

    aulas = [
        {'id': a.pk, 'edificio': a.ubicacion, 'planta': a.planta, 'nombre': a.nombre, 'pendiente': not a.aprobada}
        for a in Aula.objects.all()
    ]
    return render(request, 'horarios/admin_panel/horario/form.html', {
        'materia':  materia,
        'form':     form,
        'formset':  formset,
        'horario':  horario,
        'aulas_json': aulas,
    })


@director_or_admin_required
def horario_eliminar(request, materia_pk):
    materia = get_object_or_404(Materia.objects.select_related('plan__carrera'), pk=materia_pk)

    if not puede_editar_materia(request.user, materia):
        return HttpResponseForbidden("No tenés permisos.")

    horario = getattr(materia, 'horario', None)
    if not horario:
        messages.warning(request, 'Esta materia no tiene horario cargado.')
        return redirect('horario_materia_list')

    if request.method == 'POST':
        horario.delete()
        messages.success(request, f'Horario de {materia.nombre} eliminado.')
        return redirect('horario_materia_list')

    return render(request, 'horarios/admin_panel/horario/confirm_delete.html', {
        'materia': materia,
        'horario': horario,
    })


# ─── Carreras (solo admin) ────────────────────────────────────────────────────

@admin_required
def carrera_list_panel(request):
    carreras = Carrera.objects.select_related('plan_por_defecto').prefetch_related('planes').annotate(
        n_planes=Count('planes', distinct=True),
        n_materias=Count('planes__materias', distinct=True),
        n_horarios=Count('planes__materias__horario', distinct=True),
    )
    return render(request, 'horarios/admin_panel/carrera/list.html', {'carreras': carreras})


@admin_required
def carrera_create(request):
    form = CarreraForm(request.POST or None)
    if form.is_valid():
        carrera = form.save()
        # Toda carrera arranca con un plan, que queda como plan por defecto
        carrera.plan_por_defecto = PlanEstudio.objects.create(
            carrera=carrera, codigo='', duracion_anos=form.cleaned_data['duracion_plan'])
        carrera.save(update_fields=['plan_por_defecto'])
        messages.success(request, 'Carrera creada correctamente.')
        return redirect('carrera_list_panel')
    return render(request, 'horarios/admin_panel/carrera/form.html', {
        'form': form, 'titulo': 'Nueva Carrera'
    })


@admin_required
def carrera_edit(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)
    form = CarreraForm(request.POST or None, instance=carrera)
    if form.is_valid():
        form.save()
        messages.success(request, 'Carrera actualizada.')
        return redirect('carrera_list_panel')
    return render(request, 'horarios/admin_panel/carrera/form.html', {
        'form': form, 'titulo': 'Editar Carrera', 'object': carrera
    })


@admin_required
def carrera_delete(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)
    if request.method == 'POST':
        carrera.delete()
        messages.success(request, 'Carrera eliminada.')
        return redirect('carrera_list_panel')
    n_materias = Materia.objects.filter(plan__carrera=carrera).count()
    n_horarios = Horario.objects.filter(materia__plan__carrera=carrera).count()
    return render(request, 'horarios/admin_panel/carrera/confirm_delete.html', {
        'object': carrera, 'n_materias': n_materias, 'n_horarios': n_horarios
    })


# ─── Materias (solo admin) ────────────────────────────────────────────────────

@admin_required
def materia_list_panel(request):
    carrera_id = request.GET.get('carrera', '')
    plan_id = request.GET.get('plan', '')
    carreras = Carrera.objects.all()
    materias = Materia.objects.select_related('plan__carrera').order_by(
        'plan__carrera__nombre', 'plan__codigo', 'ano', 'cuatrimestre', 'nombre'
    )
    planes = PlanEstudio.objects.none()
    if carrera_id.isdigit():
        materias = materias.filter(plan__carrera_id=carrera_id)
        planes = PlanEstudio.objects.filter(carrera_id=carrera_id).order_by('codigo', 'pk')
        if plan_id.isdigit():
            materias = materias.filter(plan_id=plan_id)
    return render(request, 'horarios/admin_panel/materia/list.html', {
        'materias': materias,
        'carreras': carreras,
        'planes': planes,
        'carrera_id_selected': carrera_id,
        'plan_id_selected': plan_id,
    })


@admin_required
def materia_create(request):
    form = MateriaForm(request.POST or None)
    if form.is_valid():
        form.save()
        messages.success(request, 'Materia creada correctamente.')
        return redirect('materia_list_panel')
    return render(request, 'horarios/admin_panel/materia/form.html', {
        'form': form, 'titulo': 'Nueva Materia'
    })


@admin_required
def materia_edit(request, pk):
    materia = get_object_or_404(Materia, pk=pk)
    form = MateriaForm(request.POST or None, instance=materia)
    if form.is_valid():
        form.save()
        messages.success(request, 'Materia actualizada.')
        return redirect('materia_list_panel')
    return render(request, 'horarios/admin_panel/materia/form.html', {
        'form': form, 'titulo': 'Editar Materia', 'object': materia
    })


@admin_required
def materia_delete(request, pk):
    materia = get_object_or_404(Materia, pk=pk)
    if request.method == 'POST':
        materia.delete()
        messages.success(request, 'Materia eliminada.')
        return redirect('materia_list_panel')
    try:
        n_bloques = materia.horario.bloques.count()
    except Horario.DoesNotExist:
        n_bloques = 0
    return render(request, 'horarios/admin_panel/materia/confirm_delete.html', {
        'object': materia, 'n_horarios': n_bloques
    })


# ─── Planes de estudios (solo admin) ─────────────────────────────────────────

@admin_required
def plan_list_panel(request):
    carrera_id = request.GET.get('carrera', '')
    planes = (PlanEstudio.objects.select_related('carrera')
              .annotate(n_materias=Count('materias', distinct=True),
                        n_horarios=Count('materias__horario', distinct=True))
              .order_by('carrera__nombre', 'codigo', 'pk'))
    if carrera_id.isdigit():
        planes = planes.filter(carrera_id=carrera_id)
    return render(request, 'horarios/admin_panel/plan/list.html', {
        'planes': planes,
        'carreras': Carrera.objects.all(),
        'carrera_id_selected': carrera_id,
    })


def _volver_a_planes(plan):
    return redirect(f"{reverse('plan_list_panel')}?carrera={plan.carrera_id}")


@admin_required
def plan_create(request):
    inicial = {}
    if request.GET.get('carrera', '').isdigit():
        inicial['carrera'] = request.GET['carrera']
    form = PlanEstudioForm(request.POST or None, initial=inicial)
    if form.is_valid():
        plan = form.save()
        messages.success(request, f'{plan} creado.')
        return _volver_a_planes(plan)
    return render(request, 'horarios/admin_panel/plan/form.html', {
        'form': form, 'titulo': 'Nuevo plan de estudios',
    })


@admin_required
def plan_edit(request, pk):
    plan = get_object_or_404(PlanEstudio.objects.select_related('carrera'), pk=pk)
    form = PlanEstudioForm(request.POST or None, instance=plan)
    if form.is_valid():
        form.save()
        messages.success(request, f'{plan} actualizado.')
        return _volver_a_planes(plan)
    return render(request, 'horarios/admin_panel/plan/form.html', {
        'form': form, 'titulo': f'Editar {plan}', 'object': plan,
    })


@admin_required
def plan_delete(request, pk):
    plan = get_object_or_404(PlanEstudio.objects.select_related('carrera'), pk=pk)
    if request.method == 'POST':
        carrera_id = plan.carrera_id
        nombre = str(plan)
        plan.delete()
        messages.success(request, f'{nombre} eliminado.')
        return redirect(f"{reverse('plan_list_panel')}?carrera={carrera_id}")
    return render(request, 'horarios/admin_panel/plan/confirm_delete.html', {
        'object': plan,
        'n_materias': plan.materias.count(),
        'n_horarios': Horario.objects.filter(materia__plan=plan).count(),
    })


# ─── Planes de transición (solo admin) ──────────────────────────────────────

def _filas_transicion(planes, datos):
    """datos: [(clave, anio, {plan_id: {años}})] → filas listas para la tabla. Cada plan ofrece
    casillas hasta su propia duración."""
    actual = anio_actual()
    return [
        {
            'clave': clave,
            'anio': anio,
            'actual': anio == actual,
            'columnas': [
                {'plan': p, 'anos': [{'n': n, 'marcado': n in celdas.get(p.pk, set())}
                                     for n in range(1, p.duracion_anos + 1)]}
                for p in planes
            ],
        }
        for clave, anio, celdas in datos
    ]


@admin_required
def transicion_editar(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)
    planes = list(carrera.planes.order_by('codigo', 'pk'))
    transicion = getattr(carrera, 'plan_transicion', None)
    errores = []

    if request.method == 'POST':
        datos = []
        for clave in request.POST.getlist('fila'):
            anio = _entero(request.POST.get(f'anio_{clave}'), None)
            celdas = {
                p.pk: {int(v) for v in request.POST.getlist(f'dicta_{clave}_{p.pk}')
                       if v.isdigit() and 1 <= int(v) <= p.duracion_anos}
                for p in planes
            }
            datos.append((clave, anio, celdas))
        anios = [anio for _, anio, _ in datos]
        if not datos:
            errores.append('Agregá al menos un año. Para quitar el plan de transición usá "Eliminar".')
        if any(a is None or not 2000 <= a <= 2100 for a in anios):
            errores.append('Cada fila tiene que tener un año válido (por ejemplo, 2026).')
        repetidos = sorted({a for a in anios if a is not None and anios.count(a) > 1})
        if repetidos:
            errores.append('Hay años repetidos: ' + ', '.join(map(str, repetidos)) + '.')
        if not errores:
            with transaction.atomic():
                transicion, _ = PlanTransicion.objects.get_or_create(carrera=carrera)
                transicion.celdas.all().delete()
                TransicionDictado.objects.bulk_create([
                    TransicionDictado(transicion=transicion, anio=anio, plan_id=plan_id,
                                      **{f'dicta_ano_{n}': n in anos for n in range(1, 6)})
                    for _, anio, celdas in datos for plan_id, anos in celdas.items()
                ])
                transicion.anio_aplicado = None
                transicion.save()
                aplicar_planes_de_transicion(carrera=carrera)
            messages.success(request, 'Plan de transición guardado. Los años en dictado de este año '
                                      'se actualizaron según la tabla.')
            return redirect('transicion_editar', pk=carrera.pk)
        filas = _filas_transicion(planes, sorted(datos, key=lambda d: d[1] or 0))
    else:
        if transicion is not None:
            por_anio = {}
            for celda in transicion.celdas.all():
                por_anio.setdefault(celda.anio, {})[celda.plan_id] = set(celda.anos)
            datos = [(str(i), anio, por_anio[anio]) for i, anio in enumerate(sorted(por_anio))]
        else:
            # Propuesta inicial: el año en curso con lo que hoy se dicta en cada plan
            datos = [('0', anio_actual(), {p.pk: set(p.anos_dictados) for p in planes})]
        filas = _filas_transicion(planes, datos)

    vigente = fila_vigente(transicion) if transicion is not None else {}
    return render(request, 'horarios/admin_panel/carrera/transicion.html', {
        'carrera': carrera,
        'planes': planes,
        'filas': filas,
        'transicion': transicion,
        'anio_actual': anio_actual(),
        'vigente': [(p, vigente[p.pk].anos) for p in planes if p.pk in vigente],
        'errores': errores,
        'config_js': {'planes': [{'id': p.pk, 'duracion': p.duracion_anos} for p in planes],
                      'anioActual': anio_actual()},
    })


@admin_required
def transicion_eliminar(request, pk):
    carrera = get_object_or_404(Carrera, pk=pk)
    if request.method == 'POST':
        PlanTransicion.objects.filter(carrera=carrera).delete()
        messages.success(request, f'Se eliminó el plan de transición de {carrera.nombre}. '
                                  f'Los planes conservan los años en dictado que tenían.')
        return redirect('carrera_list_panel')
    return redirect('transicion_editar', pk=carrera.pk)


# ─── Usuarios (solo admin) ───────────────────────────────────────────────────

@admin_required
def usuario_list(request):
    usuarios = User.objects.prefetch_related('groups', 'direcciones__carrera').order_by('username')
    return render(request, 'horarios/admin_panel/usuario/list.html', {'usuarios': usuarios})


@admin_required
def usuario_create(request):
    form = UsuarioCrearForm(request.POST or None)
    if form.is_valid():
        user = form.save()
        messages.success(request, f'Usuario "{user.username}" creado correctamente.')
        return redirect('usuario_list')
    return render(request, 'horarios/admin_panel/usuario/form.html', {
        'form': form, 'titulo': 'Nuevo usuario',
    })


@admin_required
def usuario_edit(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    form = UsuarioEditarForm(request.POST or None, instance=usuario)
    if form.is_valid():
        form.save()
        messages.success(request, 'Usuario actualizado.')
        return redirect('usuario_list')
    return render(request, 'horarios/admin_panel/usuario/form.html', {
        'form': form, 'titulo': f'Editar usuario: {usuario.username}', 'object': usuario,
    })


@admin_required
def usuario_delete(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    if usuario == request.user:
        messages.error(request, 'No podés eliminar tu propio usuario.')
        return redirect('usuario_list')
    if request.method == 'POST':
        usuario.delete()
        messages.success(request, 'Usuario eliminado.')
        return redirect('usuario_list')
    return render(request, 'horarios/admin_panel/usuario/confirm_delete.html', {
        'object': usuario,
        'carreras': [d.carrera for d in usuario.direcciones.select_related('carrera')],
    })


# ─── Reportes (solo admin) ────────────────────────────────────────────────────

def _datos_sin_horario(carrera_id=None):
    qs = (Materia.objects.filter(horario__isnull=True).filter(q_materias_en_dictado())
          .select_related('plan__carrera'))
    if carrera_id:
        qs = qs.filter(plan__carrera_id=carrera_id)
    return qs.order_by('plan__carrera__nombre', 'ano', 'cuatrimestre', 'nombre')


def _datos_aulas():
    from collections import defaultdict
    bloques = (
        HorarioBloque.objects
        .exclude(aula__isnull=True)
        .select_related('aula', 'horario__materia__plan__carrera')
        .order_by('aula__ubicacion', 'aula__planta', 'aula__nombre', 'dia_semana', 'hora_inicio')
    )
    aulas_dict = defaultdict(lambda: {'aula_str': '', 'horas_semanales': 0.0, 'bloques': []})
    for b in bloques:
        key = b.aula_id
        inicio = b.hora_inicio.hour * 60 + b.hora_inicio.minute
        fin    = b.hora_fin.hour * 60 + b.hora_fin.minute
        aulas_dict[key]['aula_str'] = str(b.aula)
        aulas_dict[key]['horas_semanales'] += (fin - inicio) / 60
        aulas_dict[key]['bloques'].append({
            'dia':         b.get_dia_semana_display(),
            'hora_inicio': b.hora_inicio,
            'hora_fin':    b.hora_fin,
            'materia':     b.horario.materia.nombre,
            'carrera':     b.horario.materia.carrera.nombre,
            'docente':     b.horario.materia.docente_nombre,
        })
    return [
        {'aula': d['aula_str'], 'horas_semanales': d['horas_semanales'], 'bloques': d['bloques']}
        for d in aulas_dict.values()
    ]


def _datos_conflictos():
    from collections import defaultdict
    bloques = (
        HorarioBloque.objects
        .exclude(aula__isnull=True)
        .select_related('aula', 'horario__materia__plan__carrera')
        .order_by('aula', 'dia_semana', 'hora_inicio')
    )
    por_aula_dia = defaultdict(list)
    for b in bloques:
        por_aula_dia[(b.aula_id, b.dia_semana)].append(b)

    conflictos = []
    for (aula_id, dia), blist in por_aula_dia.items():
        for i, a in enumerate(blist):
            for b in blist[i + 1:]:
                # Ignorar superposición si ambas materias tienen el mismo docente
                doc_a = a.horario.materia.docente_nombre.strip().lower()
                doc_b = b.horario.materia.docente_nombre.strip().lower()
                if doc_a and doc_a == doc_b:
                    continue
                if a.hora_inicio < b.hora_fin and a.hora_fin > b.hora_inicio:
                    conflictos.append({
                        'aula':     str(a.aula),
                        'dia':      HorarioBloque.DIA_CHOICES[DIA_ORDER[dia]][1],
                        'mat_a':    a.horario.materia.nombre,
                        'car_a':    a.horario.materia.carrera.nombre,
                        'inicio_a': a.hora_inicio,
                        'fin_a':    a.hora_fin,
                        'mat_b':    b.horario.materia.nombre,
                        'car_b':    b.horario.materia.carrera.nombre,
                        'inicio_b': b.hora_inicio,
                        'fin_b':    b.hora_fin,
                    })
    return conflictos


# ─── Gestión de aulas (solo admin) ───────────────────────────────────────────

@admin_required
def aula_panel_list(request):
    aulas = Aula.objects.annotate(n_bloques=Count('bloques'))
    return render(request, 'horarios/admin_panel/aula/list.html', {
        'aulas': aulas,
        'n_pendientes': Aula.objects.filter(aprobada=False).count(),
    })


def _sugerencias_aula():
    """Edificios y plantas existentes, para las sugerencias del formulario de aula."""
    from .utils import orden_planta
    edificios = sorted(set(Aula.objects.values_list('ubicacion', flat=True)))
    plantas = sorted(set(Aula.objects.exclude(planta='').values_list('planta', flat=True)), key=orden_planta)
    return {'edificios': edificios, 'plantas': plantas}


@admin_required
def aula_panel_create(request):
    form = AulaForm(request.POST or None)
    if form.is_valid():
        form.save()
        messages.success(request, 'Aula creada correctamente.')
        return redirect('aula_panel_list')
    return render(request, 'horarios/admin_panel/aula/form.html', {
        'form': form, 'titulo': 'Nueva aula', **_sugerencias_aula(),
    })


@admin_required
def aula_panel_edit(request, pk):
    aula = get_object_or_404(Aula, pk=pk)
    form = AulaForm(request.POST or None, instance=aula)
    if form.is_valid():
        form.save()
        messages.success(request, 'Aula actualizada.')
        return redirect('aula_pendiente_list' if not aula.aprobada else 'aula_panel_list')
    return render(request, 'horarios/admin_panel/aula/form.html', {
        'form': form, 'titulo': f'Editar: {aula}', 'object': aula, **_sugerencias_aula(),
    })


# ─── Aulas propuestas por directores/editores (solo admin) ──────────────────

@admin_required
def aula_pendiente_list(request):
    pendientes = list(
        Aula.objects.filter(aprobada=False).select_related('creada_por')
        .annotate(n_bloques=Count('bloques')).order_by('creada_el', 'pk')
    )
    for aula in pendientes:
        bloques = (HorarioBloque.objects.filter(aula=aula)
                   .select_related('horario__materia__plan__carrera').order_by('dia_semana', 'hora_inicio'))
        aula.usos = [
            f"{b.horario.materia.nombre} ({b.horario.materia.carrera.codigo}) – "
            f"{b.get_dia_semana_display()} {b.hora_inicio:%H:%M}–{b.hora_fin:%H:%M}"
            for b in bloques
        ] + [
            f"Ingreso · {b.get_tipo_display()} ({b.carrera.codigo}) – "
            f"{b.get_dia_semana_display()} {b.hora_inicio:%H:%M}–{b.hora_fin:%H:%M}"
            for b in aula.bloques_ingreso.select_related('carrera')
        ] + [
            f"Ingreso · {c} (todas las carreras)" for c in aula.consultas_ingreso.all()
        ]
        aula.n_bloques = len(aula.usos)
    return render(request, 'horarios/admin_panel/aula/pendientes.html', {
        'pendientes': pendientes,
        'aprobadas': Aula.objects.filter(aprobada=True),
    })


@admin_required
def aula_aceptar(request, pk):
    aula = get_object_or_404(Aula, pk=pk, aprobada=False)
    if request.method == 'POST':
        aula.aprobada = True
        aula.save(update_fields=['aprobada'])
        messages.success(request, f'Aula "{aula}" aceptada.')
    return redirect('aula_pendiente_list')


@admin_required
def aula_vincular(request, pk):
    """Pasa los horarios del aula propuesta a un aula existente y borra la propuesta."""
    aula = get_object_or_404(Aula, pk=pk, aprobada=False)
    if request.method == 'POST':
        destino = Aula.objects.filter(pk=_entero(request.POST.get('destino'), 0), aprobada=True).first()
        if destino is None:
            messages.error(request, 'Elegí el aula existente con la que vincularla.')
        else:
            with transaction.atomic():
                n = HorarioBloque.objects.filter(aula=aula).update(aula=destino)
                n += BloqueIngreso.objects.filter(aula=aula).update(aula=destino)
                for consulta in aula.consultas_ingreso.all():
                    consulta.aulas.add(destino)
                    n += 1
                propuesta = str(aula)
                aula.delete()
            messages.success(request, f'"{propuesta}" se vinculó con "{destino}" '
                                      f'({n} bloque{"s" if n != 1 else ""} actualizado{"s" if n != 1 else ""}).')
    return redirect('aula_pendiente_list')


@admin_required
def aula_panel_delete(request, pk):
    aula = get_object_or_404(Aula, pk=pk)
    if request.method == 'POST':
        aula.delete()
        messages.success(request, 'Aula eliminada.')
        return redirect('aula_panel_list')
    return render(request, 'horarios/admin_panel/aula/confirm_delete.html', {
        'object': aula, 'n_bloques': aula.bloques.count(),
    })


@admin_required
def reporte_index(request):
    return render(request, 'horarios/reportes/index.html', {
        'is_admin_user': is_admin(request.user),
        'carreras': Carrera.objects.all(),
    })


@admin_required
def reporte_sin_horario(request):
    carrera_id = request.GET.get('carrera')
    carreras   = Carrera.objects.all()
    materias   = _datos_sin_horario(carrera_id)
    return render(request, 'horarios/reportes/sin_horario.html', {
        'materias': materias,
        'carreras': carreras,
        'carrera_id': carrera_id,
        'total': materias.count(),
    })


@admin_required
def reporte_sin_horario_excel(request):
    import openpyxl
    from django.http import HttpResponse
    carrera_id = request.GET.get('carrera')
    materias   = _datos_sin_horario(carrera_id)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Materias sin horario"
    ws.append(['Carrera', 'Año', 'Cuatrimestre', 'Materia', 'Código'])
    for m in materias:
        ws.append([
            m.carrera.nombre,
            f"{m.ano}° año",
            m.get_cuatrimestre_display(),
            m.nombre,
            m.codigo or '—',
        ])

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="materias_sin_horario.xlsx"'
    wb.save(response)
    return response


@admin_required
def reporte_sin_horario_pdf(request):
    from django.template.loader import render_to_string
    from xhtml2pdf import pisa
    from django.http import HttpResponse
    carrera_id = request.GET.get('carrera')
    materias   = _datos_sin_horario(carrera_id)
    html = render_to_string('horarios/reportes/pdf/sin_horario.html', {'materias': materias})
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="materias_sin_horario.pdf"'
    pisa.CreatePDF(html, dest=response)
    return response


@admin_required
def reporte_aulas(request):
    aulas = _datos_aulas()
    return render(request, 'horarios/reportes/aulas.html', {'aulas': aulas})


@admin_required
def reporte_aulas_excel(request):
    import openpyxl
    from django.http import HttpResponse
    aulas = _datos_aulas()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ocupación de aulas"
    ws.append(['Aula', 'Horas semanales', 'Día', 'Hora inicio', 'Hora fin', 'Materia', 'Carrera', 'Docente'])
    for a in aulas:
        for b in a['bloques']:
            ws.append([
                a['aula'],
                round(a['horas_semanales'], 1),
                b['dia'],
                b['hora_inicio'].strftime('%H:%M'),
                b['hora_fin'].strftime('%H:%M'),
                b['materia'],
                b['carrera'],
                b['docente'],
            ])

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="ocupacion_aulas.xlsx"'
    wb.save(response)
    return response


@admin_required
def reporte_aulas_pdf(request):
    from django.template.loader import render_to_string
    from xhtml2pdf import pisa
    from django.http import HttpResponse
    aulas = _datos_aulas()
    html  = render_to_string('horarios/reportes/pdf/aulas.html', {'aulas': aulas})
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="ocupacion_aulas.pdf"'
    pisa.CreatePDF(html, dest=response)
    return response


@admin_required
def reporte_conflictos(request):
    conflictos = _datos_conflictos()
    return render(request, 'horarios/reportes/conflictos.html', {
        'conflictos': conflictos,
        'total': len(conflictos),
    })


@admin_required
def reporte_conflictos_excel(request):
    import openpyxl
    from django.http import HttpResponse
    conflictos = _datos_conflictos()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Conflictos de horario"
    ws.append(['Aula', 'Día', 'Materia A', 'Carrera A', 'Inicio A', 'Fin A',
               'Materia B', 'Carrera B', 'Inicio B', 'Fin B'])
    for c in conflictos:
        ws.append([
            c['aula'], c['dia'],
            c['mat_a'], c['car_a'], c['inicio_a'].strftime('%H:%M'), c['fin_a'].strftime('%H:%M'),
            c['mat_b'], c['car_b'], c['inicio_b'].strftime('%H:%M'), c['fin_b'].strftime('%H:%M'),
        ])

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="conflictos_horario.xlsx"'
    wb.save(response)
    return response


@admin_required
def reporte_conflictos_pdf(request):
    from django.template.loader import render_to_string
    from xhtml2pdf import pisa
    from django.http import HttpResponse
    conflictos = _datos_conflictos()
    html = render_to_string('horarios/reportes/pdf/conflictos.html', {'conflictos': conflictos})
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="conflictos_horario.pdf"'
    pisa.CreatePDF(html, dest=response)
    return response


# ─── Exportación de horarios por carrera (solo admin) ────────────────────────

_XLSX_CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

_HORARIOS_COLUMNAS = [
    ('Cuatrimestre', 16), ('Materia', 45), ('Código', 12), ('Docente', 28),
    ('Día', 12), ('Hora inicio', 12), ('Hora fin', 12), ('Aula', 38),
    ('Primer día de actividades', 24), ('Plan', 22), ('Email del docente', 32),
]
_COL_PRIMER_DIA = 9  # columna con formato de fecha


def _bloques_horarios(carreras_ids):
    """Bloques horarios de las carreras dadas, con todo lo necesario para exportar."""
    return (
        HorarioBloque.objects
        .filter(horario__materia__plan__carrera_id__in=carreras_ids)
        .select_related('aula', 'horario__materia__plan')
    )


def _workbook_horarios_carrera(carrera, bloques):
    """Arma un Excel con una hoja por año de la carrera y los bloques cargados en cada una."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    header_font = Font(bold=True, color='FFFFFF')
    header_fill = PatternFill('solid', fgColor='343A40')

    por_ano = {}
    for b in bloques:
        por_ano.setdefault(b.horario.materia.ano, []).append(b)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    for ano in range(1, max(carrera.duracion_maxima, 1) + 1):
        ws = wb.create_sheet(title=f'{ano}° Año')
        ws.append([titulo for titulo, _ in _HORARIOS_COLUMNAS])
        for col, (_, ancho) in enumerate(_HORARIOS_COLUMNAS, start=1):
            celda = ws.cell(row=1, column=col)
            celda.font = header_font
            celda.fill = header_fill
            celda.alignment = Alignment(vertical='center')
            ws.column_dimensions[get_column_letter(col)].width = ancho
        ws.freeze_panes = 'A2'

        filas = sorted(
            por_ano.get(ano, []),
            key=lambda b: (
                b.horario.materia.cuatrimestre,
                b.horario.materia.nombre,
                DIA_ORDER.get(b.dia_semana, 99),
                b.hora_inicio,
            ),
        )
        if not filas:
            ws.append(['Sin horarios cargados para este año.'])
            ws.cell(row=2, column=1).font = Font(italic=True, color='6C757D')
            continue

        for b in filas:
            m = b.horario.materia
            ws.append([
                m.get_cuatrimestre_display(),
                m.nombre,
                m.codigo or '—',
                m.docente_nombre or '—',
                b.get_dia_semana_display(),
                b.hora_inicio.strftime('%H:%M'),
                b.hora_fin.strftime('%H:%M'),
                str(b.aula) if b.aula else '—',
                b.horario.primer_dia_actividades,
                m.plan.nombre_corto,
                m.docente_email or '',
            ])
            ws.cell(row=ws.max_row, column=_COL_PRIMER_DIA).number_format = 'DD/MM/YYYY'
        ws.auto_filter.ref = ws.dimensions

    return wb


def _nombre_archivo_carrera(carrera):
    from django.utils.text import slugify
    return f"horarios_{carrera.codigo}_{slugify(carrera.nombre)}.xlsx"


@admin_required
def reporte_horarios_carrera_excel(request, pk):
    from django.http import HttpResponse
    carrera = get_object_or_404(Carrera, pk=pk)
    wb = _workbook_horarios_carrera(carrera, _bloques_horarios([carrera.pk]))
    response = HttpResponse(content_type=_XLSX_CONTENT_TYPE)
    response['Content-Disposition'] = f'attachment; filename="{_nombre_archivo_carrera(carrera)}"'
    wb.save(response)
    return response


@admin_required
def reporte_horarios_todas_zip(request):
    """ZIP con un Excel por carrera (una hoja por año)."""
    import io
    import zipfile
    from django.http import HttpResponse

    carreras = list(Carrera.objects.all())
    bloques_por_carrera = {}
    for b in _bloques_horarios([c.pk for c in carreras]):
        bloques_por_carrera.setdefault(b.horario.materia.carrera_id, []).append(b)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for carrera in carreras:
            wb = _workbook_horarios_carrera(carrera, bloques_por_carrera.get(carrera.pk, []))
            xlsx = io.BytesIO()
            wb.save(xlsx)
            zf.writestr(_nombre_archivo_carrera(carrera), xlsx.getvalue())

    response = HttpResponse(buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="horarios_por_carrera.zip"'
    return response
