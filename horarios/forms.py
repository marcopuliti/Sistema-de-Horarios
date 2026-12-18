from django import forms
from django.forms import inlineformset_factory
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from .models import Carrera, Materia, Horario, HorarioBloque, MateriaAsignacion, Aula, DirectorCarrera, PlanEstudio


BS_INPUT = {'class': 'form-control'}
BS_SELECT = {'class': 'form-select'}


class CarreraForm(forms.ModelForm):
    class Meta:
        model = Carrera
        fields = ['nombre', 'codigo', 'duracion_anos']
        widgets = {
            'nombre': forms.TextInput(attrs=BS_INPUT),
            'codigo': forms.TextInput(attrs=BS_INPUT),
            'duracion_anos': forms.Select(attrs=BS_SELECT),
        }


class MateriaForm(forms.ModelForm):
    class Meta:
        model = Materia
        fields = ['plan', 'nombre', 'codigo', 'docente', 'ano', 'cuatrimestre']
        widgets = {
            'plan':         forms.Select(attrs=BS_SELECT),
            'nombre':       forms.TextInput(attrs=BS_INPUT),
            'codigo':       forms.TextInput(attrs=BS_INPUT),
            'docente':      forms.Select(attrs=BS_SELECT),
            'ano':          forms.Select(attrs=BS_SELECT),
            'cuatrimestre': forms.Select(attrs=BS_SELECT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.contrib.auth.models import Group
        try:
            editor_group = Group.objects.get(name='editor')
            qs = User.objects.filter(groups=editor_group).order_by('last_name', 'first_name', 'username')
        except Group.DoesNotExist:
            qs = User.objects.none()
        self.fields['docente'].queryset = qs
        self.fields['docente'].empty_label = '— Sin docente —'
        self.fields['plan'].queryset = PlanEstudio.objects.select_related('carrera').order_by(
            'carrera__nombre', 'codigo', 'pk'
        )
        self.fields['plan'].label_from_instance = lambda p: f'{p.carrera.nombre} · {p.nombre_corto}'


class HorarioForm(forms.ModelForm):
    class Meta:
        model = Horario
        fields = ['primer_dia_actividades']
        widgets = {
            'primer_dia_actividades': forms.DateInput(attrs={**BS_INPUT, 'type': 'date'}, format='%Y-%m-%d'),
        }


class AulaForm(forms.ModelForm):
    class Meta:
        model = Aula
        fields = ['ubicacion', 'planta', 'nombre']
        widgets = {
            'ubicacion': forms.Select(attrs=BS_SELECT),
            'planta':    forms.Select(attrs=BS_SELECT),
            'nombre':    forms.TextInput(attrs=BS_INPUT),
        }


class HorarioBloqueForm(forms.ModelForm):
    class Meta:
        model = HorarioBloque
        fields = ['dia_semana', 'hora_inicio', 'hora_fin', 'aula']
        widgets = {
            'dia_semana':  forms.Select(attrs=BS_SELECT),
            'hora_inicio': forms.TimeInput(attrs={**BS_INPUT, 'type': 'time'}),
            'hora_fin':    forms.TimeInput(attrs={**BS_INPUT, 'type': 'time'}),
            'aula':        forms.Select(attrs=BS_SELECT),
        }


HorarioBloqueFormSet = inlineformset_factory(
    Horario,
    HorarioBloque,
    form=HorarioBloqueForm,
    extra=1,
    can_delete=True,
    min_num=1,
    validate_min=True,
)


class MateriaAsignacionForm(forms.ModelForm):
    class Meta:
        model = MateriaAsignacion
        fields = ['usuario', 'materia']
        widgets = {
            'usuario': forms.Select(attrs=BS_SELECT),
            'materia': forms.Select(attrs=BS_SELECT),
        }

    def __init__(self, *args, manager=None, **kwargs):
        super().__init__(*args, **kwargs)
        if manager is not None and not manager.is_superuser:
            from django.contrib.auth.models import Group
            try:
                admin_group = Group.objects.get(name='admin')
                if not manager.groups.filter(pk=admin_group.pk).exists():
                    # Es manager: solo muestra sus usuarios
                    self.fields['usuario'].queryset = User.objects.filter(
                        perfil_editor__creado_por=manager
                    ).order_by('username')
            except Group.DoesNotExist:
                pass


ROL_CHOICES_ADMIN   = [('editor', 'Editor'), ('director', 'Director de carrera'), ('manager', 'Manager')]
ROL_CHOICES_MANAGER = [('editor', 'Editor')]


class _CarrerasDirigidasMixin:
    """Agrega 'Carreras que dirige' (solo cuando crea/edita un admin) y lo sincroniza
    con DirectorCarrera al guardar."""

    def _configurar_carreras(self, creator_is_admin):
        if not creator_is_admin:
            return
        self.fields['carreras_dirigidas'] = forms.ModelMultipleChoiceField(
            queryset=Carrera.objects.all(),
            required=False,
            label='Carreras que dirige',
            widget=forms.SelectMultiple(attrs={**BS_SELECT, 'size': 8}),
            help_text='Solo para directores de carrera. Ctrl+clic para elegir más de una.',
        )
        if self.instance and self.instance.pk:
            self.fields['carreras_dirigidas'].initial = list(
                Carrera.objects.filter(directores__usuario=self.instance).values_list('pk', flat=True)
            )

    def clean(self):
        cleaned = super().clean()
        if (
            'carreras_dirigidas' in self.fields
            and cleaned.get('rol') == 'director'
            and not cleaned.get('carreras_dirigidas')
        ):
            self.add_error('carreras_dirigidas', 'Elegí al menos una carrera para el director.')
        return cleaned

    def _guardar_carreras(self, user):
        if self.cleaned_data.get('rol') != 'director':
            DirectorCarrera.objects.filter(usuario=user).delete()
            return
        if 'carreras_dirigidas' not in self.fields:
            return
        carreras = list(self.cleaned_data['carreras_dirigidas'])
        DirectorCarrera.objects.filter(usuario=user).exclude(carrera__in=carreras).delete()
        for carrera in carreras:
            DirectorCarrera.objects.get_or_create(usuario=user, carrera=carrera)


class UsuarioCrearForm(_CarrerasDirigidasMixin, forms.ModelForm):
    password1 = forms.CharField(
        label='Contraseña',
        widget=forms.PasswordInput(attrs=BS_INPUT),
    )
    password2 = forms.CharField(
        label='Confirmar contraseña',
        widget=forms.PasswordInput(attrs=BS_INPUT),
    )
    rol = forms.ChoiceField(
        label='Rol',
        choices=ROL_CHOICES_ADMIN,
        widget=forms.Select(attrs=BS_SELECT),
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

    def __init__(self, *args, creator_is_admin=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not creator_is_admin:
            self.fields['rol'].choices = ROL_CHOICES_MANAGER
            self.fields['rol'].initial = 'editor'
        self._configurar_carreras(creator_is_admin)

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
            from django.contrib.auth.models import Group
            user.groups.add(Group.objects.get(name=self.cleaned_data['rol']))
            self._guardar_carreras(user)
        return user


class UsuarioEditarForm(_CarrerasDirigidasMixin, forms.ModelForm):
    password_nueva = forms.CharField(
        label='Nueva contraseña',
        required=False,
        widget=forms.PasswordInput(attrs=BS_INPUT),
        help_text='Dejá en blanco para no cambiarla.',
    )
    rol = forms.ChoiceField(
        label='Rol',
        choices=ROL_CHOICES_ADMIN,
        widget=forms.Select(attrs=BS_SELECT),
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

    def __init__(self, *args, creator_is_admin=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not creator_is_admin:
            self.fields['rol'].choices = ROL_CHOICES_MANAGER
        # Pre-seleccionar el rol actual del usuario
        if self.instance and self.instance.pk:
            grupos = list(self.instance.groups.values_list('name', flat=True))
            if 'manager' in grupos:
                self.fields['rol'].initial = 'manager'
            elif 'director' in grupos:
                self.fields['rol'].initial = 'director'
            else:
                self.fields['rol'].initial = 'editor'
        self._configurar_carreras(creator_is_admin)

    def save(self, commit=True):
        user = super().save(commit=False)
        pwd = self.cleaned_data.get('password_nueva')
        if pwd:
            user.set_password(pwd)
        if commit:
            user.save()
            from django.contrib.auth.models import Group
            user.groups.set([Group.objects.get(name=self.cleaned_data['rol'])])
            self._guardar_carreras(user)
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
