import datetime
import io
import zipfile

import os
import tempfile

import openpyxl
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .models import Aula, Carrera, DirectorCarrera, Horario, HorarioBloque, Materia, PlanEstudio


def _plan(carrera, duracion=5):
    """Plan sin código de la carrera (lo crea si no existe)."""
    return PlanEstudio.objects.get_or_create(carrera=carrera, codigo='', defaults={'duracion_anos': duracion})[0]


class ExportHorariosCarreraTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Carrera de Prueba', codigo='TEST1')
        self.otra = Carrera.objects.create(nombre='Otra Carrera', codigo='TEST2')
        aula = Aula.objects.create(ubicacion='Bloque I', planta='Planta baja', nombre='10')

        _plan(self.carrera, duracion=3)
        _plan(self.otra, duracion=4)
        m1 = Materia.objects.create(plan=_plan(self.carrera), nombre='Álgebra', codigo='A1', ano=1, cuatrimestre=1)
        h1 = Horario.objects.create(materia=m1, primer_dia_actividades=datetime.date(2026, 3, 9))
        HorarioBloque.objects.create(horario=h1, dia_semana='miercoles',
                                     hora_inicio=datetime.time(10), hora_fin=datetime.time(12), aula=aula)
        HorarioBloque.objects.create(horario=h1, dia_semana='lunes',
                                     hora_inicio=datetime.time(8), hora_fin=datetime.time(10))

        m3 = Materia.objects.create(plan=_plan(self.carrera), nombre='Física Anual', ano=3, cuatrimestre=3)
        h3 = Horario.objects.create(materia=m3, primer_dia_actividades=datetime.date(2026, 3, 16))
        HorarioBloque.objects.create(horario=h3, dia_semana='viernes',
                                     hora_inicio=datetime.time(14), hora_fin=datetime.time(16))

        # Materia sin horario: no debe aparecer
        Materia.objects.create(plan=_plan(self.carrera), nombre='Sin Horario', ano=2, cuatrimestre=2)

        self.admin = User.objects.create_user('admin1', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))
        self.director = User.objects.create_user('director1x', password='x')
        self.director.groups.add(Group.objects.get(name='director'))

    def _get(self, user, url):
        self.client.force_login(user)
        return self.client.get(url)

    def test_excel_carrera_una_hoja_por_ano(self):
        resp = self._get(self.admin, reverse('reporte_horarios_carrera_excel', args=[self.carrera.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn('horarios_TEST1_carrera-de-prueba.xlsx', resp['Content-Disposition'])

        wb = openpyxl.load_workbook(io.BytesIO(resp.content))
        self.assertEqual(wb.sheetnames, ['1° Año', '2° Año', '3° Año'])

        filas = list(wb['1° Año'].iter_rows(min_row=2, values_only=True))
        # Ordenadas por día: lunes antes que miércoles
        self.assertEqual([f[4] for f in filas], ['Lunes', 'Miércoles'])
        self.assertEqual(filas[1][1], 'Álgebra')
        self.assertEqual(filas[1][7], 'Bloque I – Planta baja – 10')
        self.assertEqual(filas[0][7], '—')

        self.assertEqual(wb['2° Año']['A2'].value, 'Sin horarios cargados para este año.')
        self.assertEqual(wb['3° Año']['A2'].value, 'Anual')

    def test_zip_un_excel_por_carrera(self):
        resp = self._get(self.admin, reverse('reporte_horarios_todas_zip'))
        self.assertEqual(resp.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            nombres = zf.namelist()
            self.assertEqual(len(nombres), Carrera.objects.count())
            self.assertIn('horarios_TEST2_otra-carrera.xlsx', nombres)
            wb = openpyxl.load_workbook(io.BytesIO(zf.read('horarios_TEST2_otra-carrera.xlsx')))
            self.assertEqual(len(wb.sheetnames), 4)

    def test_botones_en_panel(self):
        url_excel = reverse('reporte_horarios_carrera_excel', args=[self.carrera.pk])
        url_zip = reverse('reporte_horarios_todas_zip')
        for pagina in ('reporte_index', 'carrera_list_panel'):
            resp = self._get(self.admin, reverse(pagina))
            self.assertContains(resp, url_excel)
            self.assertContains(resp, url_zip)
        # Los reportes son solo del admin
        self.assertEqual(self._get(self.director, reverse('reporte_index')).status_code, 403)

    def test_solo_admin(self):
        for url in (reverse('reporte_horarios_todas_zip'),
                    reverse('reporte_horarios_carrera_excel', args=[self.carrera.pk])):
            self.assertEqual(self._get(self.director, url).status_code, 403)


class CambioPasswordObligatorioTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('doc@example.com', email='doc@example.com',
                                             password='doc@example.com')
        self.user.groups.add(Group.objects.get(name='director'))

    def test_con_password_inicial_obliga_a_cambiarla(self):
        self.client.post(reverse('login'), {'username': 'doc@example.com', 'password': 'doc@example.com'})
        resp = self.client.get(reverse('panel_dashboard'))
        self.assertRedirects(resp, reverse('password_change'))
        self.assertContains(self.client.get(reverse('password_change')), 'contraseña inicial')

        # No acepta una nueva contraseña parecida al email
        resp = self.client.post(reverse('password_change'), {
            'old_password': 'doc@example.com',
            'new_password1': 'doc@example.com', 'new_password2': 'doc@example.com',
        })
        self.assertEqual(resp.status_code, 200)

        resp = self.client.post(reverse('password_change'), {
            'old_password': 'doc@example.com',
            'new_password1': 'Horarios-2026-Seguro', 'new_password2': 'Horarios-2026-Seguro',
        })
        self.assertRedirects(resp, reverse('panel_dashboard'))
        self.assertEqual(self.client.get(reverse('panel_dashboard')).status_code, 200)

    def test_con_password_propia_no_redirige(self):
        self.user.set_password('OtraClave-Distinta-99')
        self.user.save()
        self.client.post(reverse('login'), {'username': 'doc@example.com', 'password': 'OtraClave-Distinta-99'})
        self.assertEqual(self.client.get(reverse('panel_dashboard')).status_code, 200)


class DirectorCarreraTests(TestCase):
    def setUp(self):
        from .models import DirectorCarrera
        self.propia = Carrera.objects.create(nombre='Carrera Propia', codigo='DIR01')
        self.ajena = Carrera.objects.create(nombre='Carrera Ajena', codigo='DIR02')
        self.mat_propia = Materia.objects.create(plan=_plan(self.propia), nombre='Análisis I', ano=1, cuatrimestre=1)
        self.mat_ajena = Materia.objects.create(plan=_plan(self.ajena), nombre='Geología I', ano=1, cuatrimestre=1)

        self.director = User.objects.create_user('director1', password='Clave-Director-123')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.propia)

        self.admin = User.objects.create_user('admin2', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))

    def _post_horario(self, materia):
        return self.client.post(reverse('horario_editar', args=[materia.pk]), {
            'primer_dia_actividades': '2026-03-09',
            'bloques-TOTAL_FORMS': '1', 'bloques-INITIAL_FORMS': '0',
            'bloques-MIN_NUM_FORMS': '1', 'bloques-MAX_NUM_FORMS': '1000',
            'bloques-0-dia_semana': 'lunes',
            'bloques-0-hora_inicio': '08:00', 'bloques-0-hora_fin': '10:00',
            'bloques-0-aula': '',
        })

    def test_edita_horarios_de_su_carrera_sin_asignaciones(self):
        self.client.force_login(self.director)
        self.assertEqual(self.client.get(reverse('horario_editar', args=[self.mat_propia.pk])).status_code, 200)
        resp = self._post_horario(self.mat_propia)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(Horario.objects.filter(materia=self.mat_propia).exists())
        resp = self.client.post(reverse('horario_eliminar', args=[self.mat_propia.pk]))
        self.assertFalse(Horario.objects.filter(materia=self.mat_propia).exists())

    def test_no_edita_otras_carreras(self):
        self.client.force_login(self.director)
        self.assertEqual(self.client.get(reverse('horario_editar', args=[self.mat_ajena.pk])).status_code, 403)
        self.assertEqual(self._post_horario(self.mat_ajena).status_code, 403)
        self.assertFalse(Horario.objects.filter(materia=self.mat_ajena).exists())

    def test_lista_y_dashboard(self):
        self.client.force_login(self.director)
        # Con una sola carrera, la lista la preselecciona
        resp = self.client.get(reverse('horario_materia_list'))
        self.assertContains(resp, 'Análisis I')
        self.assertNotContains(resp, 'Carrera Ajena')
        # Pedir la carrera ajena a mano no muestra nada
        resp = self.client.get(reverse('horario_materia_list'), {'carrera': self.ajena.pk})
        self.assertNotContains(resp, 'Geología I')

        resp = self.client.get(reverse('panel_dashboard'))
        self.assertContains(resp, 'Carrera Propia')
        self.assertContains(resp, 'Gestionar horarios')

    def test_admin_crea_y_edita_director(self):
        from .models import DirectorCarrera
        self.client.force_login(self.admin)
        datos = {
            'username': 'nueva.directora', 'first_name': 'Ana', 'last_name': 'Ruiz', 'email': 'ana@example.com',
            'password1': 'Clave-Segura-2026', 'password2': 'Clave-Segura-2026', 'rol': 'director',
        }
        # Sin carreras no se puede
        resp = self.client.post(reverse('usuario_create'), datos)
        self.assertContains(resp, 'Elegí al menos una carrera')
        self.assertFalse(User.objects.filter(username='nueva.directora').exists())

        resp = self.client.post(reverse('usuario_create'), {**datos, 'carreras': [self.propia.pk, self.ajena.pk]})
        self.assertRedirects(resp, reverse('usuario_list'))
        ana = User.objects.get(username='nueva.directora')
        self.assertTrue(ana.groups.filter(name='director').exists())
        self.assertEqual(DirectorCarrera.objects.filter(usuario=ana).count(), 2)
        self.assertContains(self.client.get(reverse('usuario_list')), 'DIR02')

        # Al editarla, el formulario muestra sus carreras marcadas
        resp = self.client.get(reverse('usuario_edit', args=[ana.pk]))
        self.assertEqual(set(resp.context['form']['carreras'].value()), {self.propia.pk, self.ajena.pk})

        # Quitarle una carrera
        resp = self.client.post(reverse('usuario_edit', args=[ana.pk]), {
            'username': 'nueva.directora', 'first_name': 'Ana', 'last_name': 'Ruiz',
            'email': 'ana@example.com', 'rol': 'director', 'carreras': [self.ajena.pk],
        })
        self.assertRedirects(resp, reverse('usuario_list'))
        self.assertEqual(list(DirectorCarrera.objects.filter(usuario=ana).values_list('carrera', flat=True)),
                         [self.ajena.pk])

        # Al pasarla a administradora pierde las carreras
        resp = self.client.post(reverse('usuario_edit', args=[ana.pk]), {
            'username': 'nueva.directora', 'first_name': 'Ana', 'last_name': 'Ruiz',
            'email': 'ana@example.com', 'rol': 'admin',
        })
        self.assertRedirects(resp, reverse('usuario_list'))
        self.assertFalse(DirectorCarrera.objects.filter(usuario=ana).exists())
        self.assertEqual(list(ana.groups.values_list('name', flat=True)), ['admin'])

    def test_director_no_gestiona_usuarios(self):
        self.client.force_login(self.director)
        for url in (reverse('usuario_list'), reverse('usuario_create'),
                    reverse('usuario_edit', args=[self.admin.pk]), reverse('usuario_delete', args=[self.admin.pk])):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_asignaciones_por_materia_ya_no_existen(self):
        from django.urls import NoReverseMatch
        for nombre in ('asignacion_list', 'asignacion_create'):
            with self.assertRaises(NoReverseMatch):
                reverse(nombre)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('panel_dashboard'))
        self.assertNotContains(resp, 'Asignaciones')
        resp = self.client.get(reverse('usuario_create'))
        self.assertContains(resp, 'Carreras asignadas')
        self.assertNotContains(resp, 'name="materias"')
        # No se puede borrar el propio usuario
        self.client.get(reverse('usuario_delete', args=[self.admin.pk]))
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())


