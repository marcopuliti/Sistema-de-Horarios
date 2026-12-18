from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.db.models import Count

from .models import (
    Aula, Carrera, DirectorCarrera, Horario, HorarioBloque, Materia,
    PlanEstudio, PlanTransicion, TransicionDictado, BloqueIngreso, ConsultaIngreso,
)

admin.site.site_header = "Sistema de Horarios – Administración"
admin.site.site_title = "Horarios Facultad"
admin.site.index_title = "Panel de Control"


def _nombre_usuario(user):
    return (user.get_full_name() or user.username) if user else '—'


# ─── Inlines ──────────────────────────────────────────────────────────────────

class HorarioBloqueInline(admin.TabularInline):
    model = HorarioBloque
    extra = 1
    fields = ('dia_semana', 'hora_inicio', 'hora_fin', 'aula')
    autocomplete_fields = ('aula',)


class DirectorPorCarreraInline(admin.TabularInline):
    model = DirectorCarrera
    extra = 1
    fields = ('usuario',)
    raw_id_fields = ('usuario',)
    verbose_name_plural = 'Directores de la carrera'


class PlanPorCarreraInline(admin.TabularInline):
    model = PlanEstudio
    extra = 0
    fields = ('codigo', 'dicta_ano_1', 'dicta_ano_2', 'dicta_ano_3', 'dicta_ano_4', 'dicta_ano_5',
              'cantidad_materias')
    readonly_fields = ('cantidad_materias',)
    verbose_name_plural = 'Planes de estudios'

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n_materias=Count('materias'))

    @admin.display(description='Materias')
    def cantidad_materias(self, obj):
        return getattr(obj, '_n_materias', 0) if obj.pk else '—'


class DirectorPorUsuarioInline(admin.TabularInline):
    model = DirectorCarrera
    extra = 0
    fields = ('carrera',)
    autocomplete_fields = ('carrera',)
    verbose_name_plural = 'Carreras que dirige (requiere el grupo "director")'


# ─── Usuarios ─────────────────────────────────────────────────────────────────

admin.site.unregister(User)


@admin.register(User)
class UsuarioAdmin(BaseUserAdmin):
    list_display = ('username', 'get_nombre', 'email', 'get_roles', 'n_carreras', 'is_active', 'last_login')
    list_filter = ('groups', 'is_active', 'is_superuser')
    inlines = [DirectorPorUsuarioInline]

    def get_queryset(self, request):
        return (
            super().get_queryset(request)
            .prefetch_related('groups')
            .annotate(
                _n_carreras=Count('direcciones', distinct=True),
            )
        )

    def get_inlines(self, request, obj):
        # En el alta (obj=None) Django muestra solo usuario y contraseña
        return self.inlines if obj else []

    @admin.display(description='Nombre', ordering='last_name')
    def get_nombre(self, obj):
        return obj.get_full_name() or '—'

    @admin.display(description='Rol')
    def get_roles(self, obj):
        roles = [g.name for g in obj.groups.all()]
        if obj.is_superuser:
            roles.insert(0, 'superuser')
        return ', '.join(roles) or '—'

    @admin.display(description='Carreras dirigidas', ordering='_n_carreras')
    def n_carreras(self, obj):
        return obj._n_carreras


# ─── Estructura académica ─────────────────────────────────────────────────────

class CarreraAdminForm(forms.ModelForm):
    """En el selector de plan por defecto solo se ofrecen los planes de la propia carrera.
    Lo usan tanto la ficha como la lista (list_editable)."""

    class Meta:
        model = Carrera
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields.get('plan_por_defecto')
        if campo is None:
            return
        campo.queryset = (PlanEstudio.objects.filter(carrera=self.instance).order_by('codigo', 'pk')
                          if self.instance.pk else PlanEstudio.objects.none())
        campo.label_from_instance = lambda plan: plan.nombre_corto
        campo.empty_label = '— El más antiguo —'


