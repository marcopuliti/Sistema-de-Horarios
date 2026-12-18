from django import forms
from django.forms import inlineformset_factory
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from .models import Carrera, Materia, Horario, HorarioBloque, Aula, DirectorCarrera, PlanEstudio, BloqueIngreso, ConsultaIngreso


BS_INPUT = {'class': 'form-control'}
BS_SELECT = {'class': 'form-select'}


class CarreraForm(forms.ModelForm):
    class Meta:
        model = Carrera
        fields = ['nombre', 'codigo', 'plan_por_defecto']
        widgets = {
            'nombre': forms.TextInput(attrs=BS_INPUT),
            'codigo': forms.TextInput(attrs=BS_INPUT),
            'plan_por_defecto': forms.Select(attrs=BS_SELECT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            # Carrera nueva: todavía no tiene planes; se le crea uno al guardar, con esta duración
            del self.fields['plan_por_defecto']
            self.fields['duracion_plan'] = forms.TypedChoiceField(
                label='Duración del plan inicial', choices=PlanEstudio.DURACION_CHOICES, coerce=int, initial=5,
                widget=forms.Select(attrs=BS_SELECT),
                help_text='La duración es de cada plan de estudios; después podés agregar otros planes.',
            )
            return
        campo = self.fields['plan_por_defecto']
        campo.queryset = self.instance.planes.order_by('codigo', 'pk')
        campo.label_from_instance = lambda plan: plan.nombre_corto
        campo.empty_label = '— El más antiguo —'


ANOS_DICTADO = [f'dicta_ano_{a}' for a in range(1, 6)]


class PlanEstudioForm(forms.ModelForm):
    es_por_defecto = forms.BooleanField(
        required=False,
        label='Plan por defecto de la carrera',
        help_text='Es el que se muestra primero en la página pública de la carrera.',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model = PlanEstudio
        fields = ['carrera', 'codigo', 'duracion_anos'] + ANOS_DICTADO
        widgets = {
            'carrera': forms.Select(attrs=BS_SELECT),
            'duracion_anos': forms.Select(attrs=BS_SELECT),
            'codigo': forms.TextInput(attrs={**BS_INPUT, 'placeholder': 'p. ej. 13/08'}),
            **{campo: forms.CheckboxInput(attrs={'class': 'form-check-input'}) for campo in ANOS_DICTADO},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.dicta_por_transicion = False
        if self.instance.pk:
            # Un plan con materias no se cambia de carrera
            self.fields['carrera'].disabled = True
            self.fields['es_por_defecto'].initial = self.instance.es_por_defecto
            # Si el plan de transición define este año, los años en dictado salen de ahí
            from .models import TransicionDictado
            from .transicion import anio_actual
            if TransicionDictado.objects.filter(plan=self.instance, anio=anio_actual()).exists():
                self.dicta_por_transicion = True
                for campo in ANOS_DICTADO:
                    self.fields[campo].disabled = True

    def clean(self):
        cleaned = super().clean()
        duracion = cleaned.get('duracion_anos') or (self.instance.duracion_anos if self.instance.pk else 5)
        for n in range(duracion + 1, 6):  # años que el plan no tiene: no se pueden dictar
            if not self.fields[f'dicta_ano_{n}'].disabled:
                cleaned[f'dicta_ano_{n}'] = False
        return cleaned

    def clean_codigo(self):
        codigo = (self.cleaned_data.get('codigo') or '').strip()
        carrera = self.cleaned_data.get('carrera') or (self.instance.carrera if self.instance.pk else None)
        if codigo and carrera and PlanEstudio.objects.filter(carrera=carrera, codigo=codigo)                 .exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f'{carrera.nombre} ya tiene un plan con el código {codigo}.')
        return codigo

    def save(self, commit=True):
        plan = super().save(commit=commit)
        if commit:
            carrera = plan.carrera
            if self.cleaned_data.get('es_por_defecto'):
                carrera.plan_por_defecto = plan
            elif carrera.plan_por_defecto_id == plan.pk:
                carrera.plan_por_defecto = None  # vuelve a mostrarse el más antiguo
            carrera.save(update_fields=['plan_por_defecto'])
        return plan


class MateriaForm(forms.ModelForm):
    class Meta:
        model = Materia
        fields = ['plan', 'nombre', 'codigo', 'docente_nombre', 'docente_email', 'ano', 'cuatrimestre']
        widgets = {
            'plan':         forms.Select(attrs=BS_SELECT),
            'nombre':       forms.TextInput(attrs=BS_INPUT),
            'codigo':       forms.TextInput(attrs=BS_INPUT),
            'docente_nombre': forms.TextInput(attrs=BS_INPUT),
            'docente_email':  forms.EmailInput(attrs=BS_INPUT),
            'ano':          forms.Select(attrs=BS_SELECT),
            'cuatrimestre': forms.Select(attrs=BS_SELECT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['plan'].queryset = PlanEstudio.objects.select_related('carrera').order_by(
            'carrera__nombre', 'codigo', 'pk'
        )
        self.fields['plan'].label_from_instance = lambda p: f'{p.carrera.nombre} · {p.nombre_corto}'


class HorarioForm(forms.ModelForm):
    """Datos generales del horario. El docente responsable y su email son de la materia: se
    cargan acá para que el director los complete junto con el horario."""

    docente_nombre = forms.CharField(
        label='Docente responsable', required=False, max_length=150,
        widget=forms.TextInput(attrs={**BS_INPUT, 'placeholder': 'Nombre y apellido'}),
    )
    docente_email = forms.EmailField(
        label='Email de contacto del docente', required=False,
        widget=forms.EmailInput(attrs={**BS_INPUT, 'placeholder': 'nombre@ejemplo.com'}),
        help_text='Se muestra en el horario público para que los estudiantes puedan escribirle.',
    )

    class Meta:
        model = Horario
        fields = ['primer_dia_actividades']
        widgets = {
            'primer_dia_actividades': forms.DateInput(attrs={**BS_INPUT, 'type': 'date'}, format='%Y-%m-%d'),
        }

    def __init__(self, *args, materia=None, **kwargs):
        super().__init__(*args, **kwargs)
        if materia is not None:
            self.fields['docente_nombre'].initial = materia.docente_nombre
            self.fields['docente_email'].initial = materia.docente_email

    def clean_docente_nombre(self):
        return ' '.join((self.cleaned_data.get('docente_nombre') or '').split())

    def clean_docente_email(self):
        return (self.cleaned_data.get('docente_email') or '').strip().lower()


class AulaForm(forms.ModelForm):
    class Meta:
        model = Aula
        fields = ['ubicacion', 'planta', 'nombre']
        widgets = {
            # Texto libre con sugerencias (datalist en la plantilla)
            'ubicacion': forms.TextInput(attrs={**BS_INPUT, 'list': 'edificios-existentes', 'autocomplete': 'off'}),
            'planta':    forms.TextInput(attrs={**BS_INPUT, 'list': 'plantas-existentes', 'autocomplete': 'off',
                                                'placeholder': 'p. ej. Planta baja, 1° Piso'}),
            'nombre':    forms.TextInput(attrs=BS_INPUT),
        }


NUEVO = '__nuevo__'      # opción "otro…" de los desplegables de edificio, planta y aula
SIN_PLANTA = '__vacia__'  # aulas sin planta


class AulaCascadaMixin:
    """Aula elegida en tres pasos (edificio → planta → aula) con la opción de escribir uno nuevo
    en cada paso. Lo usan los bloques de horario y los de ingreso (mismo modelo de campos y
    misma plantilla horario/_bloque_row.html). Un aula nueva se crea al guardar: si la propone
    alguien que no es admin, queda pendiente de aprobación (Aula.buscar_o_proponer)."""

    def _iniciar_aula(self, usuario):
        self.usuario = usuario
        self._aula = None
        self._aula_a_proponer = None
        for nombre, largo in (('edificio', None), ('edificio_nuevo', 100), ('planta', None),
                              ('planta_nueva', 50), ('aula_elegida', None), ('aula_nueva', 100)):
            self.fields[nombre] = forms.CharField(required=False, max_length=largo)
        aula = self.instance.aula if self.instance.pk else None
        if aula is not None:
            self.fields['edificio'].initial = aula.ubicacion
            self.fields['planta'].initial = aula.planta or SIN_PLANTA
            self.fields['aula_elegida'].initial = str(aula.pk)

    def clean(self):
        cleaned = super().clean()
        elegida = cleaned.get('aula_elegida') or ''
        if elegida == NUEVO:
            edificio = cleaned.get('edificio') or ''
            if edificio == NUEVO:
                edificio = cleaned.get('edificio_nuevo') or ''
            planta = cleaned.get('planta') or ''
            if planta == NUEVO:
                planta = cleaned.get('planta_nueva') or ''
                if not planta.strip():
                    self.add_error('planta_nueva', 'Escribí la planta nueva.')
            elif planta == SIN_PLANTA:
                planta = ''
            nombre = cleaned.get('aula_nueva') or ''
            if not edificio.strip():
                self.add_error('edificio_nuevo', 'Elegí o escribí el edificio.')
            if not nombre.strip():
                self.add_error('aula_nueva', 'Escribí el nombre del aula nueva.')
            self._aula_a_proponer = (edificio, planta, nombre)
        elif elegida:
            try:
                self._aula = Aula.objects.get(pk=int(elegida))
            except (ValueError, Aula.DoesNotExist):
                self.add_error('aula_elegida', 'El aula elegida no existe.')
        return cleaned

    def save(self, commit=True):
        bloque = super().save(commit=False)
        if self._aula_a_proponer:
            bloque.aula = Aula.buscar_o_proponer(*self._aula_a_proponer, usuario=self.usuario)
        else:
            bloque.aula = self._aula
        if commit:
            bloque.save()
        return bloque


_WIDGETS_BLOQUE = {
    'dia_semana':  forms.Select(attrs=BS_SELECT),
    'hora_inicio': forms.TimeInput(attrs={**BS_INPUT, 'type': 'time'}),
    'hora_fin':    forms.TimeInput(attrs={**BS_INPUT, 'type': 'time'}),
}


class HorarioBloqueForm(AulaCascadaMixin, forms.ModelForm):
    """Día, horario y aula de un bloque de una materia."""

    class Meta:
        model = HorarioBloque
        fields = ['dia_semana', 'hora_inicio', 'hora_fin']
        widgets = _WIDGETS_BLOQUE

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._iniciar_aula(usuario)


HorarioBloqueFormSet = inlineformset_factory(
    Horario,
    HorarioBloque,
    form=HorarioBloqueForm,
    extra=1,
    can_delete=True,
    min_num=1,
    validate_min=True,
)


class BloqueIngresoForm(AulaCascadaMixin, forms.ModelForm):
    """Día, horario y aula de un bloque de ingreso (curso de Matemática o taller disciplinar)."""

    class Meta:
        model = BloqueIngreso
        fields = ['dia_semana', 'hora_inicio', 'hora_fin']
        widgets = _WIDGETS_BLOQUE

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._iniciar_aula(usuario)

    def clean(self):
        cleaned = super().clean()
        inicio, fin = cleaned.get('hora_inicio'), cleaned.get('hora_fin')
        if inicio and fin and fin <= inicio:
            self.add_error('hora_fin', 'La hora de fin tiene que ser posterior a la de inicio.')
        return cleaned


class _BloquesIngresoBaseFormSet(forms.BaseInlineFormSet):
    """Solo los bloques de un tipo (`tipo`); los nuevos se guardan con ese tipo."""

    def __init__(self, *args, tipo=None, **kwargs):
        self.tipo = tipo
        super().__init__(*args, **kwargs)

    def get_queryset(self):
        return super().get_queryset().filter(tipo=self.tipo)

    def save_new(self, form, commit=True):
        form.instance.tipo = self.tipo
        return super().save_new(form, commit=commit)


def bloques_ingreso_formset(tipo):
    """Matemática: varios bloques. Taller disciplinar: uno solo."""
    taller = tipo == BloqueIngreso.TALLER
    return inlineformset_factory(
        Carrera, BloqueIngreso, form=BloqueIngresoForm, formset=_BloquesIngresoBaseFormSet,
        extra=1, can_delete=True, min_num=0, max_num=1 if taller else 1000, validate_max=taller,
    )


class ConsultaIngresoForm(forms.ModelForm):
    """Clase de consulta del ingreso: día, horario y varias aulas. Si falta un aula se puede
    escribir una nueva (queda pendiente de revisión si no la carga un admin)."""

    aula_nueva_edificio = forms.CharField(required=False, max_length=100, label='Edificio',
                                          widget=forms.TextInput(attrs={**BS_INPUT, 'list': 'edificios-existentes'}))
    aula_nueva_planta = forms.CharField(required=False, max_length=50, label='Planta',
                                        widget=forms.TextInput(attrs={**BS_INPUT, 'list': 'plantas-existentes'}))
    aula_nueva_nombre = forms.CharField(required=False, max_length=100, label='Aula',
                                        widget=forms.TextInput(attrs=BS_INPUT))

    class Meta:
        model = ConsultaIngreso
        fields = ['dia_semana', 'hora_inicio', 'hora_fin', 'aulas']
        widgets = {
            **_WIDGETS_BLOQUE,
            'aulas': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        self._aula_nueva = None
        self.fields['aulas'].queryset = Aula.objects.all()
        self.fields['aulas'].required = False

    def clean(self):
        cleaned = super().clean()
        inicio, fin = cleaned.get('hora_inicio'), cleaned.get('hora_fin')
        if inicio and fin and fin <= inicio:
            self.add_error('hora_fin', 'La hora de fin tiene que ser posterior a la de inicio.')
        edificio = (cleaned.get('aula_nueva_edificio') or '').strip()
        planta = (cleaned.get('aula_nueva_planta') or '').strip()
        nombre = (cleaned.get('aula_nueva_nombre') or '').strip()
        if edificio or planta or nombre:
            if not edificio:
                self.add_error('aula_nueva_edificio', 'Escribí el edificio del aula nueva.')
            if not nombre:
                self.add_error('aula_nueva_nombre', 'Escribí el nombre del aula nueva.')
            self._aula_nueva = (edificio, planta, nombre)
        return cleaned

    def save(self, commit=True):
        consulta = super().save(commit=commit)
        if commit and self._aula_nueva:
            consulta.aulas.add(Aula.buscar_o_proponer(*self._aula_nueva, usuario=self.usuario))
        return consulta


ROL_CHOICES = [('director', 'Director de carrera'), ('ingreso', 'Coordinación de ingreso'),
               ('admin', 'Administrador')]


class _UsuarioBaseForm(forms.ModelForm):
    """Datos, rol y carreras asignadas. Un director edita los horarios de todas las materias
    de las carreras que se le asignan (DirectorCarrera)."""

    rol = forms.ChoiceField(label='Rol', choices=ROL_CHOICES, widget=forms.Select(attrs=BS_SELECT))
    carreras = forms.ModelMultipleChoiceField(
        queryset=Carrera.objects.all(),
        required=False,
        label='Carreras asignadas',
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
        help_text='El director puede cargar y modificar los horarios de todas las materias de estas carreras.',
    )

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email']
        widgets = {
            'username':   forms.TextInput(attrs=BS_INPUT),
            'first_name': forms.TextInput(attrs=BS_INPUT),
            'last_name':  forms.TextInput(attrs=BS_INPUT),
            'email':      forms.EmailInput(attrs=BS_INPUT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            grupos = set(self.instance.groups.values_list('name', flat=True))
            if self.instance.is_superuser or 'admin' in grupos:
                self.fields['rol'].initial = 'admin'
            elif 'ingreso' in grupos:
                self.fields['rol'].initial = 'ingreso'
            else:
                self.fields['rol'].initial = 'director'
            self.fields['carreras'].initial = list(
                Carrera.objects.filter(directores__usuario=self.instance).values_list('pk', flat=True)
            )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('rol') == 'director' and not cleaned.get('carreras'):
            self.add_error('carreras', 'Elegí al menos una carrera para el director.')
        return cleaned

    def _guardar_rol_y_carreras(self, user):
        from django.contrib.auth.models import Group
        user.groups.set([Group.objects.get(name=self.cleaned_data['rol'])])
        carreras = list(self.cleaned_data['carreras']) if self.cleaned_data['rol'] == 'director' else []
        DirectorCarrera.objects.filter(usuario=user).exclude(carrera__in=carreras).delete()
        for carrera in carreras:
            DirectorCarrera.objects.get_or_create(usuario=user, carrera=carrera)


class UsuarioCrearForm(_UsuarioBaseForm):
    password1 = forms.CharField(label='Contraseña', widget=forms.PasswordInput(attrs=BS_INPUT))
    password2 = forms.CharField(label='Confirmar contraseña', widget=forms.PasswordInput(attrs=BS_INPUT))

    field_order = ['username', 'first_name', 'last_name', 'email', 'password1', 'password2', 'rol', 'carreras']

    def clean_password2(self):
        p1 = self.cleaned_data.get('password1')
        p2 = self.cleaned_data.get('password2')
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError('Las contraseñas no coinciden.')
        return p2

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password1'])
        if commit:
            user.save()
            self._guardar_rol_y_carreras(user)
        return user


class UsuarioEditarForm(_UsuarioBaseForm):
    password_nueva = forms.CharField(
        label='Nueva contraseña',
        required=False,
        widget=forms.PasswordInput(attrs=BS_INPUT),
        help_text='Dejá en blanco para no cambiarla.',
    )

    field_order = ['username', 'first_name', 'last_name', 'email', 'password_nueva', 'rol', 'carreras']

    def save(self, commit=True):
        user = super().save(commit=False)
        pwd = self.cleaned_data.get('password_nueva')
        if pwd:
            user.set_password(pwd)
        if commit:
            user.save()
            self._guardar_rol_y_carreras(user)
        return user


class CambiarPasswordForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update(BS_INPUT)
        self.fields['old_password'].widget.attrs.pop('autofocus', None)


class HorarioFiltroForm(forms.Form):
    """Filtro de carreras/año/cuatrimestre para el listado de materias del panel."""
    carrera = forms.ModelChoiceField(
        queryset=Carrera.objects.all(),
        required=False,
        empty_label='— Seleccionar carrera —',
        widget=forms.Select(attrs=BS_SELECT),
    )
    ano = forms.ChoiceField(
        choices=[('', '— Año —')] + Materia.ANO_CHOICES,
        required=False,
        widget=forms.Select(attrs=BS_SELECT),
    )
    cuatrimestre = forms.ChoiceField(
        choices=[('', '— Todos —')] + Materia.CUATRIMESTRE_CHOICES,
        required=False,
        widget=forms.Select(attrs=BS_SELECT),
    )

    incluir_no_dictados = forms.BooleanField(
        required=False,
        label='Incluir años que no se dictan actualmente',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, carreras=None, **kwargs):
        super().__init__(*args, **kwargs)
        if carreras is not None:
            self.fields['carrera'].queryset = carreras