class DjangoAdminTests(TestCase):
    """Todas las pantallas de /admin/ cargan, buscan y filtran sin errores."""

    def setUp(self):
        from .models import DirectorCarrera
        self.su = User.objects.create_superuser('root', 'root@example.com', 'x')
        self.carrera = Carrera.objects.create(nombre='Carrera Admin', codigo='ADM01')
        self.docente = User.objects.create_user('doc.admin', first_name='Laura', last_name='Gómez', password='x')
        self.docente.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.docente, carrera=self.carrera)
        self.materia = Materia.objects.create(plan=_plan(self.carrera), nombre='Topología', ano=2,
                                              cuatrimestre=1, docente_nombre='Laura Gómez')
        aula = Aula.objects.create(ubicacion='Bloque II', planta='1° Piso', nombre='22')
        self.horario = Horario.objects.create(materia=self.materia, primer_dia_actividades=datetime.date(2026, 3, 9))
        HorarioBloque.objects.create(horario=self.horario, dia_semana='martes',
                                     hora_inicio=datetime.time(9), hora_fin=datetime.time(11), aula=aula)
        self.client.force_login(self.su)

    def test_listados_y_busquedas(self):
        modelos = ['auth_user', 'horarios_carrera', 'horarios_materia', 'horarios_aula', 'horarios_horario',
                   'horarios_directorcarrera', 'horarios_planestudio']
        for m in modelos:
            url = reverse(f'admin:{m}_changelist')
            self.assertEqual(self.client.get(url).status_code, 200, url)
            self.assertEqual(self.client.get(url, {'q': 'Gómez'}).status_code, 200, f'{url}?q=')

        self.assertContains(self.client.get(reverse('admin:horarios_carrera_changelist')), 'Laura Gómez')
        self.assertContains(self.client.get(reverse('admin:auth_user_changelist')), 'director')
        resp = self.client.get(reverse('admin:horarios_materia_changelist'), {'tiene_horario': 'no'})
        self.assertNotContains(resp, 'Topología')

    def test_fichas(self):
        urls = [
            reverse('admin:auth_user_change', args=[self.docente.pk]),
            reverse('admin:auth_user_add'),
            reverse('admin:horarios_carrera_change', args=[self.carrera.pk]),
            reverse('admin:horarios_materia_change', args=[self.materia.pk]),
            reverse('admin:horarios_horario_change', args=[self.horario.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        resp = self.client.get(reverse('admin:auth_user_change', args=[self.docente.pk]))
        self.assertContains(resp, 'Carreras que dirige')


class ImportarDirectoresTests(TestCase):
    def setUp(self):
        from .models import DirectorCarrera
        self.DirectorCarrera = DirectorCarrera
        self.comp = Carrera.objects.create(nombre='Ingeniería en Pruebas', codigo='PRB01')
        self.web = Carrera.objects.create(nombre='Tecnicatura en Pruebas', codigo='PRB02')
        self.tmp = tempfile.mkdtemp()

    def _csv(self, texto):
        ruta = os.path.join(self.tmp, 'directores.csv')
        with open(ruta, 'w', encoding='utf-8') as f:
            f.write(texto)
        return ruta

    def _importar(self, ruta, *args):
        out = io.StringIO()
        call_command('importar_directores', ruta, *args, stdout=out)
        return out.getvalue()

    def test_formato_listado_con_titulos(self):
        ruta = self._csv(
            'Carrera\tNombre\tEmail\n'
            'PRB01\tMg. Ing. Roberto KIESSLING DURAN\tRKiessling@Example.com\n'
            'tecnicatura en pruebas\tDra. María Elizabeth Medici\tmaria@example.com\n'
            'Carrera Que No Existe\tLic. Otro\totro@example.com\n'
        )
        salida = self._importar(ruta)

        roberto = User.objects.get(username='rkiessling@example.com')
        self.assertEqual((roberto.first_name, roberto.last_name), ('Roberto', 'Kiessling Duran'))
        self.assertTrue(roberto.check_password('rkiessling@example.com'))
        self.assertTrue(roberto.groups.filter(name='director').exists())
        self.assertTrue(self.DirectorCarrera.objects.filter(usuario=roberto, carrera=self.comp).exists())

        maria = User.objects.get(username='maria@example.com')
        self.assertEqual(maria.first_name, 'María Elizabeth Medici')  # sin pista de apellido: todo al nombre
        self.assertTrue(self.DirectorCarrera.objects.filter(usuario=maria, carrera=self.web).exists())

        self.assertIn('no encontré la carrera "Carrera Que No Existe"', salida)
        self.assertFalse(User.objects.filter(username='otro@example.com').exists())

        # Puede entrar y editar horarios de su carrera (tras el cambio de contraseña obligatorio)
        materia = Materia.objects.create(plan=_plan(self.comp), nombre='Circuitos', ano=1, cuatrimestre=1)
        self.client.post(reverse('login'), {'username': 'rkiessling@example.com',
                                            'password': 'rkiessling@example.com'})
        self.assertRedirects(self.client.get(reverse('panel_dashboard')), reverse('password_change'))
        self.client.post(reverse('password_change'), {
            'old_password': 'rkiessling@example.com',
            'new_password1': 'Direccion-2026-Segura', 'new_password2': 'Direccion-2026-Segura',
        })
        self.assertEqual(self.client.get(reverse('horario_editar', args=[materia.pk])).status_code, 200)

    def test_con_apellido_cuenta_existente_y_dry_run(self):
        existente = User.objects.create_user('nora@example.com', email='nora@example.com', password='Propia-123-xyz')
        ruta = self._csv(
            'Carrera,Título,Nombre,Apellido,Email\n'
            'PRB02,Prof.,Luis Gonzalo,Molina Munafó,luis@example.com\n'
            'PRB01,Dra.,Nora,Reyes,nora@example.com\n'
        )
        salida = self._importar(ruta, '--dry-run')
        self.assertIn('MODO PRUEBA', salida)
        self.assertFalse(User.objects.filter(username='luis@example.com').exists())
        self.assertFalse(self.DirectorCarrera.objects.exists())

        self._importar(ruta)
        luis = User.objects.get(username='luis@example.com')
        self.assertEqual((luis.first_name, luis.last_name), ('Luis Gonzalo', 'Molina Munafó'))
        existente.refresh_from_db()
        self.assertTrue(existente.check_password('Propia-123-xyz'))  # no se toca
        self.assertEqual(set(existente.groups.values_list('name', flat=True)), {'director'})

        # Re-ejecutar no duplica
        self._importar(ruta)
        self.assertEqual(self.DirectorCarrera.objects.count(), 2)


class PlanEstudioTests(TestCase):
    def setUp(self):
        from .models import DirectorCarrera
        self.carrera = Carrera.objects.create(nombre='Carrera Con Planes', codigo='PLN01')
        self.otra = Carrera.objects.create(nombre='Otra Con Planes', codigo='PLN02')
        self.plan_viejo = PlanEstudio.objects.create(carrera=self.carrera, codigo='')
        self.plan_nuevo = PlanEstudio.objects.create(carrera=self.carrera, codigo='')
        self.plan_otra = PlanEstudio.objects.create(carrera=self.otra, codigo='')
        self.m_vieja = Materia.objects.create(plan=self.plan_viejo, nombre='Cálculo (plan viejo)', ano=1, cuatrimestre=1)
        self.m_nueva = Materia.objects.create(plan=self.plan_nuevo, nombre='Cálculo (plan nuevo)', ano=1, cuatrimestre=1)
        self.m_otra = Materia.objects.create(plan=self.plan_otra, nombre='Materia de Otra', ano=1, cuatrimestre=1)

        self.director = User.objects.create_user('dir.planes', password='Clave-Planes-2026')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.carrera)

    def test_materia_deriva_la_carrera_del_plan(self):
        self.assertEqual(self.m_nueva.carrera, self.carrera)
        self.assertEqual(self.m_nueva.carrera_id, self.carrera.pk)
        self.assertEqual(Materia.objects.filter(plan__carrera=self.carrera).count(), 2)

    def test_director_edita_materias_de_todos_los_planes_de_su_carrera(self):
        self.client.force_login(self.director)
        for materia in (self.m_vieja, self.m_nueva):
            self.assertEqual(self.client.get(reverse('horario_editar', args=[materia.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('horario_editar', args=[self.m_otra.pk])).status_code, 403)

        resp = self.client.get(reverse('horario_materia_list'))
        self.assertContains(resp, 'Cálculo (plan viejo)')
        self.assertContains(resp, 'Cálculo (plan nuevo)')
        self.assertContains(resp, 'Plan sin código')  # con varios planes se muestra el plan de cada materia
        self.assertNotContains(resp, 'Materia de Otra')

    def test_codigo_de_plan(self):
        from django.db import IntegrityError, transaction
        # Varios planes sin código en la misma carrera: permitido (ya hay dos en setUp)
        self.plan_viejo.codigo = '28/12'
        self.plan_viejo.save()
        PlanEstudio.objects.create(carrera=self.otra, codigo='28/12')  # mismo código en otra carrera: ok
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlanEstudio.objects.create(carrera=self.carrera, codigo='28/12')
        self.assertEqual(str(self.plan_viejo), 'PLN01 – Plan 28/12')

    def test_nueva_carrera_desde_el_panel_trae_un_plan(self):
        admin = User.objects.create_user('admin.planes', password='x')
        admin.groups.add(Group.objects.get(name='admin'))
        self.client.force_login(admin)
        self.client.post(reverse('carrera_create'), {'nombre': 'Carrera Nueva', 'codigo': 'NUE01', 'duracion_plan': 4})
        nueva = Carrera.objects.get(codigo='NUE01')
        self.assertEqual(nueva.planes.count(), 1)

        # El formulario de materia ofrece los planes y guarda la materia en el plan elegido
        resp = self.client.post(reverse('materia_create'), {
            'plan': self.plan_nuevo.pk, 'nombre': 'Materia Panel', 'codigo': '', 'docente_nombre': '', 'docente_email': '',
            'ano': 2, 'cuatrimestre': 1,
        })
        self.assertRedirects(resp, reverse('materia_list_panel'))
        self.assertEqual(Materia.objects.get(nombre='Materia Panel').plan, self.plan_nuevo)
        self.assertContains(self.client.get(reverse('carrera_list_panel')), 'Carrera Nueva')


PAGINA_PLAN = """
<table><tr><th>Código</th><th>Materias del Primer Año</th><th>Período</th></tr>
<tr><td>1 (03MA00194)</td><td>INGLES</td><td>1° anual</td></tr>
<tr><td>2 (03MA00010)</td><td>ALGEBRA I</td><td>1° cuatrimestre</td></tr>
<tr><td>3 (03MA00016)</td><td>ALGEBRA II</td><td>2° cuatrimestre</td></tr></table>
<table><tr><th>Código</th><th>Materias del Segundo Año</th><th>Período</th></tr>
<tr><td>4 (03MA00433)</td><td>SISTEMA DE REPRESENTACION</td><td>2° cuatrimestre</td></tr></table>
"""


class ImportarMateriasPlanTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Ingeniería Electrónica Test', codigo='ELT01')
        self.plan_actual = PlanEstudio.objects.create(carrera=self.carrera, codigo='6/24')
        Materia.objects.create(plan=self.plan_actual, nombre='Algebra I', codigo='03MA00010', ano=1, cuatrimestre=1)

    def _importar(self, *args):
        from unittest import mock
        out = io.StringIO()
        with mock.patch('horarios.management.commands.importar_materias.fetch_html', return_value=PAGINA_PLAN), \
             mock.patch('horarios.management.commands.importar_materias.time.sleep'):
            call_command('importar_materias', '--carrera', 'ELT01', '--plan', '13/08',
                         '--url', 'http://planesestudio.unsl.edu.ar/x', *args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_formatear_nombre(self):
        from horarios.management.commands.importar_materias import formatear_nombre
        self.assertEqual(formatear_nombre('ALGEBRA II'), 'Algebra II')
        self.assertEqual(formatear_nombre('SISTEMA DE REPRESENTACION'), 'Sistema de Representacion')
        self.assertEqual(formatear_nombre('ELECTROMAGNETISMO Y MEDIOS DE TRANSMISION'),
                         'Electromagnetismo y Medios de Transmision')
        self.assertEqual(formatear_nombre('PROCESAMIENTO DIGITAL DE SEÑALES I'), 'Procesamiento Digital de Señales I')

    def test_crea_plan_nuevo_con_sus_materias(self):
        self.assertIn('MODO PRUEBA', self._importar('--dry-run'))
        self.assertFalse(PlanEstudio.objects.filter(codigo='13/08').exists())

        self._importar()
        plan = PlanEstudio.objects.get(carrera=self.carrera, codigo='13/08')
        materias = {m.codigo: m for m in plan.materias.all()}
        self.assertEqual(len(materias), 4)
        self.assertEqual((materias['03MA00194'].nombre, materias['03MA00194'].cuatrimestre), ('Ingles', 3))
        self.assertEqual((materias['03MA00016'].nombre, materias['03MA00016'].ano), ('Algebra II', 1))
        self.assertEqual(materias['03MA00433'].ano, 2)
        # La materia con el mismo código del otro plan no se toca ni se mueve
        self.assertEqual(self.plan_actual.materias.count(), 1)

        self._importar()  # re-ejecutar no duplica
        self.assertEqual(plan.materias.count(), 4)


class AnosEnDictadoTests(TestCase):
    """Plan A dicta 1° y 2°; plan B dicta 2°, 3°, 4° y 5° (2° se comparte)."""

    def setUp(self):
        from .models import DirectorCarrera
        self.carrera = Carrera.objects.create(nombre='Electrónica Dictado', codigo='DIC01')
        self.plan_a = PlanEstudio.objects.create(carrera=self.carrera, codigo='A',
                                                 dicta_ano_3=False, dicta_ano_4=False, dicta_ano_5=False)
        self.plan_b = PlanEstudio.objects.create(carrera=self.carrera, codigo='B', dicta_ano_1=False)

        def materia(plan, nombre, ano, con_horario=True):
            m = Materia.objects.create(plan=plan, nombre=nombre, ano=ano, cuatrimestre=1)
            if con_horario:
                h = Horario.objects.create(materia=m, primer_dia_actividades=datetime.date(2026, 3, 9))
                HorarioBloque.objects.create(horario=h, dia_semana='lunes',
                                             hora_inicio=datetime.time(8), hora_fin=datetime.time(10))
            return m

        self.a1 = materia(self.plan_a, 'A Primero', 1)
        self.a2 = materia(self.plan_a, 'A Segundo', 2)
        self.a3 = materia(self.plan_a, 'A Tercero', 3, con_horario=False)  # no se dicta
        self.b1 = materia(self.plan_b, 'B Primero', 1, con_horario=False)  # no se dicta
        self.b2 = materia(self.plan_b, 'B Segundo', 2)
        self.b3 = materia(self.plan_b, 'B Tercero', 3, con_horario=False)

        self.director = User.objects.create_user('dir.dictado', password='x')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.carrera)

    def test_modelo(self):
        self.assertEqual(self.plan_a.anos_dictados, [1, 2])
        self.assertEqual(self.plan_b.anos_dictados, [2, 3, 4, 5])
        self.assertTrue(self.a2.en_dictado)
        self.assertFalse(self.a3.en_dictado)
        from .models import q_materias_en_dictado
        en_dictado = set(Materia.objects.filter(plan__carrera=self.carrera)
                         .filter(q_materias_en_dictado()).values_list('nombre', flat=True))
        self.assertEqual(en_dictado, {'A Primero', 'A Segundo', 'B Segundo', 'B Tercero'})

    def test_calendario_publico(self):
        url = reverse('carrera_detail', args=[self.carrera.pk])
        resp = self.client.get(url, {'ano': 1})
        self.assertContains(resp, 'A Primero')
        self.assertNotContains(resp, 'B Primero')
        self.assertEqual([c['plan'] for c in resp.context['columnas']], [self.plan_a])

        # 2° se dicta con los dos planes: dos columnas, primero el plan por defecto
        # (sin elegir, el más antiguo = A)
        resp = self.client.get(url, {'ano': 2})
        self.assertEqual([c['plan'] for c in resp.context['columnas']], [self.plan_a, self.plan_b])
        self.assertTrue(resp.context['dos_columnas'])
        html = resp.content.decode()
        self.assertLess(html.index('A Segundo'), html.index('B Segundo'))
        self.assertContains(resp, 'cal-compacto')

        # Con B como plan por defecto, B pasa a la primera columna
        self.carrera.plan_por_defecto = self.plan_b
        self.carrera.save()
        resp = self.client.get(url, {'ano': 2})
        self.assertEqual([c['plan'] for c in resp.context['columnas']], [self.plan_b, self.plan_a])
        html = resp.content.decode()
        self.assertLess(html.index('B Segundo'), html.index('A Segundo'))

        # 3°: solo B, en una columna, con su encabezado de plan
        resp = self.client.get(url, {'ano': 3})
        self.assertEqual([c['plan'] for c in resp.context['columnas']], [self.plan_b])
        self.assertContains(resp, 'Plan B')
        self.assertContains(resp, 'No hay horarios cargados')  # B Tercero no tiene horario

        # Pestañas: solo años que se dictan; si nadie dicta 5°, desaparece
        PlanEstudio.objects.filter(pk=self.plan_b.pk).update(dicta_ano_5=False)
        resp = self.client.get(url)
        self.assertEqual([t['ano'] for t in resp.context['ano_tabs']], [1, 2, 3, 4])
        self.assertEqual(resp.context['ano_tabs'][1]['planes'], ['Plan B', 'Plan A'])
        self.assertContains(self.client.get(url, {'ano': 5}), 'no se está dictando actualmente')

        # Parámetros inválidos no rompen la página
        self.assertEqual(self.client.get(url, {'ano': 'x', 'cuatrimestre': 'y'}).status_code, 200)

    def test_gestionar_horarios_y_reportes(self):
        self.client.force_login(self.director)
        url = reverse('horario_materia_list')
        resp = self.client.get(url, {'carrera': self.carrera.pk})
        self.assertContains(resp, 'B Tercero')
        self.assertNotContains(resp, 'A Tercero')
        self.assertNotContains(resp, 'B Primero')

        resp = self.client.get(url, {'carrera': self.carrera.pk, 'incluir_no_dictados': 'on'})
        self.assertContains(resp, 'A Tercero')
        self.assertContains(resp, 'No se dicta')

        # Panel del director: 4 materias en dictado, 3 con horario, 1 sin horario (B Tercero)
        resp = self.client.get(reverse('panel_dashboard'))
        carrera = resp.context['carreras_dirigidas'][0]
        self.assertEqual((carrera.n_materias, carrera.n_con_horario, carrera.n_sin_horario), (4, 3, 1))

        admin = User.objects.create_user('admin.dictado', password='x')
        admin.groups.add(Group.objects.get(name='admin'))
        self.client.force_login(admin)
        resp = self.client.get(reverse('reporte_sin_horario'), {'carrera': self.carrera.pk})
        self.assertContains(resp, 'B Tercero')
        self.assertNotContains(resp, 'A Tercero')
        self.assertNotContains(resp, 'B Primero')

        self.client.force_login(User.objects.create_superuser('root2', 'r@example.com', 'x'))
        self.assertEqual(self.client.get(reverse('admin:horarios_planestudio_changelist')).status_code, 200)


class PlanPorDefectoTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Electrónica Default', codigo='DEF01')
        self.viejo = PlanEstudio.objects.create(carrera=self.carrera, codigo='6/24')
        self.nuevo = PlanEstudio.objects.create(carrera=self.carrera, codigo='13/08',
                                                dicta_ano_4=False, dicta_ano_5=False)
        self.carrera.plan_por_defecto = self.nuevo
        self.carrera.save()
        Materia.objects.create(plan=self.viejo, nombre='Materia Plan Viejo', ano=1, cuatrimestre=1)
        Materia.objects.create(plan=self.nuevo, nombre='Materia Plan Nuevo', ano=1, cuatrimestre=1)
        self.otra = Carrera.objects.create(nombre='Otra Default', codigo='DEF02')
        self.plan_otra = PlanEstudio.objects.create(carrera=self.otra, codigo='X')
        Materia.objects.create(plan=self.plan_otra, nombre='Materia De Otra Carrera', ano=1, cuatrimestre=1)
        self.url = reverse('plan_estudio', args=[self.carrera.pk])

    def test_muestra_el_plan_por_defecto_y_permite_elegir(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Materia Plan Nuevo')
        self.assertNotContains(resp, 'Materia Plan Viejo')
        self.assertContains(resp, 'tiene 2 planes de estudios')
        self.assertContains(resp, f'?plan={self.viejo.pk}')
        self.assertContains(resp, 'No se dicta actualmente')  # 4° y 5° del plan nuevo

        resp = self.client.get(self.url, {'plan': self.viejo.pk})
        self.assertContains(resp, 'Materia Plan Viejo')
        self.assertNotContains(resp, 'Materia Plan Nuevo')

        # Un plan de otra carrera o un valor inválido → plan por defecto
        for valor in (self.plan_otra.pk, 'abc'):
            resp = self.client.get(self.url, {'plan': valor})
            self.assertContains(resp, 'Materia Plan Nuevo')
            self.assertNotContains(resp, 'Materia De Otra Carrera')

    def test_respaldo_y_validacion(self):
        from django.core.exceptions import ValidationError
        self.assertTrue(self.nuevo.es_por_defecto)
        self.carrera.plan_por_defecto = None
        self.carrera.save()
        self.assertEqual(self.carrera.plan_a_mostrar(), self.viejo)  # sin elegir: el más antiguo

        self.carrera.plan_por_defecto = self.plan_otra
        with self.assertRaises(ValidationError):
            self.carrera.full_clean()

        # Si se borra el plan por defecto, la carrera queda sin plan elegido (no se borra la carrera)
        self.carrera.plan_por_defecto = self.nuevo
        self.carrera.save()
        self.nuevo.delete()
        self.carrera.refresh_from_db()
        self.assertIsNone(self.carrera.plan_por_defecto)

    def _post_lista_carreras(self, carrera, plan):
        """Envía la lista de /admin/ → Carreras cambiando el selector de una carrera."""
        url = reverse('admin:horarios_carrera_changelist')
        formset = self.client.get(url).context['cl'].formset
        datos = {'_save': 'Guardar'}
        for nombre in formset.management_form.fields:
            datos[f'{formset.prefix}-{nombre}'] = formset.management_form[nombre].value()
        for form in formset.forms:
            for nombre in form.fields:
                valor = form[nombre].value()
                datos[form.add_prefix(nombre)] = '' if valor is None else valor
            if form.instance.pk == carrera.pk:
                datos[form.add_prefix('plan_por_defecto')] = plan.pk
        return self.client.post(url, datos)

    def test_selector_en_lista_de_carreras_del_admin(self):
        self.client.force_login(User.objects.create_superuser('root.def', 'r@example.com', 'x'))
        url = reverse('admin:horarios_carrera_changelist')
        resp = self.client.get(url)
        self.assertContains(resp, 'Plan por defecto')
        # Cada fila ofrece solo los planes de su carrera
        fila = next(f for f in resp.context['cl'].formset.forms if f.instance.pk == self.carrera.pk)
        self.assertEqual(set(fila.fields['plan_por_defecto'].queryset), {self.viejo, self.nuevo})

        resp = self._post_lista_carreras(self.carrera, self.viejo)
        self.assertEqual(resp.status_code, 302)
        self.carrera.refresh_from_db()
        self.assertEqual(self.carrera.plan_por_defecto, self.viejo)
        self.assertContains(self.client.get(self.url), 'Materia Plan Viejo')

        # Un plan de otra carrera se rechaza
        resp = self._post_lista_carreras(self.carrera, self.plan_otra)
        self.assertEqual(resp.status_code, 200)
        self.carrera.refresh_from_db()
        self.assertEqual(self.carrera.plan_por_defecto, self.viejo)

        # La ficha de la carrera también tiene el selector
        resp = self.client.get(reverse('admin:horarios_carrera_change', args=[self.carrera.pk]))
        self.assertContains(resp, 'Plan por defecto')
        self.assertEqual(self.client.get(reverse('admin:horarios_planestudio_changelist')).status_code, 200)

    def test_con_un_solo_plan_no_hay_selector(self):
        resp = self.client.get(reverse('plan_estudio', args=[self.otra.pk]))
        self.assertContains(resp, 'Materia De Otra Carrera')
        self.assertNotContains(resp, 'planes de estudios:')

    def test_carrera_nueva_arranca_con_plan_por_defecto(self):
        admin = User.objects.create_user('admin.default', password='x')
        admin.groups.add(Group.objects.get(name='admin'))
        self.client.force_login(admin)
        self.client.post(reverse('carrera_create'), {'nombre': 'Carrera Nueva Def', 'codigo': 'DEF03', 'duracion_plan': 3})
        nueva = Carrera.objects.get(codigo='DEF03')
        self.assertEqual(nueva.plan_por_defecto, nueva.planes.get())


class PanelPlanesTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Carrera Panel Planes', codigo='PPL01')
        self.p1 = PlanEstudio.objects.create(carrera=self.carrera, codigo='6/24')
        self.p2 = PlanEstudio.objects.create(carrera=self.carrera, codigo='13/08', dicta_ano_1=False)
        self.otra = Carrera.objects.create(nombre='Otra Panel Planes', codigo='PPL02')
        self.p_otra = PlanEstudio.objects.create(carrera=self.otra, codigo='1/20')
        self.m1 = Materia.objects.create(plan=self.p1, nombre='Algebra I', codigo='A1', ano=1, cuatrimestre=1)
        self.m2 = Materia.objects.create(plan=self.p2, nombre='Algebra I', codigo='A1', ano=1, cuatrimestre=1)
        self.admin = User.objects.create_user('admin.pp', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))
        self.client.force_login(self.admin)

    def _datos_plan(self, **extra):
        datos = {'carrera': self.carrera.pk, 'codigo': '20/25', 'duracion_anos': 5,
                 'dicta_ano_1': 'on', 'dicta_ano_2': 'on'}
        datos.update(extra)
        return datos

    def test_crear_editar_borrar_plan(self):
        resp = self.client.get(reverse('plan_list_panel'), {'carrera': self.carrera.pk})
        self.assertContains(resp, 'Plan 6/24')
        self.assertContains(resp, 'Plan 13/08')
        self.assertNotContains(resp, 'Plan 1/20')

        # Crear como plan por defecto
        resp = self.client.post(reverse('plan_create'), self._datos_plan(es_por_defecto='on'))
        self.assertEqual(resp.status_code, 302)
        nuevo = PlanEstudio.objects.get(carrera=self.carrera, codigo='20/25')
        self.assertEqual(nuevo.anos_dictados, [1, 2])
        self.carrera.refresh_from_db()
        self.assertEqual(self.carrera.plan_por_defecto, nuevo)

        # Código repetido en la misma carrera
        resp = self.client.post(reverse('plan_create'), self._datos_plan(codigo='6/24'))
        self.assertContains(resp, 'ya tiene un plan con el código 6/24')

        # Editar: destildar "por defecto" y intentar moverlo de carrera (se ignora)
        resp = self.client.post(reverse('plan_edit', args=[nuevo.pk]),
                                self._datos_plan(carrera=self.otra.pk, codigo='20/25', dicta_ano_3='on'))
        self.assertEqual(resp.status_code, 302)
        nuevo.refresh_from_db()
        self.carrera.refresh_from_db()
        self.assertEqual(nuevo.carrera, self.carrera)
        self.assertEqual(nuevo.anos_dictados, [1, 2, 3])
        self.assertIsNone(self.carrera.plan_por_defecto)

        # Borrar: avisa cuántas materias se pierden
        resp = self.client.get(reverse('plan_delete', args=[self.p2.pk]))
        self.assertContains(resp, '1 materia')
        self.client.post(reverse('plan_delete', args=[self.p2.pk]))
        self.assertFalse(PlanEstudio.objects.filter(pk=self.p2.pk).exists())
        self.assertFalse(Materia.objects.filter(pk=self.m2.pk).exists())

    def test_solo_admin(self):
        for grupo in ('director',):
            u = User.objects.create_user(f'{grupo}.pp', password='x')
            u.groups.add(Group.objects.get(name=grupo))
            self.client.force_login(u)
            for url in (reverse('plan_list_panel'), reverse('plan_create'),
                        reverse('plan_edit', args=[self.p1.pk]), reverse('plan_delete', args=[self.p1.pk])):
                self.assertEqual(self.client.get(url).status_code, 403, (grupo, url))

    def test_carrera_materias_y_usuarios_muestran_planes(self):
        # Formulario de carrera: selector de plan por defecto con los planes propios
        resp = self.client.get(reverse('carrera_edit', args=[self.carrera.pk]))
        campo = resp.context['form'].fields['plan_por_defecto']
        self.assertEqual(set(campo.queryset), {self.p1, self.p2})
        resp = self.client.post(reverse('carrera_edit', args=[self.carrera.pk]), {
            'nombre': self.carrera.nombre, 'codigo': 'PPL01', 'duracion_anos': 5, 'plan_por_defecto': self.p2.pk})
        self.assertRedirects(resp, reverse('carrera_list_panel'))
        self.carrera.refresh_from_db()
        self.assertEqual(self.carrera.plan_por_defecto, self.p2)
        self.assertContains(self.client.get(reverse('carrera_list_panel')), 'Plan 13/08')
        self.assertNotIn('plan_por_defecto', self.client.get(reverse('carrera_create')).context['form'].fields)

        # Lista de materias filtrada por plan
        resp = self.client.get(reverse('materia_list_panel'), {'carrera': self.carrera.pk, 'plan': self.p1.pk})
        self.assertEqual(list(resp.context['materias']), [self.m1])
        self.assertContains(resp, 'Todos los planes')

        # Las dos "Algebra I" se distinguen por el plan
        self.assertIn('Plan 6/24', str(self.m1))
        self.assertIn('Plan 13/08', str(self.m2))

        # Panel del admin con acceso a planes
        self.assertContains(self.client.get(reverse('panel_dashboard')), reverse('plan_list_panel'))

    def test_director_ve_sus_planes(self):
        from .models import DirectorCarrera
        d = User.objects.create_user('dir.pp', password='x')
        d.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=d, carrera=self.carrera)
        self.client.force_login(d)
        resp = self.client.get(reverse('panel_dashboard'))
        self.assertContains(resp, 'Plan 13/08')
        self.assertContains(resp, 'dicta 2°, 3°, 4°, 5°')


class ImportarAulasTests(TestCase):
    def test_formato_planilla_pegada(self):
        Aula.objects.create(ubicacion='Bloque II', planta='Planta baja', nombre='Aula 51')  # ya existe
        Aula.objects.create(ubicacion='Comedor Universitario', planta='2° Piso', nombre='Aula 18')
        ruta = os.path.join(tempfile.mkdtemp(), 'aulas.tsv')
        with open(ruta, 'w', encoding='utf-8') as f:
            f.write('Edificio\tPlanta\tAula\n'
                    'Bloque II\tPlanta baja\tAula 51\n'
                    'Bloque I\tPB\tAula 36\n'
                    'Chacabuco y Pedernera\tPlanta baja\tAula Magna\n'
                    'Comedor Univ.\t2do piso\tAula 19\n'
                    'Edificio Nuevo\tSubsuelo\tLab 1\n'
                    '\tPlanta baja\tSin Edificio\n')
        out = io.StringIO()
        call_command('importar_aulas', ruta, '--dry-run', stdout=out)
        self.assertIn('MODO PRUEBA', out.getvalue())
        self.assertEqual(Aula.objects.count(), 2)

        out = io.StringIO()
        call_command('importar_aulas', ruta, stdout=out)
        salida = out.getvalue()
        self.assertEqual(Aula.objects.count(), 6)
        # La abreviatura se resuelve al edificio existente y la planta se escribe uniforme
        self.assertTrue(Aula.objects.filter(ubicacion='Comedor Universitario', planta='2° Piso', nombre='Aula 19').exists())
        self.assertTrue(Aula.objects.filter(ubicacion='Bloque I', planta='Planta baja', nombre='Aula 36').exists())
        self.assertTrue(Aula.objects.filter(ubicacion='Edificio Nuevo', planta='Subsuelo', nombre='Lab 1').exists())
        self.assertTrue(Aula.objects.get(nombre='Lab 1').aprobada)  # las carga un admin
        self.assertIn('Ya existían (1)', salida)
        self.assertIn('falta el edificio', salida)

        call_command('importar_aulas', ruta, stdout=io.StringIO())  # re-ejecutar no duplica
        self.assertEqual(Aula.objects.count(), 6)


class AulasPropuestasTests(TestCase):
    """Desplegables edificio → planta → aula con opción de proponer nuevos, y revisión del admin."""

    def setUp(self):
        from .models import DirectorCarrera
        self.carrera = Carrera.objects.create(nombre='Carrera Aulas', codigo='AUL01')
        self.materia = Materia.objects.create(plan=_plan(self.carrera), nombre='Física I', ano=1, cuatrimestre=1)
        self.aula51 = Aula.objects.create(ubicacion='Bloque II', planta='Planta baja', nombre='Aula 51')
        self.director = User.objects.create_user('dir.aulas', first_name='Ana', last_name='Paz', password='x')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.carrera)
        self.admin = User.objects.create_user('admin.aulas', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))
        self.url = reverse('horario_editar', args=[self.materia.pk])

    def _post(self, **aula):
        datos = {
            'primer_dia_actividades': '2026-03-09',
            'bloques-TOTAL_FORMS': '1', 'bloques-INITIAL_FORMS': '0',
            'bloques-MIN_NUM_FORMS': '1', 'bloques-MAX_NUM_FORMS': '1000',
            'bloques-0-dia_semana': 'lunes', 'bloques-0-hora_inicio': '08:00', 'bloques-0-hora_fin': '10:00',
        }
        datos.update({f'bloques-0-{k}': v for k, v in aula.items()})
        return self.client.post(self.url, datos, follow=True)

    def _bloque(self):
        return HorarioBloque.objects.get(horario__materia=self.materia)

    def test_formulario_trae_las_aulas_para_los_desplegables(self):
        self.client.force_login(self.director)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'id="aulas-data"')
        self.assertContains(resp, '"edificio": "Bloque II"')
        self.assertContains(resp, 'bloques-__prefix__-aula_nueva')  # fila plantilla para el JS

    def test_elegir_aula_existente(self):
        self.client.force_login(self.director)
        self._post(edificio='Bloque II', planta='Planta baja', aula_elegida=str(self.aula51.pk))
        self.assertEqual(self._bloque().aula, self.aula51)
        # Al editar, los desplegables arrancan con el aula elegida
        resp = self.client.get(self.url)
        self.assertContains(resp, f'data-aula="{self.aula51.pk}"')
        self.assertContains(resp, 'data-edificio="Bloque II"')

    def test_director_propone_edificio_planta_y_aula_nuevos(self):
        self.client.force_login(self.director)
        resp = self._post(edificio='__nuevo__', edificio_nuevo='  Edificio  Nuevo ', planta='__nuevo__',
                          planta_nueva='1° Piso', aula_elegida='__nuevo__', aula_nueva='Lab 3')
        self.assertContains(resp, 'la va a revisar un administrador')
        aula = self._bloque().aula
        self.assertEqual((aula.ubicacion, aula.planta, aula.nombre), ('Edificio Nuevo', '1° Piso', 'Lab 3'))
        self.assertFalse(aula.aprobada)
        self.assertEqual(aula.creada_por, self.director)
        self.assertIsNotNone(aula.creada_el)

        # El horario la muestra igual en el calendario público, pero no en la lista de aulas
        resp = self.client.get(reverse('carrera_detail', args=[self.carrera.pk]), {'ano': 1})
        self.assertContains(resp, 'Edificio Nuevo – 1° Piso – Lab 3')
        self.assertNotContains(self.client.get(reverse('aula_list')), 'Lab 3')

    def test_escribir_un_aula_que_ya_existe_la_reutiliza(self):
        self.client.force_login(self.director)
        self._post(edificio='__nuevo__', edificio_nuevo='bloque ii', planta='__nuevo__',
                   planta_nueva='PLANTA BAJA', aula_elegida='__nuevo__', aula_nueva='aula 51')
        self.assertEqual(self._bloque().aula, self.aula51)
        self.assertEqual(Aula.objects.count(), 1)

    def test_admin_que_propone_la_deja_aprobada(self):
        self.client.force_login(self.admin)
        self._post(edificio='Bloque II', planta='Planta baja', aula_elegida='__nuevo__', aula_nueva='Aula 52')
        self.assertTrue(self._bloque().aula.aprobada)

    def test_errores_no_guardan_nada(self):
        self.client.force_login(self.director)
        resp = self._post(edificio='__nuevo__', edificio_nuevo='', planta='__nuevo__', planta_nueva='',
                          aula_elegida='__nuevo__', aula_nueva='')
        self.assertContains(resp, 'Escribí el nombre del aula nueva')
        self.assertContains(resp, 'Elegí o escribí el edificio')
        self.assertFalse(Horario.objects.filter(materia=self.materia).exists())
        self.assertEqual(Aula.objects.count(), 1)

    def test_admin_acepta_o_vincula(self):
        self.client.force_login(self.director)
        self._post(edificio='Bloque II', planta='Planta baja', aula_elegida='__nuevo__', aula_nueva='Aula 51 bis')
        propuesta = self._bloque().aula
        self.assertFalse(propuesta.aprobada)

        # Solo el admin revisa
        self.assertEqual(self.client.get(reverse('aula_pendiente_list')).status_code, 403)
        self.assertEqual(self.client.post(reverse('aula_aceptar', args=[propuesta.pk])).status_code, 403)

        self.client.force_login(self.admin)
        resp = self.client.get(reverse('panel_dashboard'))
        self.assertContains(resp, '1 aula nueva')
        resp = self.client.get(reverse('aula_pendiente_list'))
        self.assertContains(resp, 'Bloque II – Planta baja – Aula 51 bis')
        self.assertContains(resp, 'Ana Paz')
        self.assertContains(resp, 'Física I (AUL01)')

        # Vincular: el bloque pasa al aula existente y la propuesta se borra
        resp = self.client.post(reverse('aula_vincular', args=[propuesta.pk]), {'destino': self.aula51.pk}, follow=True)
        self.assertContains(resp, 'se vinculó con')
        self.assertEqual(self._bloque().aula, self.aula51)
        self.assertFalse(Aula.objects.filter(pk=propuesta.pk).exists())

        # Aceptar
        otra = Aula.buscar_o_proponer('Edificio Z', '', 'Z1', usuario=self.director)
        self.assertFalse(otra.aprobada)
        self.client.post(reverse('aula_aceptar', args=[otra.pk]))
        otra.refresh_from_db()
        self.assertTrue(otra.aprobada)
        self.assertContains(self.client.get(reverse('aula_pendiente_list')), 'No hay aulas nuevas para revisar')

        # No se puede vincular con otra pendiente
        p1 = Aula.buscar_o_proponer('X', '', '1', usuario=self.director)
        p2 = Aula.buscar_o_proponer('X', '', '2', usuario=self.director)
        self.client.post(reverse('aula_vincular', args=[p1.pk]), {'destino': p2.pk})
        self.assertTrue(Aula.objects.filter(pk=p1.pk).exists())

    def test_panel_de_aulas_y_django_admin(self):
        Aula.buscar_o_proponer('Edificio Z', '', 'Z1', usuario=self.director)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('aula_panel_list'))
        self.assertContains(resp, 'Para revisar')
        resp = self.client.get(reverse('aula_panel_create'))
        self.assertContains(resp, '<option value="Bloque II">')  # sugerencias de edificios
        resp = self.client.post(reverse('aula_panel_create'),
                                {'ubicacion': 'Edificio Nuevo', 'planta': 'Subsuelo', 'nombre': 'S1'})
        self.assertTrue(Aula.objects.get(nombre='S1').aprobada)

        self.client.force_login(User.objects.create_superuser('root.aulas', 'r@example.com', 'x'))
        self.assertEqual(self.client.get(reverse('admin:horarios_aula_changelist'), {'aprobada__exact': '0'}).status_code, 200)