@admin.register(Carrera)
class CarreraAdmin(admin.ModelAdmin):
    form = CarreraAdminForm
    list_display = ('nombre', 'codigo', 'plan_por_defecto', 'duracion_anos', 'plan_count', 'materia_count',
                    'horario_count', 'get_directores')
    list_editable = ('plan_por_defecto',)  # se asigna desde la lista con un selector por carrera
    list_filter = ('duracion_anos',)
    search_fields = ('nombre', 'codigo')
    ordering = ('nombre',)
    inlines = [PlanPorCarreraInline, DirectorPorCarreraInline]

    def get_changelist_form(self, request, **kwargs):
        # Django no usa `form` para la lista editable: hay que pasarlo para que cada fila
        # ofrezca solo los planes de su carrera.
        kwargs.setdefault('form', CarreraAdminForm)
        return super().get_changelist_form(request, **kwargs)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == 'plan_por_defecto':
            # Select simple, sin los botones de agregar/editar plan del admin
            return db_field.formfield(widget=forms.Select)
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def get_queryset(self, request):
        return (
            super().get_queryset(request)
            .annotate(
                _n_planes=Count('planes', distinct=True),
                _n_materias=Count('planes__materias', distinct=True),
                _n_horarios=Count('planes__materias__horario', distinct=True),
            )
            .prefetch_related('directores__usuario')
        )

    @admin.display(description='Planes', ordering='_n_planes')
    def plan_count(self, obj):
        return obj._n_planes

    @admin.display(description='Materias', ordering='_n_materias')
    def materia_count(self, obj):
        return obj._n_materias

    @admin.display(description='Con horario', ordering='_n_horarios')
    def horario_count(self, obj):
        return obj._n_horarios

    @admin.display(description='Directores')
    def get_directores(self, obj):
        return ', '.join(_nombre_usuario(d.usuario) for d in obj.directores.all()) or '—'


@admin.register(PlanEstudio)
class PlanEstudioAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'carrera', 'codigo', 'es_por_defecto',
                    'dicta_ano_1', 'dicta_ano_2', 'dicta_ano_3', 'dicta_ano_4', 'dicta_ano_5', 'materia_count')
    # Código y años en dictado se editan directo desde la lista.
    # El plan por defecto se elige en Carreras.
    list_editable = ('codigo', 'dicta_ano_1', 'dicta_ano_2', 'dicta_ano_3', 'dicta_ano_4', 'dicta_ano_5')
    list_filter = ('carrera', 'dicta_ano_1', 'dicta_ano_2', 'dicta_ano_3', 'dicta_ano_4', 'dicta_ano_5')
    list_select_related = ('carrera',)
    search_fields = ('codigo', 'carrera__nombre', 'carrera__codigo')
    autocomplete_fields = ('carrera',)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n_materias=Count('materias'))

    @admin.display(description='Materias', ordering='_n_materias')
    def materia_count(self, obj):
        return obj._n_materias

    @admin.display(description='Por defecto', boolean=True)
    def es_por_defecto(self, obj):
        return obj.es_por_defecto


class TieneHorarioFilter(admin.SimpleListFilter):
    title = 'horario cargado'
    parameter_name = 'tiene_horario'

    def lookups(self, request, model_admin):
        return [('si', 'Con horario'), ('no', 'Sin horario')]

    def queryset(self, request, queryset):
        if self.value() == 'si':
            return queryset.filter(horario__isnull=False)
        if self.value() == 'no':
            return queryset.filter(horario__isnull=True)
        return queryset


@admin.register(Materia)
class MateriaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'codigo', 'get_docente', 'get_carrera', 'get_plan', 'ano', 'cuatrimestre', 'tiene_horario')
    list_filter = (TieneHorarioFilter, 'plan__carrera', 'ano', 'cuatrimestre')
    list_select_related = ('plan__carrera', 'docente', 'horario')
    search_fields = ('nombre', 'codigo', 'plan__codigo', 'plan__carrera__nombre', 'plan__carrera__codigo',
                     'docente__first_name', 'docente__last_name', 'docente__username', 'docente__email')
    ordering = ('plan__carrera__nombre', 'ano', 'cuatrimestre', 'nombre')
    autocomplete_fields = ('plan',)
    raw_id_fields = ('docente',)

    @admin.display(description='Docente', ordering='docente__last_name')
    def get_docente(self, obj):
        return _nombre_usuario(obj.docente)

    @admin.display(description='Carrera', ordering='plan__carrera__nombre')
    def get_carrera(self, obj):
        return obj.plan.carrera

    @admin.display(description='Plan', ordering='plan__codigo')
    def get_plan(self, obj):
        return obj.plan.nombre_corto

    @admin.display(description='Horario', boolean=True)
    def tiene_horario(self, obj):
        return hasattr(obj, 'horario')


@admin.register(Aula)
class AulaAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'ubicacion', 'planta', 'nombre', 'aprobada', 'creada_por', 'bloques_count')
    list_filter = ('aprobada', 'ubicacion', 'planta')
    list_select_related = ('creada_por',)
    search_fields = ('nombre', 'ubicacion', 'planta')
    ordering = ('ubicacion', 'planta', 'nombre')
    raw_id_fields = ('creada_por',)
    actions = ['aceptar_aulas']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n_bloques=Count('bloques'))

    @admin.display(description='Usos', ordering='_n_bloques')
    def bloques_count(self, obj):
        return obj._n_bloques

    @admin.action(description='Aceptar las aulas seleccionadas')
    def aceptar_aulas(self, request, queryset):
        n = queryset.filter(aprobada=False).update(aprobada=True)
        self.message_user(request, f'{n} aula(s) aceptada(s). Para vincular una con otra existente usá /panel/aulas/pendientes/.')


