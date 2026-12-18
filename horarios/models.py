from functools import reduce
from operator import or_

from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError

ANOS_POSIBLES = range(1, 6)


def q_materias_en_dictado(prefijo=''):
    """Q que deja solo las materias cuyo año se está dictando en su plan.
    `prefijo` es la ruta hasta la materia, p. ej. 'materia__' desde Horario."""
    return reduce(or_, [
        models.Q(**{f'{prefijo}ano': ano, f'{prefijo}plan__dicta_ano_{ano}': True})
        for ano in ANOS_POSIBLES
    ])


class Carrera(models.Model):
    """La duración no es de la carrera sino de cada plan de estudios (PlanEstudio.duracion_anos):
    dos planes de la misma carrera pueden durar distinto."""

    nombre = models.CharField(max_length=200, unique=True, verbose_name='Nombre')
    codigo = models.CharField(max_length=20, unique=True, verbose_name='Código')
    plan_por_defecto = models.ForeignKey(
        'PlanEstudio', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name='Plan por defecto',
        help_text='Plan que se muestra en la página pública del plan de estudios.',
    )

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Carrera'
        verbose_name_plural = 'Carreras'

    def __str__(self):
        return f"{self.codigo} – {self.nombre}"

    def clean(self):
        super().clean()
        if self.plan_por_defecto_id and self.plan_por_defecto.carrera_id != self.pk:
            raise ValidationError({'plan_por_defecto': 'El plan por defecto tiene que ser de esta carrera.'})

    def plan_a_mostrar(self):
        """El plan por defecto elegido por el admin; si no hay, el más antiguo."""
        return self.plan_por_defecto or self.planes.order_by('pk').first()

    @property
    def duracion_maxima(self):
        """Años del plan más largo (para las pestañas del calendario y las hojas del Excel)."""
        return max((p.duracion_anos for p in self.planes.all()), default=0)

    @property
    def duracion_texto(self):
        """'3 años', o '2 a 3 años' si sus planes duran distinto."""
        duraciones = sorted({p.duracion_anos for p in self.planes.all()})
        if not duraciones:
            return ''
        if len(duraciones) == 1:
            n = duraciones[0]
            return f'{n} año' if n == 1 else f'{n} años'
        return f'{duraciones[0]} a {duraciones[-1]} años'


class PlanEstudio(models.Model):
    """Plan de estudios de una carrera. Una carrera puede tener varios planes;
    las materias pertenecen a un plan."""

    carrera = models.ForeignKey(
        Carrera, on_delete=models.CASCADE, related_name='planes', verbose_name='Carrera'
    )
    codigo = models.CharField(
        max_length=30, blank=True, verbose_name='Código del plan',
        help_text='Puede quedar vacío por ahora. No se puede repetir dentro de la misma carrera.',
    )
    DURACION_CHOICES = [(1, '1 año')] + [(n, f'{n} años') for n in range(2, 6)]
    duracion_anos = models.PositiveSmallIntegerField(
        choices=DURACION_CHOICES, default=5, verbose_name='Duración',
        help_text='Cantidad de años del plan.',
    )
    # Años que se están dictando actualmente con este plan. Dos planes de la misma
    # carrera pueden dictar el mismo año.
    dicta_ano_1 = models.BooleanField(default=True, verbose_name='Dicta 1° año')
    dicta_ano_2 = models.BooleanField(default=True, verbose_name='Dicta 2° año')
    dicta_ano_3 = models.BooleanField(default=True, verbose_name='Dicta 3° año')
    dicta_ano_4 = models.BooleanField(default=True, verbose_name='Dicta 4° año')
    dicta_ano_5 = models.BooleanField(default=True, verbose_name='Dicta 5° año')

    class Meta:
        ordering = ['carrera__nombre', 'codigo', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['carrera', 'codigo'],
                condition=~models.Q(codigo=''),
                name='plan_codigo_unico_por_carrera',
            ),
        ]
        verbose_name = 'Plan de estudios'
        verbose_name_plural = 'Planes de estudios'

    def __str__(self):
        return f"{self.carrera.codigo} – {self.nombre_corto}"

    @property
    def nombre_corto(self):
        return f"Plan {self.codigo}" if self.codigo else f"Plan sin código (#{self.pk})"

    @property
    def es_por_defecto(self):
        return self.carrera.plan_por_defecto_id == self.pk

    def dicta(self, ano):
        return bool(getattr(self, f'dicta_ano_{ano}', False))

    @property
    def anos_dictados(self):
        """Años en dictado, limitados a la duración del plan."""
        return [a for a in range(1, self.duracion_anos + 1) if self.dicta(a)]


