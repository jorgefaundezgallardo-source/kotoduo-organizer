from functools import wraps
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render


def rol_requerido(roles_permitidos):
    """Bloquea en servidor (HTTP 403) a cualquier usuario cuyo rol no esté autorizado."""
    def decorador(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('login')
            if not request.user.is_active:
                return HttpResponseForbidden('Tu cuenta está desactivada. Contacta al Administrador.')
            if request.user.rol not in roles_permitidos:
                return render(
                    request,
                    'errores/403.html',
                    {'mensaje': f'Acceso denegado. Tu rol ({request.user.get_rol_display()}) no tiene permisos para esta acción.'},
                    status=403,
                )
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorador