from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.contrib import messages
from django.contrib.auth.views import PasswordChangeView
from django.http import HttpResponseForbidden, JsonResponse
from django.contrib.auth.models import User
from django.db.models import Count, Prefetch
from .models import (
    Carrera, Materia, Horario, HorarioBloque, MateriaAsignacion, Aula, PerfilEditor, PlanEstudio,
    q_materias_en_dictado,
)
from .forms import (
    CarreraForm, MateriaForm, HorarioForm, HorarioBloqueFormSet, AulaForm,
    MateriaAsignacionForm, HorarioFiltroForm,
    UsuarioCrearForm, UsuarioEditarForm, CambiarPasswordForm,
)
from .middleware import SESSION_DEBE_CAMBIAR_PASSWORD
from .decorators import (
    admin_required, editor_or_admin_required, manager_or_admin_required,
    is_admin, is_manager_or_admin, is_director,
    filtro_materias_editables, puede_editar_materia,
)

DIA_ORDER = {d: i for i, (d, _) in enumerate(HorarioBloque.DIA_CHOICES)}


def _nombre_docente(user):
    """Devuelve nombre completo o username del usuario, o '' si es None."""
    if user is None:
        return ''
    return user.get_full_name() or user.username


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
    carreras = Carrera.objects.annotate(n_materias=Count('planes__materias')).order_by('nombre')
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

    # Construir estructura: {ano: {1: [...], 2: [...], 3: [...]}}
    plan = {
        ano: {1: [], 2: [], 3: []}
        for ano in range(1, carrera.duracion_anos + 1)
    }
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
        for ano in range(1, carrera.duracion_anos + 1)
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
    aulas = Aula.objects.annotate(n_bloques=Count('bloques'))
    return render(request, 'horarios/aula_list.html', {'aulas': aulas})


