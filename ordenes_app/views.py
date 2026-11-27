import os
from PIL import Image
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Max, Q
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from alertas_app.models import AlertaInsumo, Insumo
from usuarios_app.decorators import rol_requerido
from .models import ArchivoDiseno, AuditoriaEstado, Etapa, OrdenTrabajo, PlantillaRuta

EXTENSIONES_PERMITIDAS = {'.jpg', '.jpeg', '.png', '.pdf'}
TAMANO_MAXIMO_BYTES = 5 * 1024 * 1024  # 5 MB


def _validar_archivo_diseno(archivo):
    """Valida extensión, tamaño y contenido real (Pillow) contra archivos maliciosos."""
    ext = os.path.splitext(archivo.name)[1].lower()
    if ext not in EXTENSIONES_PERMITIDAS:
        return 'Formato no permitido. Solo se aceptan imágenes JPG, PNG o archivos PDF.'
    if archivo.size > TAMANO_MAXIMO_BYTES:
        return 'El archivo supera el límite máximo permitido de 5 MB.'
    if ext in {'.jpg', '.jpeg', '.png'}:
        try:
            img = Image.open(archivo)
            img.verify()
            archivo.seek(0)
        except Exception:
            return 'El archivo de imagen está dañado o no es una imagen válida.'
    return None


@rol_requerido(['OPERARIO', 'PRODUCCION', 'ADMIN'])
def bandeja_operario(request):
    """UI-02: Bandeja móvil filtrada estrictamente por el área del operario."""
    area = request.user.area_especialidad
    ordenes_area = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual')
        .prefetch_related('archivos_diseno')
        .filter(etapa_actual__nombre_area=area)
        .exclude(estado_general='TERMINADA')
    )
    insumos = Insumo.objects.filter(activo=True)
    return render(
        request,
        'ordenes/bandeja_operario.html',
        {
            'ordenes_listas': ordenes_area.filter(diseno_aprobado=True),
            'ordenes_bloqueadas': ordenes_area.filter(diseno_aprobado=False),
            'area_nombre': request.user.get_area_especialidad_display(),
            'insumos': insumos,
        },
    )


@rol_requerido(['ADMIN', 'PRODUCCION'])
def tablero_admin(request):
    """UI-04: Tablero Kanban global de producción + resumen de alertas abiertas."""
    ordenes_activas = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual', 'aprobado_por')
        .prefetch_related('archivos_diseno')
        .exclude(estado_general='TERMINADA')
    )
    ordenes_terminadas = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual')
        .filter(estado_general='TERMINADA')[:15]
    )

    columnas_kanban = [
        ('Por Aprobar Diseño', ordenes_activas.filter(diseno_aprobado=False)),
        ('Sublimación', ordenes_activas.filter(diseno_aprobado=True, etapa_actual__nombre_area='SUBLIMACION')),
        ('Confección', ordenes_activas.filter(diseno_aprobado=True, etapa_actual__nombre_area='CONFECCION')),
        ('Letreros', ordenes_activas.filter(diseno_aprobado=True, etapa_actual__nombre_area='LETREROS')),
        ('Diseño / Terminación', ordenes_activas.filter(diseno_aprobado=True, etapa_actual__nombre_area__in=['DISENO', 'TERMINACION'])),
        ('Terminadas', ordenes_terminadas),
    ]

    alertas_abiertas = AlertaInsumo.objects.select_related('insumo', 'reportado_por').filter(estado='ABIERTA')
    plantillas = PlantillaRuta.objects.filter(activa=True).prefetch_related('etapas')

    return render(
        request,
        'ordenes/tablero_admin.html',
        {
            'columnas_kanban': columnas_kanban,
            'alertas_abiertas': alertas_abiertas,
            'plantillas': plantillas,
        },
    )


