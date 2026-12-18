from functools import wraps
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.db.models import Q


def admin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if request.user.is_superuser or request.user.groups.filter(name='admin').exists():
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("No tenés permisos para acceder a esta sección.")
    return wrapper


def editor_or_admin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if (
            request.user.is_superuser
            or request.user.groups.filter(name__in=['admin', 'editor', 'manager', 'director']).exists()
        ):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("No tenés permisos para acceder a esta sección.")
    return wrapper


def manager_or_admin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if (
            request.user.is_superuser
            or request.user.groups.filter(name__in=['admin', 'manager']).exists()
        ):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("No tenés permisos para acceder a esta sección.")
    return wrapper


def is_admin(user):
    return user.is_superuser or user.groups.filter(name='admin').exists()


def is_manager_or_admin(user):
    return user.is_superuser or user.groups.filter(name__in=['admin', 'manager']).exists()


def is_editor(user):
    return user.groups.filter(name='editor').exists()


def is_director(user):
    return user.groups.filter(name='director').exists()


def filtro_materias_editables(user):
    """Q sobre Materia con lo que un usuario no admin puede editar:
    sus materias asignadas y todas las de los planes de las carreras que dirige."""
    q = Q(asignaciones__usuario=user)
    if is_director(user):
        q |= Q(plan__carrera__directores__usuario=user)
    return q


def puede_editar_materia(user, materia):
    """¿Puede el usuario crear/editar/eliminar el horario de esta materia?"""
    if is_admin(user):
        return True
    if materia.asignaciones.filter(usuario=user).exists():
        return True
    # Director: cualquier materia de cualquier plan de su carrera
    return is_director(user) and materia.plan.carrera.directores.filter(usuario=user).exists()