class PlanTransicionTests(TestCase):
    """Ejemplo de Electrónica: 13/08 se va cerrando y 6/24 se va abriendo."""

    def setUp(self):
        from .models import PlanTransicion, TransicionDictado
        self.carrera = Carrera.objects.create(nombre='Electrónica Transición', codigo='TRA01')
        self.viejo = PlanEstudio.objects.create(carrera=self.carrera, codigo='13/08')
        self.nuevo = PlanEstudio.objects.create(carrera=self.carrera, codigo='6/24')
        self.transicion = PlanTransicion.objects.create(carrera=self.carrera)
        tabla = {
            2026: ({2, 3, 4, 5}, {1, 2}),
            2027: ({3, 4, 5}, {1, 2, 3}),
            2028: ({4, 5}, {1, 2, 3, 4}),
        }
        for anio, (viejo, nuevo) in tabla.items():
            for plan, anos in ((self.viejo, viejo), (self.nuevo, nuevo)):
                TransicionDictado.objects.create(transicion=self.transicion, anio=anio, plan=plan,
                                                 **{f'dicta_ano_{n}': n in anos for n in range(1, 6)})
        self.admin = User.objects.create_user('admin.tra', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))

    def _anos(self):
        self.viejo.refresh_from_db()
        self.nuevo.refresh_from_db()
        return self.viejo.anos_dictados, self.nuevo.anos_dictados

    def test_aplica_la_fila_de_cada_anio(self):
        from .transicion import aplicar_planes_de_transicion
        aplicar_planes_de_transicion(anio=2026)
        self.assertEqual(self._anos(), ([2, 3, 4, 5], [1, 2]))
        aplicar_planes_de_transicion(anio=2027)
        self.assertEqual(self._anos(), ([3, 4, 5], [1, 2, 3]))
        self.assertEqual(aplicar_planes_de_transicion(anio=2028), 2)
        self.assertEqual(self._anos(), ([4, 5], [1, 2, 3, 4]))
        self.transicion.refresh_from_db()
        self.assertEqual(self.transicion.anio_aplicado, 2028)

        # Sin fila para ese año: no se toca nada
        self.assertEqual(aplicar_planes_de_transicion(anio=2035), 0)
        self.assertEqual(self._anos(), ([4, 5], [1, 2, 3, 4]))

        # El comando hace lo mismo
        out = io.StringIO()
        call_command('aplicar_transiciones', '--anio', '2026', stdout=out)
        self.assertIn('2 plan(es) actualizado(s)', out.getvalue())
        self.assertEqual(self._anos(), ([2, 3, 4, 5], [1, 2]))

        # El calendario público usa lo aplicado: 1° año solo con el plan nuevo
        m_viejo = Materia.objects.create(plan=self.viejo, nombre='Viejo Primero', ano=1, cuatrimestre=1)
        m_nuevo = Materia.objects.create(plan=self.nuevo, nombre='Nuevo Primero', ano=1, cuatrimestre=1)
        for m in (m_viejo, m_nuevo):
            h = Horario.objects.create(materia=m, primer_dia_actividades=datetime.date(2026, 3, 9))
            HorarioBloque.objects.create(horario=h, dia_semana='lunes', hora_inicio=datetime.time(8), hora_fin=datetime.time(10))
        resp = self.client.get(reverse('carrera_detail', args=[self.carrera.pk]), {'ano': 1})
        self.assertContains(resp, 'Nuevo Primero')
        self.assertNotContains(resp, 'Viejo Primero')

    def test_cambia_solo_una_vez_por_dia(self):
        from django.core.cache import cache
        from .models import TransicionDictado
        from .transicion import anio_actual
        actual = anio_actual()
        TransicionDictado.objects.filter(transicion=self.transicion).delete()
        TransicionDictado.objects.create(transicion=self.transicion, anio=actual, plan=self.viejo,
                                         dicta_ano_4=True, dicta_ano_5=True)
        cache.clear()
        self.client.get(reverse('home'))  # cualquier página dispara la aplicación diaria
        self.viejo.refresh_from_db()
        self.assertEqual(self.viejo.anos_dictados, [4, 5])

    def test_tabla_en_el_panel(self):
        from .models import TransicionDictado
        from .transicion import anio_actual
        actual = anio_actual()
        self.client.force_login(self.admin)
        url = reverse('transicion_editar', args=[self.carrera.pk])
        resp = self.client.get(url)
        self.assertContains(resp, 'Plan 13/08')
        self.assertContains(resp, 'Plan 6/24')
        self.assertEqual([f['anio'] for f in resp.context['filas']], [2026, 2027, 2028])
        self.assertContains(self.client.get(reverse('carrera_list_panel')), url)

        # Guardar: una fila para el año en curso y otra para el siguiente
        datos = {
            'fila': ['a', 'b'],
            'anio_a': str(actual), f'dicta_a_{self.viejo.pk}': ['2', '3', '4', '5'], f'dicta_a_{self.nuevo.pk}': ['1'],
            'anio_b': str(actual + 1), f'dicta_b_{self.viejo.pk}': ['3', '4', '5'], f'dicta_b_{self.nuevo.pk}': ['1', '2'],
        }
        resp = self.client.post(url, datos)
        self.assertRedirects(resp, url)
        self.assertEqual(TransicionDictado.objects.filter(transicion__carrera=self.carrera).count(), 4)
        self.assertEqual(self._anos(), ([2, 3, 4, 5], [1]))  # se aplicó la fila del año en curso
        resp = self.client.get(url)
        self.assertContains(resp, 'año en curso')
        self.assertContains(resp, 'según la fila')

        # El formulario del plan bloquea los años (los define la transición)
        resp = self.client.get(reverse('plan_edit', args=[self.viejo.pk]))
        self.assertTrue(resp.context['form'].dicta_por_transicion)
        self.assertTrue(resp.context['form'].fields['dicta_ano_1'].disabled)

        # Validaciones: años repetidos o vacíos
        resp = self.client.post(url, {**datos, 'anio_b': str(actual)})
        self.assertContains(resp, 'Hay años repetidos')
        resp = self.client.post(url, {**datos, 'anio_b': ''})
        self.assertContains(resp, 'año válido')
        resp = self.client.post(url, {})
        self.assertContains(resp, 'Agregá al menos un año')
        self.assertEqual(TransicionDictado.objects.filter(transicion__carrera=self.carrera).count(), 4)

        # Eliminar: los planes conservan lo que tenían
        self.client.post(reverse('transicion_eliminar', args=[self.carrera.pk]))
        self.assertFalse(TransicionDictado.objects.filter(transicion__carrera=self.carrera).exists())
        self.assertEqual(self._anos(), ([2, 3, 4, 5], [1]))

    def test_sin_transicion_propone_lo_actual_y_permisos(self):
        otra = Carrera.objects.create(nombre='Sin Transición', codigo='TRA02')
        PlanEstudio.objects.create(carrera=otra, codigo='1/20', duracion_anos=3, dicta_ano_3=False)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('transicion_editar', args=[otra.pk]))
        self.assertContains(resp, 'todavía no hay plan de transición')
        fila = resp.context['filas'][0]
        self.assertEqual([a['n'] for a in fila['columnas'][0]['anos'] if a['marcado']], [1, 2])

        director = User.objects.create_user('dir.tra', password='x')
        director.groups.add(Group.objects.get(name='director'))
        self.client.force_login(director)
        self.assertEqual(self.client.get(reverse('transicion_editar', args=[self.carrera.pk])).status_code, 403)

        self.client.force_login(User.objects.create_superuser('root.tra', 'r@example.com', 'x'))
        self.assertEqual(self.client.get(reverse('admin:horarios_plantransicion_changelist')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:horarios_plantransicion_change',
                                                 args=[self.transicion.pk])).status_code, 200)