@rol_requerido(['ADMIN'])
@require_POST
def crear_orden(request):
    """HU-01 / REQ-F-01: Inicia una orden usando una plantilla de ruta productiva."""
    plantilla_id = request.POST.get('plantilla_id')
    descripcion = request.POST.get('descripcion', '').strip()
    especificaciones = request.POST.get('especificaciones', '').strip()
    archivo = request.FILES.get('archivo_diseno')

    if not descripcion or not plantilla_id:
        messages.error(request, 'Debes indicar una descripción y seleccionar una plantilla de ruta.')
        return redirect('tablero_admin')

    plantilla = get_object_or_404(PlantillaRuta, id=plantilla_id, activa=True)
    primera_etapa = plantilla.etapas.order_by('orden_secuencia').first()
    if not primera_etapa:
        messages.error(request, 'La plantilla seleccionada no tiene etapas configuradas.')
        return redirect('tablero_admin')

    if archivo:
        error_archivo = _validar_archivo_diseno(archivo)
        if error_archivo:
            messages.error(request, error_archivo)
            return redirect('tablero_admin')

    with transaction.atomic():
        ultimo_id = OrdenTrabajo.objects.aggregate(max_id=Max('id'))['max_id'] or 1000
        codigo = f'KOT-{ultimo_id + 1}'
        orden = OrdenTrabajo.objects.create(
            codigo_orden=codigo,
            descripcion=descripcion,
            especificaciones=especificaciones,
            plantilla=plantilla,
            etapa_actual=primera_etapa,
            estado_general='PENDIENTE',
            diseno_aprobado=False,
            creado_por=request.user,
        )
        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=None,
            etapa_destino=primera_etapa,
            accion='CREACION_ORDEN',
            observacion=f'Creada con plantilla {plantilla.nombre_rubro}',
        )
        if archivo:
            ArchivoDiseno.objects.create(
                orden=orden,
                archivo=archivo,
                nombre_original=archivo.name,
                version=1,
                comentario='Diseño inicial',
                subido_por=request.user,
            )

    messages.success(request, f'Orden {orden.codigo_orden} creada correctamente.')
    return redirect('tablero_admin')


@rol_requerido(['ADMIN'])
@require_POST
def aprobar_diseno(request, orden_id):
    """HU-05 / REQ-F-06: Solo el Administrador desbloquea el avance a manufactura."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    with transaction.atomic():
        orden.diseno_aprobado = True
        orden.aprobado_por = request.user
        orden.fecha_aprobacion = timezone.now()
        if orden.estado_general == 'PENDIENTE':
            orden.estado_general = 'EN_PROCESO'
        orden.save()

        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=orden.etapa_actual,
            etapa_destino=orden.etapa_actual,
            accion='APROBACION_DISENO',
            observacion='Diseño aprobado para manufactura.',
        )

    messages.success(request, f'Diseño de la orden {orden.codigo_orden} aprobado.')
    return redirect('tablero_admin')


@rol_requerido(['OPERARIO', 'PRODUCCION', 'ADMIN'])
@require_POST
def avanzar_etapa(request, orden_id):
    """HU-03 / REQ-F-03 / REQ-F-06: Avanza etapa validando diseño aprobado y creando log inmutable."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)

    # Validación estricta de negocio en servidor (no confía solo en botón deshabilitado)
    if not orden.diseno_aprobado:
        return HttpResponseForbidden('Bloqueado: no se puede avanzar sin la aprobación de diseño por Administración.')

    # Un operario solo puede avanzar órdenes de su propia área
    if request.user.rol == 'OPERARIO' and orden.etapa_actual.nombre_area != request.user.area_especialidad:
        return HttpResponseForbidden('Acceso denegado: esta orden no corresponde a tu área de especialidad.')

    if orden.estado_general == 'TERMINADA':
        messages.info(request, f'La orden {orden.codigo_orden} ya está terminada.')
        return redirect('redireccion_rol')

    etapa_anterior = orden.etapa_actual
    siguiente_etapa = orden.obtener_siguiente_etapa()

    with transaction.atomic():
        if siguiente_etapa:
            orden.etapa_actual = siguiente_etapa
            orden.estado_general = 'EN_PROCESO'
            orden.save()
            AuditoriaEstado.objects.create(
                orden=orden,
                usuario=request.user,
                etapa_origen=etapa_anterior,
                etapa_destino=siguiente_etapa,
                accion='AVANCE_ETAPA',
                observacion=f'Derivada de {etapa_anterior.nombre_etapa} a {siguiente_etapa.nombre_etapa}',
            )
            messages.success(request, f'Orden {orden.codigo_orden} derivada a {siguiente_etapa.nombre_etapa}.')
        else:
            orden.estado_general = 'TERMINADA'
            orden.save()
            AuditoriaEstado.objects.create(
                orden=orden,
                usuario=request.user,
                etapa_origen=etapa_anterior,
                etapa_destino=etapa_anterior,
                accion='FINALIZACION_ORDEN',
                observacion='Orden completada en última etapa productiva.',
            )
            messages.success(request, f'Orden {orden.codigo_orden} marcada como TERMINADA.')

    return redirect('redireccion_rol')


