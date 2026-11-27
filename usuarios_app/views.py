from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from .decorators import rol_requerido
from .models import Usuario


def login_view(request):
    if request.user.is_authenticated:
        return redirect('redireccion_rol')

    error = None
    status_code = 200

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        try:
            user = authenticate(request=request, username=username, password=password)
        except PermissionDenied:
            error = 'Cuenta bloqueada temporalmente por superar 5 intentos fallidos. Espera 15 minutos.'
            status_code = 403
            return render(request, 'usuarios/login.html', {'error': error}, status=status_code)

        if user is not None:
            if not user.is_active:
                error = 'Esta cuenta se encuentra desactivada. Contacta al Administrador.'
                status_code = 403
            else:
                login(request, user)
                return redirect('redireccion_rol')
        else:
            # Verifica si django-axes bloqueó la cuenta en este intento
            if getattr(request, 'axes_locked_out', False):
                error = 'Cuenta bloqueada temporalmente por superar 5 intentos fallidos. Espera 15 minutos.'
                status_code = 403
            else:
                error = 'Error: Usuario o contraseña incorrectos.'
                status_code = 401

    return render(request, 'usuarios/login.html', {'error': error}, status=status_code)


@login_required
def logout_view(request):
    logout(request)
    return redirect('login')


@login_required
def redireccion_rol(request):
    rol = request.user.rol
    if rol in ('ADMIN', 'PRODUCCION'):
        return redirect('tablero_admin')
    if rol == 'OPERARIO':
        return redirect('bandeja_operario')
    if rol == 'VENDEDOR':
        return redirect('vista_vendedor')
    return redirect('login')


@rol_requerido(['ADMIN'])
def gestionar_usuarios(request):
    """Permite al Administrador desactivar cuentas o restablecer contraseñas (política de ciclo de vida)."""
    usuarios = Usuario.objects.all().order_by('rol', 'username')
    return render(request, 'usuarios/gestion_usuarios.html', {'usuarios': usuarios})


@rol_requerido(['ADMIN'])
@require_POST
def alternar_estado_usuario(request, user_id):
    usuario = get_object_or_404(Usuario, id=user_id)
    if usuario == request.user:
        messages.error(request, 'No puedes desactivar tu propia cuenta de Administrador.')
    else:
        usuario.is_active = not usuario.is_active
        usuario.save()
        estado = 'activada' if usuario.is_active else 'desactivada'
        messages.success(request, f'Cuenta {usuario.username} {estado} correctamente.')
    return redirect('gestionar_usuarios')


@rol_requerido(['ADMIN'])
@require_POST
def restablecer_clave_usuario(request, user_id):
    usuario = get_object_or_404(Usuario, id=user_id)
    nueva_clave = request.POST.get('nueva_clave', '').strip()
    if len(nueva_clave) < 8:
        messages.error(request, 'La nueva contraseña debe tener al menos 8 caracteres.')
    else:
        usuario.set_password(nueva_clave)
        usuario.save()
        messages.success(request, f'Contraseña restablecida con Argon2 para {usuario.username}.')
    return redirect('gestionar_usuarios')