class IngresoTests(TestCase):
    def setUp(self):
        from .models import BloqueIngreso
        self.BloqueIngreso = BloqueIngreso
        self.elec = Carrera.objects.create(nombre='Ingeniería Electrónica Ing', codigo='ING01')
        self.comp = Carrera.objects.create(nombre='Ingeniería en Computación Ing', codigo='ING02')
        self.aula = Aula.objects.create(ubicacion='Bloque I', planta='Planta baja', nombre='Aula 36')
        self.admin = User.objects.create_user('admin.ing', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))
        self.coord = User.objects.create_user('coord.ing', password='x')
        self.coord.groups.add(Group.objects.get(name='ingreso'))
        self.director = User.objects.create_user('dir.ing', password='x')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.elec)

    def _post(self, carrera, tipo, filas, **extra):
        datos = {'bloques-TOTAL_FORMS': str(len(filas)), 'bloques-INITIAL_FORMS': '0',
                 'bloques-MIN_NUM_FORMS': '0', 'bloques-MAX_NUM_FORMS': '1000', **extra}
        for i, fila in enumerate(filas):
            datos.update({f'bloques-{i}-{k}': v for k, v in fila.items()})
        return self.client.post(reverse('ingreso_editar', args=[carrera.pk, tipo]), datos)

    def _fila(self, dia='lunes', inicio='08:00', fin='10:00', **aula):
        return {'dia_semana': dia, 'hora_inicio': inicio, 'hora_fin': fin,
                **(aula or {'edificio': 'Bloque I', 'planta': 'Planta baja', 'aula_elegida': str(self.aula.pk)})}

    def test_paginas_publicas(self):
        resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'Ver horarios de ingreso')
        html = resp.content.decode()
        self.assertLess(html.index(reverse('ingreso_publico')), html.index('ING01'))  # por encima de las carreras

        resp = self.client.get(reverse('ingreso_publico'))
        self.assertContains(resp, reverse('ingreso_carrera', args=[self.elec.pk]))
        resp = self.client.get(reverse('ingreso_carrera', args=[self.elec.pk]))
        self.assertContains(resp, 'Día y horario a confirmar')
        self.assertContains(resp, 'todavía no están cargados')

        self.BloqueIngreso.objects.create(carrera=self.elec, tipo='matematica', dia_semana='lunes',
                                          hora_inicio=datetime.time(8), hora_fin=datetime.time(11), aula=self.aula)
        self.BloqueIngreso.objects.create(carrera=self.elec, tipo='taller', dia_semana='viernes',
                                          hora_inicio=datetime.time(14), hora_fin=datetime.time(16))
        resp = self.client.get(reverse('ingreso_carrera', args=[self.elec.pk]))
        self.assertContains(resp, 'Viernes de 14:00 a 16:00')
        self.assertContains(resp, 'Lunes · 08:00–11:00')
        self.assertContains(resp, 'Bloque I – Planta baja – Aula 36')
        self.assertContains(resp, 'cal-block')  # grilla semanal

    def test_coordinacion_carga_matematica_y_copia(self):
        self.client.force_login(self.coord)
        resp = self.client.get(reverse('panel_dashboard'))
        self.assertContains(resp, 'curso de ingreso en Matemática')
        self.assertContains(resp, reverse('ingreso_editar', args=[self.comp.pk, 'matematica']))

        resp = self._post(self.elec, 'matematica', [self._fila(), self._fila(dia='miercoles')],
                          copiar_a=[str(self.comp.pk)])
        self.assertRedirects(resp, reverse('ingreso_panel'))
        for carrera in (self.elec, self.comp):
            bloques = self.BloqueIngreso.objects.filter(carrera=carrera, tipo='matematica')
            self.assertEqual(sorted(b.dia_semana for b in bloques), ['lunes', 'miercoles'])
            self.assertTrue(all(b.aula == self.aula for b in bloques))

        # No puede el taller ni los horarios de materias
        self.assertEqual(self.client.get(reverse('ingreso_editar', args=[self.elec.pk, 'taller'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('horario_materia_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('ingreso_editar', args=[self.elec.pk, 'otro'])).status_code, 404)

    def test_director_carga_un_unico_taller(self):
        self.client.force_login(self.director)
        resp = self.client.get(reverse('panel_dashboard'))
        self.assertContains(resp, 'Taller disciplinar (ingreso)')
        self.assertEqual(self.client.get(reverse('ingreso_editar', args=[self.elec.pk, 'matematica'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('ingreso_editar', args=[self.comp.pk, 'taller'])).status_code, 403)

        resp = self.client.get(reverse('ingreso_editar', args=[self.elec.pk, 'taller']))
        self.assertContains(resp, 'data-max="1"')
        resp = self._post(self.elec, 'taller', [self._fila(dia='viernes', inicio='14:00', fin='16:00')])
        self.assertRedirects(resp, reverse('ingreso_panel'))
        taller = self.BloqueIngreso.objects.get(carrera=self.elec, tipo='taller')
        self.assertEqual(taller.dia_semana, 'viernes')

        # Dos talleres: no
        resp = self._post(self.elec, 'taller', [self._fila(), self._fila(dia='martes')])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.BloqueIngreso.objects.filter(carrera=self.elec, tipo='taller').count(), 1)

        # Hora de fin anterior a la de inicio
        resp = self._post(self.comp, 'taller', [self._fila()])  # carrera ajena: 403
        self.assertEqual(resp.status_code, 403)
        self.client.force_login(self.admin)
        resp = self._post(self.comp, 'taller', [self._fila(inicio='10:00', fin='09:00')])
        self.assertContains(resp, 'posterior a la de inicio')

    def test_un_taller_por_carrera_en_la_base(self):
        from django.db import IntegrityError, transaction
        self.BloqueIngreso.objects.create(carrera=self.elec, tipo='taller', dia_semana='lunes',
                                          hora_inicio=datetime.time(8), hora_fin=datetime.time(9))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.BloqueIngreso.objects.create(carrera=self.elec, tipo='taller', dia_semana='martes',
                                              hora_inicio=datetime.time(8), hora_fin=datetime.time(9))

    def test_aula_propuesta_desde_ingreso_y_vincular(self):
        self.client.force_login(self.coord)
        self._post(self.elec, 'matematica', [self._fila(edificio='Bloque I', planta='Planta baja',
                                                        aula_elegida='__nuevo__', aula_nueva='Aula 36 bis')])
        propuesta = self.BloqueIngreso.objects.get(carrera=self.elec).aula
        self.assertFalse(propuesta.aprobada)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('aula_pendiente_list')), 'Ingreso · Curso de ingreso en Matemática')
        self.client.post(reverse('aula_vincular', args=[propuesta.pk]), {'destino': self.aula.pk})
        self.assertEqual(self.BloqueIngreso.objects.get(carrera=self.elec).aula, self.aula)

    def test_alta_de_usuario_de_coordinacion(self):
        self.client.force_login(self.admin)
        resp = self.client.post(reverse('usuario_create'), {
            'username': 'coordinadora', 'email': 'coord@example.com', 'password1': 'Clave-Ingreso-2026',
            'password2': 'Clave-Ingreso-2026', 'rol': 'ingreso',
        })
        self.assertRedirects(resp, reverse('usuario_list'))
        u = User.objects.get(username='coordinadora')
        self.assertEqual(list(u.groups.values_list('name', flat=True)), ['ingreso'])
        self.assertContains(self.client.get(reverse('usuario_list')), 'coordinación de ingreso')
        resp = self.client.get(reverse('usuario_edit', args=[u.pk]))
        self.assertEqual(resp.context['form']['rol'].value(), 'ingreso')
        self.client.force_login(User.objects.create_superuser('root.ing', 'r@example.com', 'x'))
        self.assertEqual(self.client.get(reverse('admin:horarios_bloqueingreso_changelist')).status_code, 200)


class ConsultasIngresoTests(TestCase):
    def setUp(self):
        from .models import ConsultaIngreso
        self.ConsultaIngreso = ConsultaIngreso
        self.c1 = Carrera.objects.create(nombre='Carrera Consultas Uno', codigo='CON01')
        self.c2 = Carrera.objects.create(nombre='Carrera Consultas Dos', codigo='CON02')
        self.a1 = Aula.objects.create(ubicacion='Bloque I', planta='Planta baja', nombre='Aula 36')
        self.a2 = Aula.objects.create(ubicacion='Bloque II', planta='Planta baja', nombre='Aula 51')
        self.coord = User.objects.create_user('coord.con', password='x')
        self.coord.groups.add(Group.objects.get(name='ingreso'))
        self.director = User.objects.create_user('dir.con', password='x')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.c1)
        self.admin = User.objects.create_user('admin.con', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))

    def test_coordinacion_carga_y_se_ve_en_todas_las_carreras(self):
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(reverse('panel_dashboard')), reverse('consulta_list'))
        resp = self.client.get(reverse('consulta_crear'))
        self.assertContains(resp, 'Bloque II')  # aulas agrupadas por edificio
        resp = self.client.post(reverse('consulta_crear'), {
            'dia_semana': 'martes', 'hora_inicio': '17:00', 'hora_fin': '19:00',
            'aulas': [self.a1.pk, self.a2.pk],
        })
        self.assertRedirects(resp, reverse('consulta_list'))
        consulta = self.ConsultaIngreso.objects.get()
        self.assertEqual(set(consulta.aulas.all()), {self.a1, self.a2})

        for carrera in (self.c1, self.c2):  # la misma consulta en el ingreso de cada carrera
            resp = self.client.get(reverse('ingreso_carrera', args=[carrera.pk]))
            self.assertContains(resp, 'Martes · 17:00–19:00')
            self.assertContains(resp, 'Bloque I – Planta baja – Aula 36')
            self.assertContains(resp, 'Bloque II – Planta baja – Aula 51')
            self.assertContains(resp, 'Clase de consulta')  # también en la grilla semanal
            self.assertContains(resp, '<i class="bi bi-door-open"></i>Aula 51</div>')

        # Editar: dejar una sola aula
        self.client.post(reverse('consulta_editar', args=[consulta.pk]), {
            'dia_semana': 'martes', 'hora_inicio': '17:00', 'hora_fin': '19:00', 'aulas': [self.a2.pk]})
        self.assertEqual(list(consulta.aulas.all()), [self.a2])

        # Horario inválido
        resp = self.client.post(reverse('consulta_crear'), {
            'dia_semana': 'lunes', 'hora_inicio': '19:00', 'hora_fin': '18:00'})
        self.assertContains(resp, 'posterior a la de inicio')

        # Eliminar
        self.client.post(reverse('consulta_eliminar', args=[consulta.pk]))
        self.assertFalse(self.ConsultaIngreso.objects.exists())

    def test_aula_nueva_queda_pendiente_y_se_vincula(self):
        self.client.force_login(self.coord)
        self.client.post(reverse('consulta_crear'), {
            'dia_semana': 'jueves', 'hora_inicio': '10:00', 'hora_fin': '12:00', 'aulas': [self.a1.pk],
            'aula_nueva_edificio': 'bloque ii', 'aula_nueva_planta': 'Planta baja', 'aula_nueva_nombre': 'Aula 52',
        })
        consulta = self.ConsultaIngreso.objects.get()
        nueva = consulta.aulas.get(nombre='Aula 52')
        self.assertEqual(nueva.ubicacion, 'Bloque II')  # se escribe como el edificio existente
        self.assertFalse(nueva.aprobada)

        # Faltando el nombre del aula nueva, no guarda
        resp = self.client.post(reverse('consulta_crear'), {
            'dia_semana': 'jueves', 'hora_inicio': '10:00', 'hora_fin': '12:00', 'aula_nueva_edificio': 'X'})
        self.assertContains(resp, 'Escribí el nombre del aula nueva')

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('aula_pendiente_list')), '(todas las carreras)')
        self.client.post(reverse('aula_vincular', args=[nueva.pk]), {'destino': self.a2.pk})
        self.assertEqual(set(consulta.aulas.all()), {self.a1, self.a2})

    def test_permisos(self):
        consulta = self.ConsultaIngreso.objects.create(dia_semana='lunes', hora_inicio=datetime.time(9),
                                                       hora_fin=datetime.time(10))
        self.client.force_login(self.director)
        for url in (reverse('consulta_list'), reverse('consulta_crear'),
                    reverse('consulta_editar', args=[consulta.pk])):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(reverse('consulta_eliminar', args=[consulta.pk])).status_code, 403)
        self.assertTrue(self.ConsultaIngreso.objects.exists())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('consulta_list')).status_code, 200)
        self.client.force_login(User.objects.create_superuser('root.con', 'r@example.com', 'x'))
        self.assertEqual(self.client.get(reverse('admin:horarios_consultaingreso_changelist')).status_code, 200)