@rol_requerido(['ADMIN'])
@require_POST
def revertir_etapa(request, orden_id):
    """Solo el Administrador puede revertir una orden a su etapa anterior."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    etapa_anterior = Etapa.objects.filter(
        plantilla=orden.plantilla,
        orden_secuencia__lt=orden.etapa_actual.orden_secuencia,
    ).order_by('-orden_secuencia').first()

    if not etapa_anterior:
        messages.warning(request, 'La orden ya se encuentra en su primera etapa.')
        return redirect('tablero_admin')

    etapa_origen = orden.etapa_actual
    with transaction.atomic():
        orden.etapa_actual = etapa_anterior
        orden.estado_general = 'EN_PROCESO'
        orden.save()
        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=etapa_origen,
            etapa_destino=etapa_anterior,
            accion='REVERSION_ETAPA',
            observacion='Reversión manual autorizada por Administrador.',
        )

    messages.success(request, f'Orden {orden.codigo_orden} revertida a {etapa_anterior.nombre_etapa}.')
    return redirect('tablero_admin')


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def subir_archivo_diseno(request, orden_id):
    """Sube una nueva versión numerada (v1, v2...) de un archivo de diseño."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    archivo = request.FILES.get('archivo_diseno')
    comentario = request.POST.get('comentario', '').strip()

    if not archivo:
        messages.error(request, 'Debes seleccionar un archivo JPG, PNG o PDF.')
        return redirect('detalle_orden', orden_id=orden.id)

    error = _validar_archivo_diseno(archivo)
    if error:
        messages.error(request, error)
        return redirect('detalle_orden', orden_id=orden.id)

    ultima_version = orden.archivos_diseno.aggregate(max_v=Max('version'))['max_v'] or 0
    ArchivoDiseno.objects.create(
        orden=orden,
        archivo=archivo,
        nombre_original=archivo.name,
        version=ultima_version + 1,
        comentario=comentario or f'Versión {ultima_version + 1}',
        subido_por=request.user,
    )
    messages.success(request, f'Archivo versión v{ultima_version + 1} cargado correctamente.')
    return redirect('detalle_orden', orden_id=orden.id)


@login_required
def ver_archivo_diseno(request, archivo_id):
    """Entrega archivos de diseño solo a usuarios autenticados (evita exposición pública)."""
    archivo_obj = get_object_or_404(ArchivoDiseno, id=archivo_id)
    if not archivo_obj.archivo or not os.path.exists(archivo_obj.archivo.path):
        raise Http404('Archivo de diseño no encontrado en el servidor.')
    return FileResponse(open(archivo_obj.archivo.path, 'rb'), filename=archivo_obj.nombre_original)


@login_required
def detalle_orden(request, orden_id):
    orden = get_object_or_404(
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual', 'aprobado_por').prefetch_related('archivos_diseno', 'plantilla__etapas'),
        id=orden_id,
    )
    # Solo el Administrador ve el historial nominal de operarios (SEG-04 / ética laboral)
    historial = orden.historial_estados.select_related('usuario', 'etapa_origen', 'etapa_destino') if request.user.rol == 'ADMIN' else None
    return render(request, 'ordenes/detalle_orden.html', {'orden': orden, 'historial': historial})


@rol_requerido(['VENDEDOR', 'ADMIN', 'PRODUCCION'])
def vista_vendedor(request):
    """HU-06 / REQ-F-07: Consulta de estados de solo lectura usando ORM parametrizado (anti-SQLi)."""
    busqueda = request.GET.get('q', '').strip()
    ordenes = OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual').all()
    if busqueda:
        ordenes = ordenes.filter(Q(codigo_orden__icontains=busqueda) | Q(descripcion__icontains=busqueda))
    return render(request, 'ordenes/vista_vendedor.html', {'ordenes': ordenes, 'busqueda': busqueda})


@rol_requerido(['ADMIN'])
def vista_auditoria(request):
    """SEG-04: Bitácora nominal restringida exclusivamente al rol Administrador."""
    logs = AuditoriaEstado.objects.select_related('orden', 'usuario', 'etapa_origen', 'etapa_destino')[:100]
    return render(request, 'ordenes/auditoria.html', {'logs': logs})