@admin.register(Horario)
class HorarioAdmin(admin.ModelAdmin):
    list_display = ('materia', 'get_carrera', 'get_ano', 'get_docente', 'primer_dia_actividades', 'bloques_count')
    list_filter = ('materia__plan__carrera', 'materia__ano', 'materia__cuatrimestre')
    list_select_related = ('materia__plan__carrera', 'materia__docente')
    search_fields = ('materia__nombre', 'materia__plan__carrera__nombre',
                     'materia__docente__first_name', 'materia__docente__last_name', 'materia__docente__username')
    date_hierarchy = 'primer_dia_actividades'
    autocomplete_fields = ('materia',)
    inlines = [HorarioBloqueInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n_bloques=Count('bloques'))

    @admin.display(description='Docente', ordering='materia__docente__last_name')
    def get_docente(self, obj):
        return _nombre_usuario(obj.materia.docente)

    @admin.display(description='Carrera', ordering='materia__plan__carrera__nombre')
    def get_carrera(self, obj):
        return obj.materia.carrera.nombre

    @admin.display(description='Año', ordering='materia__ano')
    def get_ano(self, obj):
        return f"{obj.materia.ano}° año"

    @admin.display(description='Bloques', ordering='_n_bloques')
    def bloques_count(self, obj):
        return obj._n_bloques


# ─── Permisos ─────────────────────────────────────────────────────────────────

@admin.register(DirectorCarrera)
class DirectorCarreraAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'get_nombre', 'carrera', 'en_grupo_director')
    list_filter = ('carrera',)
    list_select_related = ('usuario', 'carrera')
    search_fields = ('usuario__username', 'usuario__first_name', 'usuario__last_name',
                     'carrera__nombre', 'carrera__codigo')
    raw_id_fields = ('usuario',)
    autocomplete_fields = ('carrera',)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('usuario__groups')

    @admin.display(description='Nombre', ordering='usuario__last_name')
    def get_nombre(self, obj):
        return obj.usuario.get_full_name() or '—'

    @admin.display(description='Grupo "director"', boolean=True)
    def en_grupo_director(self, obj):
        # Sin el grupo, el vínculo no da permisos (ver decorators.puede_editar_materia)
        return any(g.name == 'director' for g in obj.usuario.groups.all())


class TransicionDictadoInline(admin.TabularInline):
    model = TransicionDictado
    extra = 0
    fields = ('anio', 'plan', 'dicta_ano_1', 'dicta_ano_2', 'dicta_ano_3', 'dicta_ano_4', 'dicta_ano_5')

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'plan':
            kwargs['queryset'] = PlanEstudio.objects.select_related('carrera')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(PlanTransicion)
class PlanTransicionAdmin(admin.ModelAdmin):
    """Más cómodo desde el panel (/panel/carreras/<id>/transicion/), con una fila por año."""
    list_display = ('carrera', 'anio_aplicado', 'actualizado_el')
    list_select_related = ('carrera',)
    autocomplete_fields = ('carrera',)
    readonly_fields = ('anio_aplicado', 'actualizado_el')
    inlines = [TransicionDictadoInline]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        from .transicion import aplicar_planes_de_transicion
        aplicar_planes_de_transicion(carrera=form.instance.carrera)


@admin.register(BloqueIngreso)
class BloqueIngresoAdmin(admin.ModelAdmin):
    """Más cómodo desde el panel (/panel/ingreso/)."""
    list_display = ('carrera', 'tipo', 'dia_semana', 'hora_inicio', 'hora_fin', 'aula')
    list_filter = ('tipo', 'carrera')
    list_select_related = ('carrera', 'aula')
    autocomplete_fields = ('carrera', 'aula')


@admin.register(ConsultaIngreso)
class ConsultaIngresoAdmin(admin.ModelAdmin):
    """Más cómodo desde el panel (/panel/ingreso/consultas/)."""
    list_display = ('__str__', 'dia_semana', 'hora_inicio', 'hora_fin', 'cantidad_aulas')
    filter_horizontal = ('aulas',)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n_aulas=Count('aulas'))

    @admin.display(description='Aulas', ordering='_n_aulas')
    def cantidad_aulas(self, obj):
        return obj._n_aulas