class CalendarioAulaVisibleTests(TestCase):
    def test_el_aula_se_ve_en_su_propia_linea(self):
        carrera = Carrera.objects.create(nombre='Carrera Calendario', codigo='CAL01')
        aula = Aula.objects.create(ubicacion='Bloque I', planta='Planta baja', nombre='Aula 36')
        corta = Aula.objects.create(ubicacion='Bloque IV', planta='', nombre='Aula 7')
        for nombre, aula_b, inicio, fin in (('Larga', aula, datetime.time(8), datetime.time(10)),
                                            ('Corta', corta, datetime.time(14), datetime.time(14, 30))):
            m = Materia.objects.create(plan=_plan(carrera), nombre=nombre, ano=1, cuatrimestre=1)
            h = Horario.objects.create(materia=m, primer_dia_actividades=datetime.date(2026, 3, 9))
            HorarioBloque.objects.create(horario=h, dia_semana='lunes', hora_inicio=inicio, hora_fin=fin, aula=aula_b)
        resp = self.client.get(reverse('carrera_detail', args=[carrera.pk]), {'ano': 1})
        html = resp.content.decode()
        self.assertIn('<div class="cal-block-aula"><i class="bi bi-door-open"></i>Aula 36</div>', html)
        self.assertIn('<div class="cal-block-lugar">Bloque I · Planta baja</div>', html)
        self.assertIn('14:00–14:30 · <strong>Aula 7</strong>', html)  # bloque corto: al lado del horario
        self.assertIn('Bloque I – Planta baja – Aula 36', html)       # completo al pasar el mouse