class Materia(models.Model):
    ANO_CHOICES = [(i, f'{i}° Año') for i in range(1, 6)]
    CUATRIMESTRE_CHOICES = [(1, '1° Cuatrimestre'), (2, '2° Cuatrimestre'), (3, 'Anual')]

    plan = models.ForeignKey(
        PlanEstudio, on_delete=models.CASCADE, related_name='materias', verbose_name='Plan de estudios'
    )
    nombre = models.CharField(max_length=200, verbose_name='Nombre')
    codigo = models.CharField(max_length=30, blank=True, verbose_name='Código')
    # Docente responsable: texto libre (los docentes no son usuarios del sistema). Lo carga el
    # director junto con el horario y se muestra en los calendarios.
    docente_nombre = models.CharField(max_length=150, blank=True, verbose_name='Docente responsable')
    docente_email = models.EmailField(blank=True, verbose_name='Email de contacto del docente')
    ano = models.PositiveSmallIntegerField(choices=ANO_CHOICES, verbose_name='Año')
    cuatrimestre = models.PositiveSmallIntegerField(
        choices=CUATRIMESTRE_CHOICES, verbose_name='Cuatrimestre'
    )

    class Meta:
        ordering = ['ano', 'cuatrimestre', 'nombre']
        verbose_name = 'Materia'
        verbose_name_plural = 'Materias'

    def __str__(self):
        cuat = 'anual' if self.cuatrimestre == 3 else f'{self.cuatrimestre}° cuat.'
        return f"{self.nombre} ({self.carrera.codigo} · {self.plan.nombre_corto} – {self.ano}° año, {cuat})"

    # La carrera se deriva del plan. Para consultas usar plan__carrera;
    # para no hacer una consulta por materia, select_related('plan__carrera').
    @property
    def carrera(self):
        return self.plan.carrera

    @property
    def carrera_id(self):
        return self.plan.carrera_id

    @property
    def en_dictado(self):
        """¿Se está dictando el año de esta materia en su plan?"""
        return self.plan.dicta(self.ano)


class Aula(models.Model):
    """Edificio y planta son texto libre: los usuarios pueden proponer edificios, plantas
    y aulas nuevas desde el formulario de horarios. Las aulas propuestas por alguien que
    no es admin quedan pendientes (aprobada=False) hasta que un admin las acepta o las
    vincula con un aula existente; mientras tanto los horarios las muestran igual."""

    ubicacion = models.CharField(max_length=100, verbose_name='Edificio')
    planta    = models.CharField(max_length=50, blank=True, verbose_name='Planta')
    nombre    = models.CharField(max_length=100, verbose_name='Número / Nombre')
    aprobada  = models.BooleanField(default=True, verbose_name='Aprobada')
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='aulas_propuestas', verbose_name='Propuesta por',
    )
    creada_el = models.DateTimeField(null=True, blank=True, verbose_name='Propuesta el')

    class Meta:
        ordering      = ['ubicacion', 'planta', 'nombre']
        unique_together = [('ubicacion', 'planta', 'nombre')]
        verbose_name        = 'Aula'
        verbose_name_plural = 'Aulas'

    def __str__(self):
        partes = [self.ubicacion]
        if self.planta:
            partes.append(self.planta)
        partes.append(self.nombre)
        return ' – '.join(partes)

    @property
    def lugar(self):
        """Edificio y planta, para mostrar debajo del nombre del aula: 'Bloque I · Planta baja'."""
        return ' · '.join(p for p in (self.ubicacion, self.planta) if p)

    @classmethod
    def buscar_o_proponer(cls, edificio, planta, nombre, usuario=None):
        """Devuelve el aula que coincide (sin importar mayúsculas ni acentos) o crea una nueva.
        Edificio y planta se escriben como ya existen si coinciden con alguno.
        Si la crea alguien que no es admin, queda pendiente de aprobación."""
        from django.utils import timezone
        from .decorators import is_admin
        from .utils import limpiar, normalizar

        edificio, planta, nombre = limpiar(edificio), limpiar(planta), limpiar(nombre)
        existentes = list(cls.objects.all())
        edificio = next((a.ubicacion for a in existentes if normalizar(a.ubicacion) == normalizar(edificio)), edificio)
        planta = next((a.planta for a in existentes
                       if a.ubicacion == edificio and normalizar(a.planta) == normalizar(planta)), planta)
        for a in existentes:
            if a.ubicacion == edificio and a.planta == planta and normalizar(a.nombre) == normalizar(nombre):
                return a
        aprobada = usuario is None or is_admin(usuario)
        return cls.objects.create(
            ubicacion=edificio, planta=planta, nombre=nombre, aprobada=aprobada,
            creada_por=usuario, creada_el=timezone.now(),
        )


