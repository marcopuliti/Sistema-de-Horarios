from functools import wraps
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required

# Roles: superusuario o grupo "admin" (todo), grupo "director" (horarios y taller disciplinar de
# sus carreras) y grupo "ingreso" (Coordinación de ingreso: curso de Matemática de todas las carreras).


def admin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if is_admin(request.user):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("No tenés permisos para acceder a esta sección.")
    return wrapper


def director_or_admin_required(view_func):
    """Cualquier usuario del panel: admin o director de carrera."""
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if is_admin(request.user) or is_director(request.user):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("No tenés permisos para acceder a esta sección.")
    return wrapper


def panel_required(view_func):
    """Cualquier usuario del panel: admin, director o Coordinación de ingreso."""
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if is_admin(request.user) or is_director(request.user) or is_coordinador_ingreso(request.user):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("No tenés permisos para acceder a esta sección.")
    return wrapper


def is_admin(user):
    return user.is_superuser or user.groups.filter(name='admin').exists()


def is_director(user):
    return user.groups.filter(name='director').exists()


def filtro_materias_editables(user):
    """Q sobre Materia con lo que un director puede editar: todas las materias de todos
    los planes de las carreras que dirige."""
    from django.db.models import Q
    if not is_director(user):
        return Q(pk__in=[])
    return Q(plan__carrera__directores__usuario=user)


def puede_editar_materia(user, materia):
    """¿Puede el usuario crear/editar/eliminar el horario de esta materia?"""
    if is_admin(user):
        return True
    # Director: cualquier materia de cualquier plan de su carrera
    return is_director(user) and materia.plan.carrera.directores.filter(usuario=user).exists()


def is_coordinador_ingreso(user):
    return user.groups.filter(name='ingreso').exists()


def puede_editar_ingreso(user, carrera, tipo):
    """Curso de Matemática: admin o Coordinación de ingreso. Taller disciplinar: admin o el
    director de esa carrera."""
    from .models import BloqueIngreso
    if is_admin(user):
        return True
    if tipo == BloqueIngreso.MATEMATICA:
        return is_coordinador_ingreso(user)
    if tipo == BloqueIngreso.TALLER:
        return is_director(user) and carrera.directores.filter(usuario=user).exists()
    return False