class PantallasTelevisorTests(TestCase):
    def setUp(self):
        from .models import BloqueIngreso
        self.c1 = Carrera.objects.create(nombre='Tecnicatura Universitaria en Pantallas', codigo='TV01')
        self.c2 = Carrera.objects.create(nombre='Licenciatura en Ciencias de Pantallas', codigo='TV02')
        aula = Aula.objects.create(ubicacion='Bloque IV', planta='Planta baja', nombre='Aula 30')
        for dia in ('lunes', 'miercoles'):
            BloqueIngreso.objects.create(carrera=self.c1, tipo='matematica', dia_semana=dia,
                                         hora_inicio=datetime.time(8), hora_fin=datetime.time(10), aula=aula)
        self.coord = User.objects.create_user('coord.tv', password='x')
        self.coord.groups.add(Group.objects.get(name='ingreso'))

    def test_filas_y_reparto(self):
        from .pantallas import abreviar_carrera, filas_matematica, paginar, titulo_por_defecto
        grupos = {g[0]['carrera']: g for g in filas_matematica()}
        self.assertEqual([f['dia'] for f in grupos[self.c1.nombre]], ['LUNES', 'MIÉRCOLES'])
        self.assertEqual(grupos[self.c1.nombre][0]['horario'], '08:00 – 10:00')
        self.assertEqual(grupos[self.c2.nombre][0]['horario'], 'A CONFIRMAR')
        self.assertEqual(abreviar_carrera('Tecnicatura Universitaria en Web'), 'Tec. Univ. en Web')
        self.assertEqual(abreviar_carrera('Licenciatura en Ciencias Geológicas'), 'Lic. en Cs. Geológicas')

        # Reparto parejo sin partir carreras: 5 carreras de 3 filas con 11 por pantalla → 2 pantallas (9 y 6)
        grupos = [[{'carrera': str(i)}] * 3 for i in range(5)]
        paginas = paginar(grupos, por_pantalla=11)
        self.assertEqual([len(p) for p in paginas], [9, 6])
        for pagina in paginas:  # ninguna carrera queda partida
            nombres = [f['carrera'] for f in pagina]
            self.assertTrue(all(nombres.count(n) == 3 for n in set(nombres)))
        self.assertEqual(paginar([], por_pantalla=11), [[]])
        self.assertEqual(titulo_por_defecto(datetime.date(2026, 12, 18)), 'Ingreso 2027')
        self.assertEqual(titulo_por_defecto(datetime.date(2027, 2, 1)), 'Ingreso 2027')

    def test_imagenes_y_zip(self):
        from PIL import Image
        from .pantallas import generar_pantallas
        imgs = generar_pantallas('Ingreso 2027')
        self.assertTrue(imgs)
        self.assertTrue(all(im.size == (1920, 1080) for im in imgs))

        self.client.force_login(self.coord)
        resp = self.client.get(reverse('ingreso_pantallas'), {'titulo': 'Ingreso 2027'})
        self.assertContains(resp, 'Descargar para el pendrive')
        resp = self.client.get(reverse('ingreso_pantalla_imagen', args=[1]), {'titulo': 'Ingreso 2027'})
        self.assertEqual(resp['Content-Type'], 'image/jpeg')
        self.assertEqual(Image.open(io.BytesIO(resp.content)).size, (1920, 1080))
        self.assertEqual(self.client.get(reverse('ingreso_pantalla_imagen', args=[99])).status_code, 404)

        resp = self.client.get(reverse('ingreso_pantallas_zip'), {'titulo': 'Ingreso 2027'})
        self.assertIn('pantallas_ingreso-2027.zip', resp['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            nombres = zf.namelist()
            self.assertEqual(nombres, [f'ingreso_{i:02d}.jpg' for i in range(1, len(nombres) + 1)])
            self.assertEqual(Image.open(io.BytesIO(zf.read(nombres[0]))).size, (1920, 1080))

    def test_permisos(self):
        director = User.objects.create_user('dir.tv', password='x')
        director.groups.add(Group.objects.get(name='director'))
        self.client.force_login(director)
        for url in (reverse('ingreso_pantallas'), reverse('ingreso_pantalla_imagen', args=[1]),
                    reverse('ingreso_pantallas_zip')):
            self.assertEqual(self.client.get(url).status_code, 403, url)


class PantallasPrimerAnioTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Licenciatura en Ciencias de Pantallas', codigo='PA01')
        self.viejo = PlanEstudio.objects.create(carrera=self.carrera, codigo='1/10', dicta_ano_1=False)
        self.nuevo = PlanEstudio.objects.create(carrera=self.carrera, codigo='2/25')
        aula = Aula.objects.create(ubicacion='Bloque I', planta='Planta baja', nombre='Aula 36')

        def materia(plan, nombre, ano, cuatri, bloques=()):
            m = Materia.objects.create(plan=plan, nombre=nombre, ano=ano, cuatrimestre=cuatri)
            if bloques:
                h = Horario.objects.create(materia=m, primer_dia_actividades=datetime.date(2027, 3, 9))
                for dia, hora in bloques:
                    HorarioBloque.objects.create(horario=h, dia_semana=dia, hora_inicio=datetime.time(hora),
                                                 hora_fin=datetime.time(hora + 2), aula=aula)
            return m

        materia(self.nuevo, 'Cálculo I', 1, 1, [('miercoles', 10), ('lunes', 8)])
        materia(self.nuevo, 'Álgebra I', 1, 1, [('lunes', 14)])
        materia(self.nuevo, 'Inglés', 1, 3)                       # anual sin horario
        materia(self.nuevo, 'Física I', 1, 2, [('martes', 8)])   # 2° cuatrimestre: no va
        materia(self.nuevo, 'Análisis II', 2, 1, [('jueves', 8)])  # 2° año: no va
        materia(self.viejo, 'Del Plan Viejo', 1, 1, [('viernes', 8)])  # plan que no dicta 1°: no va
        self.coord = User.objects.create_user('coord.pa', password='x')
        self.coord.groups.add(Group.objects.get(name='ingreso'))

    def test_semana_de_primer_anio(self):
        from .pantallas import filas_primer_anio
        grupos = [g for g in filas_primer_anio() if g[0]['titulo'].startswith('Lic. en Cs. de Pantallas')]
        self.assertEqual(len(grupos), 1)
        filas = grupos[0]
        self.assertEqual(filas[0], {'titulo': 'Lic. en Cs. de Pantallas'})
        datos = [(f['principal'], f['horario'], f['materia']) for f in filas[1:]]
        self.assertEqual(datos, [
            ('LUNES', '08:00 – 10:00', 'Cálculo I'),
            ('LUNES', '14:00 – 16:00', 'Álgebra I'),
            ('MIÉRCOLES', '10:00 – 12:00', 'Cálculo I'),
            (' ', 'A CONFIRMAR', 'Inglés (anual)'),
        ])

        # Si los dos planes dictan 1° año, cada uno va con su título
        PlanEstudio.objects.filter(pk=self.viejo.pk).update(dicta_ano_1=True)
        titulos = [g[0]['titulo'] for g in filas_primer_anio() if 'Pantallas' in g[0]['titulo']]
        self.assertEqual(sorted(titulos), ['Lic. en Cs. de Pantallas · Plan 1/10', 'Lic. en Cs. de Pantallas · Plan 2/25'])

    def test_panel_y_zip(self):
        from .pantallas import titulo_por_defecto
        self.assertEqual(titulo_por_defecto(datetime.date(2026, 12, 18), contenido='primer_anio'),
                         '1° año · 1° cuatrimestre 2027')
        self.client.force_login(self.coord)
        resp = self.client.get(reverse('ingreso_pantallas'), {'contenido': 'primer_anio'})
        self.assertContains(resp, '1° año – 1° cuatrimestre')
        self.assertContains(resp, 'primer_anio_01.jpg')
        self.assertEqual(resp.context['contenido'], 'primer_anio')

        resp = self.client.get(reverse('ingreso_pantallas_zip'), {'contenido': 'primer_anio'})
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            self.assertTrue(zf.namelist()[0].startswith('primer_anio_01'))
        resp = self.client.get(reverse('ingreso_pantalla_imagen', args=[1]), {'contenido': 'primer_anio'})
        self.assertEqual(resp['Content-Type'], 'image/jpeg')

        # Un contenido desconocido vuelve al del ingreso
        resp = self.client.get(reverse('ingreso_pantallas'), {'contenido': 'otro'})
        self.assertEqual(resp.context['contenido'], 'ingreso')


class DuracionPorPlanTests(TestCase):
    """Fotografía: plan viejo de 3 años y plan nuevo de 2."""

    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Tecnicatura Universitaria en Fotografía Test', codigo='FOT01')
        self.viejo = PlanEstudio.objects.create(carrera=self.carrera, codigo='15/15', duracion_anos=3)
        self.nuevo = PlanEstudio.objects.create(carrera=self.carrera, codigo='', duracion_anos=2,
                                                dicta_ano_1=False, dicta_ano_2=False)
        self.carrera.plan_por_defecto = self.viejo
        self.carrera.save()
        Materia.objects.create(plan=self.nuevo, nombre='Historia', ano=1, cuatrimestre=3)
        self.admin = User.objects.create_user('admin.dur', password='x')
        self.admin.groups.add(Group.objects.get(name='admin'))

    def test_duracion_de_la_carrera_sale_de_sus_planes(self):
        self.assertEqual(self.carrera.duracion_maxima, 3)
        self.assertEqual(self.carrera.duracion_texto, '2 a 3 años')
        self.assertEqual(self.viejo.anos_dictados, [1, 2, 3])
        PlanEstudio.objects.filter(pk=self.nuevo.pk).update(dicta_ano_3=True)  # año que el plan no tiene
        self.nuevo.refresh_from_db()
        self.assertEqual(self.nuevo.anos_dictados, [])
        self.assertContains(self.client.get(reverse('home')), '2 a 3 años')

    def test_pagina_del_plan_muestra_solo_sus_anios(self):
        url = reverse('plan_estudio', args=[self.carrera.pk])
        resp = self.client.get(url, {'plan': self.nuevo.pk})
        self.assertEqual([a['numero'] for a in resp.context['anos']], [1, 2])
        self.assertContains(resp, '2 años')
        resp = self.client.get(url, {'plan': self.viejo.pk})
        self.assertEqual([a['numero'] for a in resp.context['anos']], [1, 2, 3])

    def test_plan_de_transicion_sin_tercer_anio_en_el_plan_nuevo(self):
        self.client.force_login(self.admin)
        url = reverse('transicion_editar', args=[self.carrera.pk])
        resp = self.client.get(url)
        columnas = {c['plan'].pk: [a['n'] for a in c['anos']] for c in resp.context['filas'][0]['columnas']}
        self.assertEqual(columnas, {self.viejo.pk: [1, 2, 3], self.nuevo.pk: [1, 2]})
        self.assertNotContains(resp, f'name="dicta_0_{self.nuevo.pk}" value="3"')
        self.assertEqual(resp.context['config_js']['planes'],
                         [{'id': self.nuevo.pk, 'duracion': 2}, {'id': self.viejo.pk, 'duracion': 3}])

        # Un 3° año enviado para el plan nuevo se ignora
        self.client.post(url, {'fila': ['a'], 'anio_a': '2027',
                               f'dicta_a_{self.viejo.pk}': ['2', '3'], f'dicta_a_{self.nuevo.pk}': ['1', '3']})
        from .models import TransicionDictado
        celda = TransicionDictado.objects.get(plan=self.nuevo, anio=2027)
        self.assertEqual(celda.anos, [1])

    def test_formularios(self):
        self.client.force_login(self.admin)
        # El formulario del plan: duración editable y los años de más se desmarcan
        resp = self.client.post(reverse('plan_edit', args=[self.nuevo.pk]), {
            'codigo': '3/26', 'duracion_anos': 2, 'dicta_ano_1': 'on', 'dicta_ano_3': 'on', 'dicta_ano_5': 'on'})
        self.assertEqual(resp.status_code, 302)
        self.nuevo.refresh_from_db()
        self.assertEqual((self.nuevo.codigo, self.nuevo.duracion_anos), ('3/26', 2))
        self.assertEqual([n for n in range(1, 6) if self.nuevo.dicta(n)], [1])

        # Alta de carrera: el plan inicial toma la duración elegida
        resp = self.client.get(reverse('carrera_create'))
        self.assertIn('duracion_plan', resp.context['form'].fields)
        self.client.post(reverse('carrera_create'), {'nombre': 'Carrera de Dos Años', 'codigo': 'DOS01', 'duracion_plan': 2})
        self.assertEqual(Carrera.objects.get(codigo='DOS01').planes.get().duracion_anos, 2)
        self.assertNotIn('duracion_plan', self.client.get(
            reverse('carrera_edit', args=[self.carrera.pk])).context['form'].fields)


class GrillaSemanalTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Ingeniería en Informática Grilla', codigo='GRI01')
        self.plan = _plan(self.carrera)
        self.aulas = [Aula.objects.create(ubicacion='Bloque IV', planta='Planta baja', nombre=f'Aula {n}')
                      for n in (30, 31, 32)]

    def _horario(self, nombre, bloques):
        m = Materia.objects.create(plan=self.plan, nombre=nombre, ano=1, cuatrimestre=1)
        h = Horario.objects.create(materia=m, primer_dia_actividades=datetime.date(2027, 3, 9))
        for dia, inicio, fin, aula in bloques:
            HorarioBloque.objects.create(horario=h, dia_semana=dia, hora_inicio=inicio, hora_fin=fin, aula=aula)

    def _bloques_lunes(self, resp):
        return next(d for d in resp.context['columnas'][0]['horarios_agrupados'] if d['dia'] == 'lunes')['bloques']

    def test_rango_de_8_a_20_y_se_estira(self):
        self._horario('Álgebra', [('lunes', datetime.time(10), datetime.time(12), self.aulas[0])])
        url = reverse('carrera_detail', args=[self.carrera.pk])
        etiquetas = [t['label'] for t in self.client.get(url, {'ano': 1}).context['time_labels']]
        self.assertEqual((etiquetas[0], etiquetas[-1]), ('08:00', '20:00'))

        self._horario('Física', [('martes', datetime.time(7), datetime.time(9), None),
                                 ('jueves', datetime.time(20), datetime.time(22), None)])
        etiquetas = [t['label'] for t in self.client.get(url, {'ano': 1}).context['time_labels']]
        self.assertEqual((etiquetas[0], etiquetas[-1]), ('07:00', '22:00'))

    def test_comisiones_en_un_bloque_y_superpuestas_lado_a_lado(self):
        # Misma materia, mismo horario, tres aulas: un solo bloque con las tres
        self._horario('Matemática', [('lunes', datetime.time(8), datetime.time(10), a) for a in self.aulas])
        # Otra materia superpuesta: va al lado
        self._horario('Química', [('lunes', datetime.time(9), datetime.time(11), None)])
        resp = self.client.get(reverse('carrera_detail', args=[self.carrera.pk]), {'ano': 1})
        bloques = self._bloques_lunes(resp)
        self.assertEqual([b['materia'] for b in bloques], ['Matemática', 'Química'])
        mate = bloques[0]
        self.assertEqual([a.nombre for a in mate['aulas']], ['Aula 30', 'Aula 31', 'Aula 32'])
        self.assertEqual(mate['lugar'], 'Bloque IV · Planta baja')
        self.assertEqual([(b['carriles'], b['izq'], b['ancho']) for b in bloques],
                         [(2, '0.000', '50.000'), (2, '50.000', '50.000')])
        html = resp.content.decode()
        for n in (30, 31, 32):
            self.assertIn(f'<i class="bi bi-door-open"></i>Aula {n}</div>', html)
        self.assertIn('left:calc(50.000% + 2px)', html)  # con punto aunque el idioma sea es-ar

    def test_ingreso_con_tres_comisiones(self):
        from .models import BloqueIngreso
        for aula in self.aulas:
            BloqueIngreso.objects.create(carrera=self.carrera, tipo='matematica', dia_semana='lunes',
                                         hora_inicio=datetime.time(8), hora_fin=datetime.time(10), aula=aula)
        resp = self.client.get(reverse('ingreso_carrera', args=[self.carrera.pk]))
        self.assertContains(resp, '3 comisiones, elegí una')
        self.assertEqual(len(resp.context['matematica']), 1)
        lunes = next(d for d in resp.context['calendario']['dias'] if d['dia'] == 'lunes')['bloques']
        self.assertEqual(len(lunes), 1)
        self.assertEqual(len(lunes[0]['aulas']), 3)
        self.assertEqual(lunes[0]['carriles'], 1)
        for n in (30, 31, 32):
            self.assertContains(resp, f'<i class="bi bi-door-open"></i>Aula {n}</div>')

    def test_calendario_del_aula(self):
        url = reverse('aula_detail', args=[self.aulas[0].pk])
        self.assertContains(self.client.get(url), 'No hay horarios cargados')  # sin bloques: aviso, no grilla vacía
        self._horario('Matemática', [('lunes', datetime.time(8), datetime.time(10), self.aulas[0])])
        resp = self.client.get(url)
        self.assertContains(resp, 'Matemática')
        self.assertEqual(resp.context['time_labels'][-1]['label'], '20:00')


class PantallasComisionesTests(TestCase):
    def test_tres_comisiones_en_una_fila(self):
        from PIL import Image, ImageDraw
        from .models import BloqueIngreso
        from .pantallas import _fuente, _texto_aula, filas_matematica
        carrera = Carrera.objects.create(nombre='Ingeniería en Informática TV', codigo='ITV01')
        aulas = [Aula.objects.create(ubicacion='Bloque II', planta='Planta baja', nombre=f'Aula {n}') for n in (51, 57, 58)]
        for aula in aulas:
            BloqueIngreso.objects.create(carrera=carrera, tipo='matematica', dia_semana='lunes',
                                         hora_inicio=datetime.time(10, 30), hora_fin=datetime.time(13), aula=aula)
        filas = next(g for g in filas_matematica() if g[0]['carrera'] == carrera.nombre)
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]['horario'], '10:30 – 13:00')
        d = ImageDraw.Draw(Image.new('RGB', (10, 10)))
        self.assertEqual(_texto_aula(d, filas[0]['aula'], _fuente(30), 600), 'Aulas 51 / 57 / 58 · Bloque II')
        self.assertEqual(_texto_aula(d, filas[0]['aula'], _fuente(30), 300), 'Aulas 51 / 57 / 58')