class Horario(models.Model):
    """Un único horario por materia, con múltiples bloques de día/hora."""

    materia = models.OneToOneField(
        Materia, on_delete=models.CASCADE, related_name='horario', verbose_name='Materia'
    )
    primer_dia_actividades = models.DateField(verbose_name='Primer día de actividades')

    class Meta:
        verbose_name = 'Horario'
        verbose_name_plural = 'Horarios'

    def __str__(self):
        return f"Horario de {self.materia.nombre}"


class HorarioBloque(models.Model):
    """Un bloque día+hora dentro de un horario."""

    DIA_CHOICES = [
        ('lunes', 'Lunes'),
        ('martes', 'Martes'),
        ('miercoles', 'Miércoles'),
        ('jueves', 'Jueves'),
        ('viernes', 'Viernes'),
        ('sabado', 'Sábado'),
    ]

    horario = models.ForeignKey(
        Horario, on_delete=models.CASCADE, related_name='bloques', verbose_name='Horario'
    )
    dia_semana  = models.CharField(max_length=10, choices=DIA_CHOICES, verbose_name='Día')
    hora_inicio = models.TimeField(verbose_name='Hora inicio')
    hora_fin    = models.TimeField(verbose_name='Hora fin')
    aula        = models.ForeignKey(
        Aula, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='bloques', verbose_name='Aula'
    )

    class Meta:
        ordering = ['dia_semana', 'hora_inicio']
        verbose_name = 'Bloque horario'
        verbose_name_plural = 'Bloques horarios'

    def __str__(self):
        return f"{self.get_dia_semana_display()} {self.hora_inicio:%H:%M}–{self.hora_fin:%H:%M}"


class DirectorCarrera(models.Model):
    """Un director de carrera puede editar los horarios de todas las materias de su carrera."""
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='direcciones',
        verbose_name='Usuario',
    )
    carrera = models.ForeignKey(
        Carrera,
        on_delete=models.CASCADE,
        related_name='directores',
        verbose_name='Carrera',
    )

    class Meta:
        unique_together = [('usuario', 'carrera')]
        verbose_name = 'Director de carrera'
        verbose_name_plural = 'Directores de carrera'

    def __str__(self):
        return f"{self.usuario.username} → {self.carrera.nombre}"


class PlanTransicion(models.Model):
    """Qué años de cada plan de una carrera se dictan cada año calendario mientras
    conviven un plan viejo y uno nuevo. La fila del año en curso se copia sola a los
    años en dictado de cada plan (ver horarios/transicion.py)."""

    carrera = models.OneToOneField(
        Carrera, on_delete=models.CASCADE, related_name='plan_transicion', verbose_name='Carrera'
    )
    anio_aplicado = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Último año aplicado',
        help_text='Año calendario cuya fila se copió por última vez a los planes.',
    )
    actualizado_el = models.DateTimeField(auto_now=True, verbose_name='Actualizado el')

    class Meta:
        verbose_name = 'Plan de transición'
        verbose_name_plural = 'Planes de transición'

    def __str__(self):
        return f"Plan de transición de {self.carrera.nombre}"


