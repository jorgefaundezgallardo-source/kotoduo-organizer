import csv
import io
import re

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ordenes_app.models import AuditoriaEstado
from .decorators import rol_requerido
from .models import Usuario


ROLES_VALIDOS = {clave for clave, _ in Usuario.ROL_CHOICES}
AREAS_VALIDAS = {clave for clave, _ in Usuario.AREA_CHOICES}


def _validar_clave_segura(clave):
    """Exige mínimo 8 caracteres, una mayúscula, una minúscula y un número."""
    if len(clave) < 8:
        return 'La contraseña debe tener al menos 8 caracteres.'
    if not re.search(r'[A-Z]', clave):
        return 'La contraseña debe incluir al menos una letra mayúscula.'
    if not re.search(r'[a-z]', clave):
        return 'La contraseña debe incluir al menos una letra minúscula.'
    if not re.search(r'\d', clave):
        return 'La contraseña debe incluir al menos un número.'
    return None


def _registrar_evento_equipo(actor, accion, observacion):
    """Guarda trazabilidad inmutable de cambios sobre cuentas y permisos."""
    AuditoriaEstado.objects.create(
        orden=None,
        usuario=actor,
        etapa_origen=None,
        etapa_destino=None,
        accion=accion,
        observacion=observacion[:255],
    )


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
            status_code = 429
            return render(request, 'usuarios/login.html', {'error': error}, status=status_code)

        if user is not None:
            if not user.is_active:
                error = 'Esta cuenta se encuentra desactivada. Contacta al Administrador.'
                status_code = 403
            else:
                login(request, user)
                return redirect('redireccion_rol')
        else:
            if getattr(request, 'axes_locked_out', False):
                error = 'Cuenta bloqueada temporalmente por superar 5 intentos fallidos. Espera 15 minutos.'
                status_code = 429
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


@login_required
def mi_perfil(request):
    """Permite a cualquier usuario autenticado revisar su perfil y cambiar su propia clave."""
    if request.method == 'POST':
        clave_actual = request.POST.get('clave_actual', '')
        nueva_clave = request.POST.get('nueva_clave', '').strip()
        confirmar_clave = request.POST.get('confirmar_clave', '').strip()

        if not request.user.check_password(clave_actual):
            messages.error(request, 'Tu contraseña actual no es correcta.')
            return redirect('mi_perfil')

        if nueva_clave != confirmar_clave:
            messages.error(request, 'La nueva contraseña y su confirmación no coinciden.')
            return redirect('mi_perfil')

        error_clave = _validar_clave_segura(nueva_clave)
        if error_clave:
            messages.error(request, error_clave)
            return redirect('mi_perfil')

        request.user.set_password(nueva_clave)
        request.user.save()
        update_session_auth_hash(request, request.user)
        _registrar_evento_equipo(
            request.user,
            'CAMBIO_CLAVE_PROPIA',
            f'El usuario {request.user.username} actualizó su propia contraseña.',
        )
        messages.success(request, 'Tu contraseña se actualizó correctamente con cifrado Argon2.')
        return redirect('mi_perfil')

    return render(request, 'usuarios/mi_perfil.html')


@rol_requerido(['ADMIN'])
def gestionar_usuarios(request):
    """Panel Equipo: separa equipo activo y ex-integrantes desvinculados."""
    usuarios = Usuario.objects.all().order_by('rol', 'username')
    return render(
        request,
        'usuarios/gestion_usuarios.html',
        {
            'usuarios': usuarios,
            'usuarios_activos': usuarios.filter(is_active=True),
            'usuarios_inactivos': usuarios.filter(is_active=False),
            'roles': Usuario.ROL_CHOICES,
            'areas': Usuario.AREA_CHOICES,
        },
    )