def aula_detail(request, pk):
    aula = get_object_or_404(Aula, pk=pk)

    bloques = (
        HorarioBloque.objects
        .filter(aula=aula)
        .select_related('horario__materia__docente')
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
                '_docentes':   {h.materia.docente_id},
                '_docente_obj': h.materia.docente,
            }
        else:
            merged[key]['_docentes'].add(h.materia.docente_id)

    bloques_por_dia = {}
    for (dia, *_), entry in merged.items():
        # Mostrar docente solo si todos los fusionados tienen el mismo (por ID)
        docentes = entry['_docentes'] - {None}
        if len(docentes) == 1:
            entry['docente'] = _nombre_docente(entry['_docente_obj'])
        else:
            entry['docente'] = ''
        del entry['_docentes']
        del entry['_docente_obj']
        bloques_por_dia.setdefault(dia, []).append(entry)

    dias_ordenados = sorted(bloques_por_dia.keys(), key=lambda d: DIA_ORDER.get(d, 99))
    for dia in dias_ordenados:
        bloques_por_dia[dia].sort(key=lambda b: b['hora_inicio'])

    all_blocks = [b for blocks in bloques_por_dia.values() for b in blocks]

    if all_blocks:
        min_min = min(b['hora_inicio'].hour * 60 + b['hora_inicio'].minute for b in all_blocks)
        max_min = max(b['hora_fin'].hour * 60 + b['hora_fin'].minute for b in all_blocks)
        min_min = (min_min // 60) * 60
        max_min = ((max_min + 59) // 60) * 60
        total_height = (max_min - min_min) * _CAL_PX_PER_HOUR // 60
        time_labels = [
            {'label': f"{h:02d}:00", 'top': (h * 60 - min_min) * _CAL_PX_PER_HOUR // 60}
            for h in range(min_min // 60, max_min // 60 + 1)
        ]
        materias_unicas = sorted({b['materia'] for b in all_blocks})
        color_map = {m: _CAL_COLORS[i % len(_CAL_COLORS)] for i, m in enumerate(materias_unicas)}
        for blocks in bloques_por_dia.values():
            for b in blocks:
                start_m = b['hora_inicio'].hour * 60 + b['hora_inicio'].minute
                end_m   = b['hora_fin'].hour * 60 + b['hora_fin'].minute
                b['top']    = (start_m - min_min) * _CAL_PX_PER_HOUR // 60
                b['height'] = max(28, (end_m - start_m) * _CAL_PX_PER_HOUR // 60)
                b['color']  = color_map[b['materia']]
    else:
        total_height = 0
        time_labels  = []

    todos_los_dias = [dia for dia, _ in HorarioBloque.DIA_CHOICES]
    horarios_agrupados = [
        {'dia': dia, 'dia_display': _DIA_DISPLAY[dia], 'bloques': bloques_por_dia.get(dia, [])}
        for dia in todos_los_dias
    ]

    return render(request, 'horarios/aula_detail.html', {
        'aula':              aula,
        'horarios_agrupados': horarios_agrupados,
        'time_labels':       time_labels,
        'total_height':      total_height,
    })


@editor_or_admin_required
def aula_crear_inline(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    form = AulaForm(request.POST)
    if form.is_valid():
        aula = form.save()
        return JsonResponse({'pk': aula.pk, 'display': str(aula)})
    errors = {field: list(errs) for field, errs in form.errors.items()}
    return JsonResponse({'errors': errors}, status=400)


def _entero(valor, por_defecto):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return por_defecto


def _bloques_por_dia(horarios):
    """{dia: [entrada, ...]} con los bloques de los horarios dados, ordenados por hora."""
    bloques_por_dia = {}
    for h in horarios:
        for bloque in h.bloques.all():
            bloques_por_dia.setdefault(bloque.dia_semana, []).append({
                'materia': h.materia.nombre,
                'docente': _nombre_docente(h.materia.docente),
                'aula': bloque.aula,
                'primer_dia': h.primer_dia_actividades,
                'hora_inicio': bloque.hora_inicio,
                'hora_fin': bloque.hora_fin,
            })
    for bloques in bloques_por_dia.values():
        bloques.sort(key=lambda b: b['hora_inicio'])
    return bloques_por_dia


def _minutos(t):
    return t.hour * 60 + t.minute


def _posicionar(bloques_por_dia, min_min):
    """Calcula top/height/color de cada bloque relativo al inicio de la grilla (min_min)."""
    todos = [b for bloques in bloques_por_dia.values() for b in bloques]
    materias_unicas = sorted({b['materia'] for b in todos})
    color_map = {m: _CAL_COLORS[i % len(_CAL_COLORS)] for i, m in enumerate(materias_unicas)}
    for b in todos:
        inicio, fin = _minutos(b['hora_inicio']), _minutos(b['hora_fin'])
        b['top'] = (inicio - min_min) * _CAL_PX_PER_HOUR // 60
        b['height'] = max(28, (fin - inicio) * _CAL_PX_PER_HOUR // 60)
        b['color'] = color_map[b['materia']]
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
    ano_range = anos_dictados or list(range(1, carrera.duracion_anos + 1))
    ano_tabs = [
        {'ano': a, 'planes': [p.nombre_corto for p in planes if p.dicta(a)] if varios_planes else []}
        for a in ano_range
    ]

    ano = _entero(request.GET.get('ano'), ano_range[0])
    ano = max(1, min(ano, carrera.duracion_anos))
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
        .select_related('materia__docente', 'materia__plan')
        .prefetch_related('bloques')
    )
    por_plan = {p.pk: _bloques_por_dia([h for h in horarios if h.materia.plan_id == p.pk])
                for p in planes_que_dictan}

    # Mismo rango horario en todas las columnas para que queden alineadas
    todos = [b for dias in por_plan.values() for bloques in dias.values() for b in bloques]
    if todos:
        min_min = min(_minutos(b['hora_inicio']) for b in todos) // 60 * 60
        max_min = (max(_minutos(b['hora_fin']) for b in todos) + 59) // 60 * 60
        total_height = (max_min - min_min) * _CAL_PX_PER_HOUR // 60
        time_labels = [
            {'label': f"{h:02d}:00", 'top': (h * 60 - min_min) * _CAL_PX_PER_HOUR // 60}
            for h in range(min_min // 60, max_min // 60 + 1)
        ]
    else:
        min_min, total_height, time_labels = 0, 0, []

    columnas = []
    for plan in planes_que_dictan:
        horarios_plan = [h for h in horarios if h.materia.plan_id == plan.pk]
        columnas.append({
            'plan': plan,
            'es_por_defecto': por_defecto is not None and plan.pk == por_defecto.pk,
            'horarios_agrupados': _posicionar(por_plan[plan.pk], min_min),
            'hay_bloques': any(por_plan[plan.pk].values()),
            'primeros_dias': sorted(
                [{'materia': h.materia.nombre, 'fecha': h.primer_dia_actividades} for h in horarios_plan],
                key=lambda x: x['fecha'],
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


# ─── Panel dashboard ──────────────────────────────────────────────────────────

@editor_or_admin_required
def panel_dashboard(request):
    user = request.user
    if is_admin(user):
        context = {
            'total_carreras': Carrera.objects.count(),
            'total_materias': Materia.objects.count(),
            'total_horarios': Horario.objects.count(),
            'total_usuarios': User.objects.count(),
            'is_admin_user': True,
            'is_manager_user': False,
        }
    elif is_manager_or_admin(user):
        from django.contrib.auth.models import Group
        editor_group = Group.objects.filter(name='editor').first()
        total_editores = User.objects.filter(groups=editor_group).count() if editor_group else 0
        context = {
            'total_editores': total_editores,
            'total_asignaciones': MateriaAsignacion.objects.count(),
            'is_admin_user': False,
            'is_manager_user': True,
        }
    elif is_director(user):
        carreras = list(Carrera.objects.filter(directores__usuario=user).order_by('nombre'))
        for c in carreras:
            # Solo materias de los años que se están dictando en cada plan
            en_dictado = Materia.objects.filter(plan__carrera=c).filter(q_materias_en_dictado())
            c.n_materias = en_dictado.count()
            c.n_con_horario = en_dictado.filter(horario__isnull=False).count()
            c.n_sin_horario = c.n_materias - c.n_con_horario
        context = {
            'carreras_dirigidas': carreras,
            'is_admin_user': False,
            'is_manager_user': False,
            'is_director_user': True,
        }
    else:
        asignaciones = MateriaAsignacion.objects.filter(
            usuario=user
        ).select_related('materia__plan__carrera')
        context = {
            'asignaciones': asignaciones,
            'total_horarios': Horario.objects.filter(
                materia__asignaciones__usuario=user
            ).count(),
            'is_admin_user': False,
            'is_manager_user': False,
        }
    return render(request, 'horarios/admin_panel/dashboard.html', context)


# ─── Horarios: lista de materias con su estado ───────────────────────────────

@editor_or_admin_required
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
            qs = Materia.objects.filter(plan__carrera=carrera_sel).select_related('plan__carrera', 'docente')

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

@editor_or_admin_required
def horario_editar(request, materia_pk):
    materia = get_object_or_404(Materia.objects.select_related('plan__carrera'), pk=materia_pk)

    if not puede_editar_materia(request.user, materia):
        return HttpResponseForbidden("No tenés permisos para editar el horario de esta materia.")

    # Obtener o crear el Horario de esta materia
    horario = getattr(materia, 'horario', None)

    if request.method == 'POST':
        form = HorarioForm(request.POST, instance=horario)
        formset = HorarioBloqueFormSet(request.POST, instance=horario or Horario())

        if form.is_valid():
            horario_obj = form.save(commit=False)
            horario_obj.materia = materia
            horario_obj.save()

            formset = HorarioBloqueFormSet(request.POST, instance=horario_obj)
            if formset.is_valid():
                formset.save()
                messages.success(request, f'Horario de {materia.nombre} guardado.')
                url = reverse('horario_materia_list')
                return redirect(
                    f"{url}?carrera={materia.carrera_id}"
                    f"&ano={materia.ano}&cuatrimestre={materia.cuatrimestre}"
                )
    else:
        form = HorarioForm(instance=horario)
        formset = HorarioBloqueFormSet(instance=horario or Horario())

    return render(request, 'horarios/admin_panel/horario/form.html', {
        'materia':           materia,
        'form':              form,
        'formset':           formset,
        'horario':           horario,
        'aulas_disponibles': Aula.objects.all(),
        'aula_form':         AulaForm(),
    })


@editor_or_admin_required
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
    carreras = Carrera.objects.annotate(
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
        carrera.plan_por_defecto = PlanEstudio.objects.create(carrera=carrera, codigo='')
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
    carrera_id = request.GET.get('carrera')
    carreras = Carrera.objects.all()
    materias = Materia.objects.select_related('plan__carrera')
    if carrera_id:
        materias = materias.filter(plan__carrera_id=carrera_id)
    return render(request, 'horarios/admin_panel/materia/list.html', {
        'materias': materias,
        'carreras': carreras,
        'carrera_id_selected': carrera_id,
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


# ─── Asignaciones (admin + manager) ──────────────────────────────────────────

@manager_or_admin_required
def asignacion_list(request):
    qs = MateriaAsignacion.objects.select_related('usuario', 'materia__plan__carrera')
    if not is_admin(request.user):
        qs = qs.filter(usuario__perfil_editor__creado_por=request.user)
    asignaciones = qs.order_by('usuario__username', 'materia__plan__carrera__nombre', 'materia__ano')
    return render(request, 'horarios/admin_panel/asignacion/list.html', {
        'asignaciones': asignaciones
    })


@manager_or_admin_required
def asignacion_create(request):
    form = MateriaAsignacionForm(request.POST or None, manager=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, 'Asignación creada.')
        return redirect('asignacion_list')
    return render(request, 'horarios/admin_panel/asignacion/form.html', {
        'form': form, 'titulo': 'Nueva Asignación'
    })


@manager_or_admin_required
def asignacion_delete(request, pk):
    asignacion = get_object_or_404(MateriaAsignacion, pk=pk)
    if not is_admin(request.user):
        perfil = getattr(asignacion.usuario, 'perfil_editor', None)
        if perfil is None or perfil.creado_por_id != request.user.pk:
            return HttpResponseForbidden("Solo podés eliminar asignaciones de usuarios que vos creaste.")
    if request.method == 'POST':
        asignacion.delete()
        messages.success(request, 'Asignación eliminada.')
        return redirect('asignacion_list')
    return render(request, 'horarios/admin_panel/asignacion/confirm_delete.html', {
        'object': asignacion
    })


# ─── Usuarios editores (admin + manager) ─────────────────────────────────────

@manager_or_admin_required
def usuario_list(request):
    if is_admin(request.user):
        usuarios = User.objects.prefetch_related('groups', 'direcciones__carrera').order_by('username')
    else:
        # Managers solo ven los usuarios que ellos crearon
        usuarios = User.objects.filter(
            perfil_editor__creado_por=request.user
        ).prefetch_related('groups').order_by('username')
    return render(request, 'horarios/admin_panel/usuario/list.html', {
        'usuarios': usuarios,
    })


def _materias_por_carrera():
    """Devuelve lista de (carrera, [materias]) ordenada para el checklist."""
    from itertools import groupby
    qs = Materia.objects.select_related('plan__carrera').order_by(
        'plan__carrera__nombre', 'ano', 'cuatrimestre', 'nombre'
    )
    resultado = []
    for carrera, mats in groupby(qs, key=lambda m: m.carrera):
        resultado.append((carrera, list(mats)))
    return resultado


def _guardar_asignaciones(usuario, materia_ids):
    materia_ids = set(materia_ids)

    # Materias que se van a quitar a este usuario
    quitadas = set(
        MateriaAsignacion.objects.filter(usuario=usuario)
        .exclude(materia_id__in=materia_ids)
        .values_list('materia_id', flat=True)
    )

    MateriaAsignacion.objects.filter(usuario=usuario).delete()

    if materia_ids:
        MateriaAsignacion.objects.bulk_create([
            MateriaAsignacion(usuario=usuario, materia_id=mid)
            for mid in materia_ids
        ])
        # Este usuario pasa a ser docente de las materias asignadas
        Materia.objects.filter(id__in=materia_ids).update(docente=usuario)

    # Si este usuario era docente de materias que se le quitaron, limpiar el campo
    Materia.objects.filter(id__in=quitadas, docente=usuario).update(docente=None)


@manager_or_admin_required
def usuario_create(request):
    creator_is_admin = is_admin(request.user)
    form = UsuarioCrearForm(request.POST or None, creator_is_admin=creator_is_admin)
    if form.is_valid():
        user = form.save()
        materia_ids = [int(x) for x in request.POST.getlist('materias')]
        _guardar_asignaciones(user, materia_ids)
        PerfilEditor.objects.create(usuario=user, creado_por=request.user)
        messages.success(request, f'Usuario "{user.username}" creado correctamente.')
        return redirect('usuario_list')
    return render(request, 'horarios/admin_panel/usuario/form.html', {
        'form': form,
        'titulo': 'Nuevo usuario',
        'carreras_materias': _materias_por_carrera(),
        'asignadas_ids': set(int(x) for x in request.POST.getlist('materias')),
    })


@manager_or_admin_required
def usuario_edit(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    if not is_admin(request.user) and is_admin(usuario):
        return HttpResponseForbidden("No tenés permisos para editar un administrador.")
    if not is_admin(request.user):
        perfil = getattr(usuario, 'perfil_editor', None)
        if perfil is None or perfil.creado_por_id != request.user.pk:
            return HttpResponseForbidden("Solo podés editar usuarios que vos creaste.")
    creator_is_admin = is_admin(request.user)
    form = UsuarioEditarForm(request.POST or None, instance=usuario, creator_is_admin=creator_is_admin)
    if form.is_valid():
        form.save()
        materia_ids = [int(x) for x in request.POST.getlist('materias')]
        _guardar_asignaciones(usuario, materia_ids)
        messages.success(request, 'Usuario actualizado.')
        return redirect('usuario_list')
    # Para el GET, cargar las asignaciones actuales
    if request.method == 'GET':
        asignadas_ids = set(
            MateriaAsignacion.objects.filter(usuario=usuario).values_list('materia_id', flat=True)
        )
    else:
        asignadas_ids = set(int(x) for x in request.POST.getlist('materias'))
    return render(request, 'horarios/admin_panel/usuario/form.html', {
        'form': form,
        'titulo': f'Editar usuario: {usuario.username}',
        'object': usuario,
        'carreras_materias': _materias_por_carrera(),
        'asignadas_ids': asignadas_ids,
    })


@manager_or_admin_required
def usuario_delete(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    if not is_admin(request.user) and is_admin(usuario):
        return HttpResponseForbidden("No tenés permisos para eliminar un administrador.")
    if not is_admin(request.user):
        perfil = getattr(usuario, 'perfil_editor', None)
        if perfil is None or perfil.creado_por_id != request.user.pk:
            return HttpResponseForbidden("Solo podés eliminar usuarios que vos creaste.")
    if request.method == 'POST':
        usuario.delete()
        messages.success(request, 'Usuario eliminado.')
        return redirect('usuario_list')
    n_asignaciones = MateriaAsignacion.objects.filter(usuario=usuario).count()
    return render(request, 'horarios/admin_panel/usuario/confirm_delete.html', {
        'object': usuario, 'n_asignaciones': n_asignaciones,
    })


# ─── Reportes (admin + manager) ───────────────────────────────────────────────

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
        .select_related('aula', 'horario__materia__plan__carrera', 'horario__materia__docente')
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
            'docente':     _nombre_docente(b.horario.materia.docente),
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
                doc_a = a.horario.materia.docente_id
                doc_b = b.horario.materia.docente_id
                if doc_a and doc_b and doc_a == doc_b:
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
    return render(request, 'horarios/admin_panel/aula/list.html', {'aulas': aulas})


@admin_required
def aula_panel_create(request):
    form = AulaForm(request.POST or None)
    if form.is_valid():
        form.save()
        messages.success(request, 'Aula creada correctamente.')
        return redirect('aula_panel_list')
    return render(request, 'horarios/admin_panel/aula/form.html', {
        'form': form, 'titulo': 'Nueva aula',
    })


@admin_required
def aula_panel_edit(request, pk):
    aula = get_object_or_404(Aula, pk=pk)
    form = AulaForm(request.POST or None, instance=aula)
    if form.is_valid():
        form.save()
        messages.success(request, 'Aula actualizada.')
        return redirect('aula_panel_list')
    return render(request, 'horarios/admin_panel/aula/form.html', {
        'form': form, 'titulo': f'Editar: {aula}', 'object': aula,
    })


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


@manager_or_admin_required
def reporte_index(request):
    return render(request, 'horarios/reportes/index.html', {
        'is_admin_user': is_admin(request.user),
        'carreras': Carrera.objects.all(),
    })


@manager_or_admin_required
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


@manager_or_admin_required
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


@manager_or_admin_required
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


@manager_or_admin_required
def reporte_aulas(request):
    aulas = _datos_aulas()
    return render(request, 'horarios/reportes/aulas.html', {'aulas': aulas})


@manager_or_admin_required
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


@manager_or_admin_required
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


@manager_or_admin_required
def reporte_conflictos(request):
    conflictos = _datos_conflictos()
    return render(request, 'horarios/reportes/conflictos.html', {
        'conflictos': conflictos,
        'total': len(conflictos),
    })


@manager_or_admin_required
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


@manager_or_admin_required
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
    ('Primer día de actividades', 24), ('Plan', 22),
]
_COL_PRIMER_DIA = 9  # columna con formato de fecha


def _bloques_horarios(carreras_ids):
    """Bloques horarios de las carreras dadas, con todo lo necesario para exportar."""
    return (
        HorarioBloque.objects
        .filter(horario__materia__plan__carrera_id__in=carreras_ids)
        .select_related('aula', 'horario__materia__plan', 'horario__materia__docente')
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

    for ano in range(1, carrera.duracion_anos + 1):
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
                _nombre_docente(m.docente) or '—',
                b.get_dia_semana_display(),
                b.hora_inicio.strftime('%H:%M'),
                b.hora_fin.strftime('%H:%M'),
                str(b.aula) if b.aula else '—',
                b.horario.primer_dia_actividades,
                m.plan.nombre_corto,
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