class TransicionDictado(models.Model):
    """Una celda de la tabla: en el año calendario `anio`, qué años de `plan` se dictan."""

    transicion = models.ForeignKey(
        PlanTransicion, on_delete=models.CASCADE, related_name='celdas', verbose_name='Plan de transición'
    )
    anio = models.PositiveSmallIntegerField(verbose_name='Año calendario')
    plan = models.ForeignKey(
        PlanEstudio, on_delete=models.CASCADE, related_name='celdas_transicion', verbose_name='Plan de estudios'
    )
    dicta_ano_1 = models.BooleanField(default=False, verbose_name='1° año')
    dicta_ano_2 = models.BooleanField(default=False, verbose_name='2° año')
    dicta_ano_3 = models.BooleanField(default=False, verbose_name='3° año')
    dicta_ano_4 = models.BooleanField(default=False, verbose_name='4° año')
    dicta_ano_5 = models.BooleanField(default=False, verbose_name='5° año')

    class Meta:
        ordering = ['anio', 'plan__codigo', 'plan_id']
        unique_together = [('transicion', 'anio', 'plan')]
        verbose_name = 'Año de un plan de transición'
        verbose_name_plural = 'Años de planes de transición'

    def __str__(self):
        anos = ', '.join(f'{a}°' for a in self.anos) or 'ninguno'
        return f"{self.anio} · {self.plan.nombre_corto}: {anos}"

    @property
    def anos(self):
        return [a for a in ANOS_POSIBLES if getattr(self, f'dicta_ano_{a}')]


class BloqueIngreso(models.Model):
    """Horarios del ingreso de cada carrera: el curso de Matemática (varios bloques, lo carga
    Coordinación de ingreso) y el taller disciplinar (un único bloque, lo carga el director)."""

    MATEMATICA = 'matematica'
    TALLER = 'taller'
    TIPO_CHOICES = [
        (MATEMATICA, 'Curso de ingreso en Matemática'),
        (TALLER, 'Taller disciplinar'),
    ]

    carrera = models.ForeignKey(
        Carrera, on_delete=models.CASCADE, related_name='bloques_ingreso', verbose_name='Carrera'
    )
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES, verbose_name='Tipo')
    dia_semana  = models.CharField(max_length=10, choices=HorarioBloque.DIA_CHOICES, verbose_name='Día')
    hora_inicio = models.TimeField(verbose_name='Hora inicio')
    hora_fin    = models.TimeField(verbose_name='Hora fin')
    aula        = models.ForeignKey(
        Aula, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='bloques_ingreso', verbose_name='Aula'
    )

    class Meta:
        ordering = ['carrera__nombre', 'tipo', 'dia_semana', 'hora_inicio']
        constraints = [
            models.UniqueConstraint(fields=['carrera'], condition=models.Q(tipo='taller'),
                                    name='un_taller_disciplinar_por_carrera'),
        ]
        verbose_name = 'Bloque de ingreso'
        verbose_name_plural = 'Bloques de ingreso'

    def __str__(self):
        return (f"{self.carrera.codigo} · {self.get_tipo_display()} · "
                f"{self.get_dia_semana_display()} {self.hora_inicio:%H:%M}–{self.hora_fin:%H:%M}")


class ConsultaIngreso(models.Model):
    """Clase de consulta del ingreso. Es común a todas las carreras (se muestra en el horario de
    ingreso de cada una) y se dicta en varias aulas a la vez. La carga Coordinación de ingreso."""

    dia_semana  = models.CharField(max_length=10, choices=HorarioBloque.DIA_CHOICES, verbose_name='Día')
    hora_inicio = models.TimeField(verbose_name='Hora inicio')
    hora_fin    = models.TimeField(verbose_name='Hora fin')
    aulas       = models.ManyToManyField(Aula, blank=True, related_name='consultas_ingreso', verbose_name='Aulas')

    class Meta:
        ordering = ['dia_semana', 'hora_inicio']
        verbose_name = 'Clase de consulta de ingreso'
        verbose_name_plural = 'Clases de consulta de ingreso'

    def __str__(self):
        return f"Consulta · {self.get_dia_semana_display()} {self.hora_inicio:%H:%M}–{self.hora_fin:%H:%M}"