@rol_requerido(['ADMIN'])
@require_POST
def crear_usuario(request):
    username = request.POST.get('username', '').strip().lower()
    first_name = request.POST.get('first_name', '').strip()[:150]
    last_name = request.POST.get('last_name', '').strip()[:150]
    rut = request.POST.get('rut', '').strip()[:15] or None
    rol = request.POST.get('rol', 'OPERARIO').strip()
    area = request.POST.get('area_especialidad', 'GENERAL').strip()
    password = request.POST.get('password', '').strip()

    if not username or len(username) < 3 or ' ' in username:
        messages.error(request, 'El nombre de usuario debe tener al menos 3 caracteres y sin espacios.')
        return redirect('gestionar_usuarios')

    if Usuario.objects.filter(username__iexact=username).exists():
        messages.error(request, f'El usuario "{username}" ya existe.')
        return redirect('gestionar_usuarios')

    if rut and Usuario.objects.filter(rut=rut).exists():
        messages.error(request, f'El RUT "{rut}" ya está registrado en otra cuenta.')
        return redirect('gestionar_usuarios')

    if rol not in ROLES_VALIDOS or area not in AREAS_VALIDAS:
        messages.error(request, 'Rol o sector de especialidad no válidos.')
        return redirect('gestionar_usuarios')

    error_clave = _validar_clave_segura(password)
    if error_clave:
        messages.error(request, error_clave)
        return redirect('gestionar_usuarios')

    nuevo = Usuario.objects.create_user(
        username=username,
        password=password,
        first_name=first_name,
        last_name=last_name,
        rut=rut,
        rol=rol,
        area_especialidad=area,
    )
    _registrar_evento_equipo(
        request.user,
        'CREACION_USUARIO',
        f'Creó cuenta {nuevo.username} ({nuevo.get_rol_display()} · {nuevo.get_area_especialidad_display()}).',
    )
    messages.success(request, f'Integrante "{nuevo.username}" creado correctamente.')
    return redirect('gestionar_usuarios')


@rol_requerido(['ADMIN'])
@require_POST
def editar_usuario(request, user_id):
    usuario = get_object_or_404(Usuario, id=user_id)
    first_name = request.POST.get('first_name', '').strip()[:150]
    last_name = request.POST.get('last_name', '').strip()[:150]
    rut = request.POST.get('rut', '').strip()[:15] or None
    nuevo_rol = request.POST.get('rol', usuario.rol).strip()
    nueva_area = request.POST.get('area_especialidad', usuario.area_especialidad).strip()

    if nuevo_rol not in ROLES_VALIDOS or nueva_area not in AREAS_VALIDAS:
        messages.error(request, 'Rol o sector seleccionados no son válidos.')
        return redirect('gestionar_usuarios')

    if usuario == request.user and nuevo_rol != 'ADMIN':
        messages.error(request, 'No puedes quitarte a ti mismo el rol de Administrador.')
        return redirect('gestionar_usuarios')

    if rut and Usuario.objects.filter(rut=rut).exclude(id=usuario.id).exists():
        messages.error(request, f'El RUT "{rut}" ya pertenece a otro usuario.')
        return redirect('gestionar_usuarios')

    rol_anterior = usuario.get_rol_display()
    area_anterior = usuario.get_area_especialidad_display()

    usuario.first_name = first_name
    usuario.last_name = last_name
    usuario.rut = rut
    usuario.rol = nuevo_rol
    usuario.area_especialidad = nueva_area
    if nuevo_rol != 'ADMIN':
        usuario.is_staff = False
        usuario.is_superuser = False
    usuario.save()

    _registrar_evento_equipo(
        request.user,
        'EDICION_USUARIO',
        f'Editó {usuario.username}: {rol_anterior}/{area_anterior} -> {usuario.get_rol_display()}/{usuario.get_area_especialidad_display()}.',
    )
    messages.success(request, f'Datos y sector de {usuario.username} actualizados correctamente.')
    return redirect('gestionar_usuarios')


@rol_requerido(['ADMIN'])
@require_POST
def alternar_estado_usuario(request, user_id):
    usuario = get_object_or_404(Usuario, id=user_id)
    if usuario == request.user:
        messages.error(request, 'No puedes desvincular tu propia cuenta de Administrador.')
    else:
        usuario.is_active = not usuario.is_active
        usuario.save()
        estado = 'reactivada' if usuario.is_active else 'desvinculada'
        _registrar_evento_equipo(
            request.user,
            'ESTADO_USUARIO',
            f'Cuenta {usuario.username} {estado}.',
        )
        messages.success(request, f'Cuenta {usuario.username} {estado} correctamente.')
    return redirect('gestionar_usuarios')

