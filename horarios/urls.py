from django.urls import path
from . import views

urlpatterns = [
    # Públicas
    path('', views.home, name='home'),
    path('carrera/<int:pk>/', views.carrera_detail, name='carrera_detail'),
    path('carrera/<int:pk>/plan/', views.plan_estudio, name='plan_estudio'),
    path('aulas/', views.aula_list, name='aula_list'),
    path('ingreso/', views.ingreso_publico, name='ingreso_publico'),
    path('ingreso/<int:pk>/', views.ingreso_carrera, name='ingreso_carrera'),
    path('aulas/<int:pk>/', views.aula_detail, name='aula_detail'),

    # Panel dashboard
    path('panel/', views.panel_dashboard, name='panel_dashboard'),

    # Horarios: lista de materias + edición por materia
    path('panel/horarios/', views.horario_materia_list, name='horario_materia_list'),
    path('panel/horarios/materia/<int:materia_pk>/', views.horario_editar, name='horario_editar'),
    path('panel/horarios/materia/<int:materia_pk>/eliminar/', views.horario_eliminar, name='horario_eliminar'),

    # Carreras (solo admin)
    path('panel/carreras/', views.carrera_list_panel, name='carrera_list_panel'),
    path('panel/carreras/nueva/', views.carrera_create, name='carrera_create'),
    path('panel/carreras/<int:pk>/editar/', views.carrera_edit, name='carrera_edit'),
    path('panel/carreras/<int:pk>/eliminar/', views.carrera_delete, name='carrera_delete'),
    path('panel/carreras/<int:pk>/transicion/', views.transicion_editar, name='transicion_editar'),
    path('panel/carreras/<int:pk>/transicion/eliminar/', views.transicion_eliminar, name='transicion_eliminar'),

    # Materias (solo admin)
    path('panel/materias/', views.materia_list_panel, name='materia_list_panel'),
    path('panel/materias/nueva/', views.materia_create, name='materia_create'),
    path('panel/materias/<int:pk>/editar/', views.materia_edit, name='materia_edit'),
    path('panel/materias/<int:pk>/eliminar/', views.materia_delete, name='materia_delete'),

    # Ingreso: curso de Matemática (Coordinación de ingreso) y taller disciplinar (directores)
    path('panel/ingreso/', views.ingreso_panel, name='ingreso_panel'),
    path('panel/ingreso/pantallas/', views.ingreso_pantallas, name='ingreso_pantallas'),
    path('panel/ingreso/pantallas/<int:numero>.jpg', views.ingreso_pantalla_imagen, name='ingreso_pantalla_imagen'),
    path('panel/ingreso/pantallas/descargar/', views.ingreso_pantallas_zip, name='ingreso_pantallas_zip'),
    path('panel/ingreso/consultas/', views.consulta_list, name='consulta_list'),
    path('panel/ingreso/consultas/nueva/', views.consulta_crear, name='consulta_crear'),
    path('panel/ingreso/consultas/<int:pk>/editar/', views.consulta_editar, name='consulta_editar'),
    path('panel/ingreso/consultas/<int:pk>/eliminar/', views.consulta_eliminar, name='consulta_eliminar'),
    path('panel/ingreso/<int:pk>/<str:tipo>/', views.ingreso_editar, name='ingreso_editar'),

    # Planes de estudios (solo admin)
    path('panel/planes/', views.plan_list_panel, name='plan_list_panel'),
    path('panel/planes/nuevo/', views.plan_create, name='plan_create'),
    path('panel/planes/<int:pk>/editar/', views.plan_edit, name='plan_edit'),
    path('panel/planes/<int:pk>/eliminar/', views.plan_delete, name='plan_delete'),

    # Usuarios (solo admin)
    path('panel/usuarios/', views.usuario_list, name='usuario_list'),
    path('panel/usuarios/nuevo/', views.usuario_create, name='usuario_create'),
    path('panel/usuarios/<int:pk>/editar/', views.usuario_edit, name='usuario_edit'),
    path('panel/usuarios/<int:pk>/eliminar/', views.usuario_delete, name='usuario_delete'),

    # Aulas (solo admin)
    path('panel/aulas/', views.aula_panel_list, name='aula_panel_list'),
    path('panel/aulas/nueva/', views.aula_panel_create, name='aula_panel_create'),
    path('panel/aulas/<int:pk>/editar/', views.aula_panel_edit, name='aula_panel_edit'),
    path('panel/aulas/<int:pk>/eliminar/', views.aula_panel_delete, name='aula_panel_delete'),
    path('panel/aulas/pendientes/', views.aula_pendiente_list, name='aula_pendiente_list'),
    path('panel/aulas/<int:pk>/aceptar/', views.aula_aceptar, name='aula_aceptar'),
    path('panel/aulas/<int:pk>/vincular/', views.aula_vincular, name='aula_vincular'),

    # Reportes (solo admin)
    path('panel/reportes/', views.reporte_index, name='reporte_index'),
    path('panel/reportes/sin-horario/', views.reporte_sin_horario, name='reporte_sin_horario'),
    path('panel/reportes/sin-horario/excel/', views.reporte_sin_horario_excel, name='reporte_sin_horario_excel'),
    path('panel/reportes/sin-horario/pdf/', views.reporte_sin_horario_pdf, name='reporte_sin_horario_pdf'),
    path('panel/reportes/aulas/', views.reporte_aulas, name='reporte_aulas'),
    path('panel/reportes/aulas/excel/', views.reporte_aulas_excel, name='reporte_aulas_excel'),
    path('panel/reportes/aulas/pdf/', views.reporte_aulas_pdf, name='reporte_aulas_pdf'),
    path('panel/reportes/conflictos/', views.reporte_conflictos, name='reporte_conflictos'),
    path('panel/reportes/conflictos/excel/', views.reporte_conflictos_excel, name='reporte_conflictos_excel'),
    path('panel/reportes/conflictos/pdf/', views.reporte_conflictos_pdf, name='reporte_conflictos_pdf'),

    # Exportación de horarios por carrera (solo admin)
    path('panel/reportes/horarios/zip/', views.reporte_horarios_todas_zip, name='reporte_horarios_todas_zip'),
    path('panel/reportes/horarios/carrera/<int:pk>/excel/', views.reporte_horarios_carrera_excel, name='reporte_horarios_carrera_excel'),
]