class DocenteResponsableTests(TestCase):
    def setUp(self):
        self.carrera = Carrera.objects.create(nombre='Carrera Docentes', codigo='DOC01')
        self.materia = Materia.objects.create(plan=_plan(self.carrera), nombre='Álgebra I', ano=1, cuatrimestre=1)
        self.director = User.objects.create_user('dir.doc', password='x')
        self.director.groups.add(Group.objects.get(name='director'))
        DirectorCarrera.objects.create(usuario=self.director, carrera=self.carrera)
        self.url = reverse('horario_editar', args=[self.materia.pk])

    def _post(self, **extra):
        datos = {
            'primer_dia_actividades': '2027-03-09',
            'bloques-TOTAL_FORMS': '1', 'bloques-INITIAL_FORMS': '0',
            'bloques-MIN_NUM_FORMS': '1', 'bloques-MAX_NUM_FORMS': '1000',
            'bloques-0-dia_semana': 'lunes', 'bloques-0-hora_inicio': '08:00', 'bloques-0-hora_fin': '12:00',
            **extra,
        }
        return self.client.post(self.url, datos)

    def test_director_carga_docente_y_email_con_el_horario(self):
        self.client.force_login(self.director)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Docente responsable')
        self.assertContains(resp, 'Email de contacto del docente')

        resp = self._post(docente_nombre='  Ana   Pérez ', docente_email='Ana.Perez@Example.com')
        self.assertEqual(resp.status_code, 302)
        self.materia.refresh_from_db()
        self.assertEqual((self.materia.docente_nombre, self.materia.docente_email), ('Ana Pérez', 'ana.perez@example.com'))

        # Al volver a editar, el formulario los trae cargados
        resp = self.client.get(self.url)
        self.assertEqual(resp.context['form']['docente_nombre'].value(), 'Ana Pérez')

        # Email inválido: no guarda nada
        resp = self._post(docente_nombre='Otro', docente_email='no-es-un-email')
        self.assertEqual(resp.status_code, 200)
        self.materia.refresh_from_db()
        self.assertEqual(self.materia.docente_nombre, 'Ana Pérez')

    def test_se_ve_en_el_calendario_publico(self):
        self.client.force_login(self.director)
        self._post(docente_nombre='Ana Pérez', docente_email='ana@example.com')
        self.client.logout()
        resp = self.client.get(reverse('carrera_detail', args=[self.carrera.pk]), {'ano': 1})
        self.assertContains(resp, 'Docentes responsables e inicio de actividades')
        self.assertContains(resp, 'href="mailto:ana@example.com"')
        self.assertContains(resp, '<div class="cal-block-meta">Ana Pérez</div>')  # en el bloque (4 h: hay lugar)
        self.assertContains(resp, '— Ana Pérez (ana@example.com)')                # al pasar el mouse

        # También en el Excel por carrera
        admin = User.objects.create_user('admin.doc', password='x')
        admin.groups.add(Group.objects.get(name='admin'))
        self.client.force_login(admin)
        resp = self.client.get(reverse('reporte_horarios_carrera_excel', args=[self.carrera.pk]))
        ws = openpyxl.load_workbook(io.BytesIO(resp.content))['1° Año']
        encabezados = [c.value for c in ws[1]]
        fila = [c.value for c in ws[2]]
        self.assertEqual(fila[encabezados.index('Docente')], 'Ana Pérez')
        self.assertEqual(fila[encabezados.index('Email del docente')], 'ana@example.com')