@rol_requerido(['ADMIN'])
@require_POST
def restablecer_clave_usuario(request, user_id):
    usuario = get_object_or_404(Usuario, id=user_id)
    nueva_clave = request.POST.get('nueva_clave', '').strip()
    error_clave = _validar_clave_segura(nueva_clave)
    if error_clave:
        messages.error(request, error_clave)
    else:
        usuario.set_password(nueva_clave)
        usuario.save()
        _registrar_evento_equipo(
            request.user,
            'RESET_CLAVE',
            f'Restableció contraseña con Argon2 para {usuario.username}.',
        )
        messages.success(request, f'Contraseña restablecida con Argon2 para {usuario.username}.')
    return redirect('gestionar_usuarios')


@rol_requerido(['ADMIN'])
def descargar_plantilla_csv(request):
    """Descarga una plantilla CSV de ejemplo para carga masiva de trabajadores."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="plantilla_equipo_kotoduo.csv"'
    response.write('\ufeff')  # BOM para abrir tildes directo en Excel
    writer = csv.writer(response)
    writer.writerow(['username', 'first_name', 'last_name', 'rut', 'rol', 'area_especialidad', 'password'])
    writer.writerow(['op_ejemplo1', 'Camila', 'Rojas', '19456789-2', 'OPERARIO', 'SUBLIMACION', 'Taller2026!'])
    writer.writerow(['op_ejemplo2', 'Matías', 'Silva', '20123456-K', 'OPERARIO', 'CONFECCION', 'Taller2026!'])
    return response


@rol_requerido(['ADMIN'])
@require_POST
def importar_usuarios_csv(request):
    """Permite dar de alta múltiples trabajadores desde un archivo CSV validado."""
    archivo = request.FILES.get('archivo_csv')
    if not archivo:
        messages.error(request, 'Debes seleccionar un archivo CSV.')
        return redirect('gestionar_usuarios')

    if not archivo.name.lower().endswith('.csv') or archivo.size > 1024 * 1024:
        messages.error(request, 'Solo se permiten archivos .csv de hasta 1 MB.')
        return redirect('gestionar_usuarios')

    try:
        contenido = archivo.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        messages.error(request, 'El archivo CSV debe estar codificado en UTF-8.')
        return redirect('gestionar_usuarios')

    reader = csv.DictReader(io.StringIO(contenido))
    creados = 0
    errores = []

    for fila_num, row in enumerate(reader, start=2):
        username = (row.get('username') or '').strip().lower()
        first_name = (row.get('first_name') or '').strip()[:150]
        last_name = (row.get('last_name') or '').strip()[:150]
        rut = (row.get('rut') or '').strip()[:15] or None
        rol = (row.get('rol') or 'OPERARIO').strip().upper()
        area = (row.get('area_especialidad') or 'GENERAL').strip().upper()
        password = (row.get('password') or '').strip()

        if not username or len(username) < 3 or ' ' in username:
            errores.append(f'Fila {fila_num}: usuario inválido.')
            continue
        if Usuario.objects.filter(username__iexact=username).exists():
            errores.append(f'Fila {fila_num}: "{username}" ya existe.')
            continue
        if rut and Usuario.objects.filter(rut=rut).exists():
            errores.append(f'Fila {fila_num}: RUT "{rut}" duplicado.')
            continue
        if rol not in ROLES_VALIDOS or area not in AREAS_VALIDAS:
            errores.append(f'Fila {fila_num}: rol o sector inválido.')
            continue
        error_clave = _validar_clave_segura(password)
        if error_clave:
            errores.append(f'Fila {fila_num}: {error_clave}')
            continue

        Usuario.objects.create_user(
            username=username,
            password=password,
            first_name=first_name,
            last_name=last_name,
            rut=rut,
            rol=rol,
            area_especialidad=area,
        )
        creados += 1

    if creados:
        _registrar_evento_equipo(
            request.user,
            'IMPORTACION_CSV',
            f'Importó {creados} integrante(s) mediante archivo CSV.',
        )
        messages.success(request, f'Se crearon {creados} cuenta(s) correctamente desde el CSV.')

    if errores:
        resumen = ' | '.join(errores[:4])
        extra = f' (+{len(errores) - 4} más)' if len(errores) > 4 else ''
        messages.warning(request, f'Filas omitidas: {resumen}{extra}')

    return redirect('gestionar_usuarios')