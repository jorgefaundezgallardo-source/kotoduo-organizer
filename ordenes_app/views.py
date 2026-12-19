import hashlib
import os
import uuid
from PIL import Image
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from alertas_app.models import AlertaInsumo, Insumo
from ordenes_app.validators import validar_cantidad_unidades, validar_texto_sin_datos_sensibles
from usuarios_app.decorators import rol_requerido
from usuarios_app.models import Usuario
from .models import ArchivoDiseno, AuditoriaEstado, Etapa, OrdenTrabajo, PlantillaRuta

EXTENSIONES_PERMITIDAS = {'.jpg', '.jpeg', '.png', '.pdf'}
TAMANO_MAXIMO_BYTES = 5 * 1024 * 1024  # 5 MB

ETIQUETAS_ACCION = {
    'CREACION_ORDEN': 'Orden creada',
    'EDICION_ORDEN': 'Orden editada',
    'APROBACION_DISENO': 'Diseño aprobado',
    'CORRECCION_DISENO': 'Corrección solicitada',
    'CARGA_DISENO': 'Diseño subido',
    'AVANCE_ETAPA': 'Avance de etapa',
    'REVERSION_ETAPA': 'Etapa revertida',
    'FINALIZACION_ORDEN': 'Orden terminada',
    'ANULACION_ORDEN': 'Orden anulada',
    'ALERTA_INSUMO': 'Alerta de insumo',
    'ALERTA_RESUELTA': 'Alerta resuelta',
    'CREACION_USUARIO': 'Usuario creado',
    'EDICION_USUARIO': 'Rol/sector editado',
    'ESTADO_USUARIO': 'Estado de cuenta',
    'RESET_CLAVE': 'Clave restablecida',
    'CAMBIO_CLAVE_PROPIA': 'Cambio de clave propia',
    'IMPORTACION_CSV': 'Importación CSV',
    'GESTION_INSUMO': 'Catálogo de insumos',
}


def _validar_archivo_diseno(archivo):
    """Valida extensión, tamaño y firma binaria real (Pillow para imágenes y %PDF- para PDF)."""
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
    elif ext == '.pdf':
        cabecera = archivo.read(5)
        archivo.seek(0)
        if cabecera != b'%PDF-':
            return 'El archivo PDF no es válido o su contenido real no corresponde a un PDF.'
    return None


def _calcular_sha256(archivo):
    """Calcula huella SHA-256 del archivo sin alterar su puntero de lectura."""
    hasher = hashlib.sha256()
    archivo.seek(0)
    for bloque in archivo.chunks():
        hasher.update(bloque)
    archivo.seek(0)
    return hasher.hexdigest()


def _limpiar_pdf(texto):
    """Normaliza caracteres para fuentes estándar Latin-1 en FPDF2 sin errores de codificación."""
    reemplazos = {
        '—': '-',
        '–': '-',
        '·': '-',
        '•': '-',
        '“': '"',
        '”': '"',
        '’': "'",
        '\r': '',
    }
    resultado = str(texto or '')
    for orig, dest in reemplazos.items():
        resultado = resultado.replace(orig, dest)
    return resultado.encode('latin-1', 'replace').decode('latin-1')


@rol_requerido(['OPERARIO', 'PRODUCCION', 'ADMIN'])
def bandeja_operario(request):
    """UI-02: Bandeja móvil filtrada por especialidad, ordenando urgentes primero."""
    area = request.user.area_especialidad
    filtro = request.GET.get('filtro', 'todas').strip().lower()
    if filtro not in ('todas', 'listas', 'bloqueadas'):
        filtro = 'todas'

    ordenes_area = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual')
        .prefetch_related('archivos_diseno')
        .filter(etapa_actual__nombre_area=area)
        .exclude(estado_general__in=('TERMINADA', 'ANULADA'))
        .order_by('-prioridad', 'fecha_compromiso', '-fecha_creacion')
    )
    ordenes_listas = ordenes_area.filter(diseno_aprobado=True)
    ordenes_bloqueadas = ordenes_area.filter(diseno_aprobado=False)

    return render(
        request,
        'ordenes/bandeja_operario.html',
        {
            'ordenes_listas': ordenes_listas,
            'ordenes_bloqueadas': ordenes_bloqueadas,
            'filtro': filtro,
            'urgentes_count': ordenes_listas.filter(prioridad='URGENTE').count(),
            'area_nombre': request.user.get_area_especialidad_display(),
            'insumos': Insumo.objects.filter(activo=True),
        },
    )


@rol_requerido(['ADMIN', 'PRODUCCION'])
def tablero_admin(request):
    """UI-04: Resumen con KPIs y Tablero Kanban global filtrable."""
    busqueda = request.GET.get('q', '').strip()
    prioridad_filtro = request.GET.get('prioridad', '').strip().upper()

    base_activas = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual', 'aprobado_por')
        .prefetch_related('archivos_diseno')
        .exclude(estado_general__in=('TERMINADA', 'ANULADA'))
        .order_by('-prioridad', 'fecha_compromiso', '-fecha_creacion')
    )
    if busqueda:
        base_activas = base_activas.filter(
            Q(codigo_orden__icontains=busqueda) | Q(descripcion__icontains=busqueda)
        )
    if prioridad_filtro in ('NORMAL', 'URGENTE'):
        base_activas = base_activas.filter(prioridad=prioridad_filtro)

    ordenes_terminadas = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual')
        .prefetch_related('archivos_diseno')
        .filter(estado_general='TERMINADA')
        .order_by('-fecha_actualizacion')[:15]
    )

    por_aprobar_qs = base_activas.filter(diseno_aprobado=False)
    en_taller_qs = base_activas.filter(diseno_aprobado=True)

    columnas_kanban = [
        ('Por Aprobar Diseño', por_aprobar_qs),
        ('Sublimación', en_taller_qs.filter(etapa_actual__nombre_area='SUBLIMACION')),
        ('Confección', en_taller_qs.filter(etapa_actual__nombre_area='CONFECCION')),
        ('Letreros', en_taller_qs.filter(etapa_actual__nombre_area='LETREROS')),
        ('Diseño / Terminación', en_taller_qs.filter(etapa_actual__nombre_area__in=['DISENO', 'TERMINACION'])),
        ('Terminadas', ordenes_terminadas),
    ]

    alertas_abiertas = AlertaInsumo.objects.select_related('insumo', 'reportado_por').filter(estado='ABIERTA')
    plantillas = PlantillaRuta.objects.filter(activa=True).prefetch_related('etapas')

    kpis = {
        'por_aprobar': por_aprobar_qs.count(),
        'en_taller': en_taller_qs.count(),
        'urgentes': base_activas.filter(prioridad='URGENTE').count(),
        'alertas': alertas_abiertas.count(),
        'terminadas': OrdenTrabajo.objects.filter(estado_general='TERMINADA').count(),
    }

    return render(
        request,
        'ordenes/tablero_admin.html',
        {
            'columnas_kanban': columnas_kanban,
            'alertas_abiertas': alertas_abiertas,
            'plantillas': plantillas,
            'kpis': kpis,
            'busqueda': busqueda,
            'prioridad_filtro': prioridad_filtro,
        },
    )


@rol_requerido(['ADMIN', 'PRODUCCION', 'VENDEDOR'])
@require_POST
def crear_orden(request):
    """HU-01 / REQ-F-01: Crea una orden en espera usando una plantilla de ruta productiva."""
    destino = 'vista_vendedor' if request.user.rol == 'VENDEDOR' else 'tablero_admin'
    plantilla_id = request.POST.get('plantilla_id')
    descripcion = request.POST.get('descripcion', '').strip()[:200]
    especificaciones = request.POST.get('especificaciones', '').strip()[:1000]
    cantidad_raw = request.POST.get('cantidad_unidades', '1')
    prioridad = request.POST.get('prioridad', 'NORMAL').strip().upper()
    fecha_raw = request.POST.get('fecha_compromiso', '').strip()
    archivo = request.FILES.get('archivo_diseno')

    if not descripcion or not plantilla_id:
        messages.error(request, 'Debes indicar una descripción y seleccionar una plantilla de ruta.')
        return redirect(destino)

    try:
        validar_texto_sin_datos_sensibles(descripcion)
        validar_texto_sin_datos_sensibles(especificaciones)
        cantidad_unidades = validar_cantidad_unidades(cantidad_raw)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect(destino)

    fecha_compromiso = None
    if fecha_raw:
        fecha_compromiso = parse_date(fecha_raw)
        if fecha_compromiso is None:
            messages.error(request, 'La fecha compromiso ingresada no es válida.')
            return redirect(destino)

    if prioridad not in ('NORMAL', 'URGENTE'):
        prioridad = 'NORMAL'

    plantilla = get_object_or_404(PlantillaRuta, id=plantilla_id, activa=True)
    primera_etapa = plantilla.etapas.order_by('orden_secuencia').first()
    if not primera_etapa:
        messages.error(request, 'La plantilla seleccionada no tiene etapas configuradas.')
        return redirect(destino)

    if archivo:
        error_archivo = _validar_archivo_diseno(archivo)
        if error_archivo:
            messages.error(request, error_archivo)
            return redirect(destino)

    with transaction.atomic():
        orden = OrdenTrabajo.objects.create(
            codigo_orden=f'TMP-{uuid.uuid4().hex[:12]}',
            descripcion=descripcion,
            especificaciones=especificaciones,
            cantidad_unidades=cantidad_unidades,
            prioridad=prioridad,
            fecha_compromiso=fecha_compromiso,
            plantilla=plantilla,
            etapa_actual=primera_etapa,
            estado_general='PENDIENTE',
            diseno_aprobado=False,
            creado_por=request.user,
        )
        numero = 1000 + orden.id
        codigo = f'KOT-{numero}'
        while OrdenTrabajo.objects.filter(codigo_orden=codigo).exists():
            numero += 1
            codigo = f'KOT-{numero}'
        orden.codigo_orden = codigo
        orden.save(update_fields=['codigo_orden'])

        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=None,
            etapa_destino=primera_etapa,
            accion='CREACION_ORDEN',
            observacion=f'Ingresada en espera ({plantilla.nombre_rubro} · {cantidad_unidades} u. · {prioridad}).',
        )
        if archivo:
            huella = _calcular_sha256(archivo)
            ArchivoDiseno.objects.create(
                orden=orden,
                archivo=archivo,
                nombre_original=archivo.name,
                version=1,
                comentario='Diseño inicial',
                subido_por=request.user,
            )
            AuditoriaEstado.objects.create(
                orden=orden,
                usuario=request.user,
                etapa_origen=primera_etapa,
                etapa_destino=primera_etapa,
                accion='CARGA_DISENO',
                observacion=f'Subió diseño v1: {archivo.name[:80]} [SHA-256: {huella}]',
            )

    messages.success(
        request,
        f'Orden {orden.codigo_orden} creada en espera de aprobación de diseño.',
    )
    return redirect(destino)


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def editar_orden(request, orden_id):
    """Permite corregir descripción, especificaciones, cantidad, prioridad o fecha antes de terminar."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    if orden.estado_general in ('TERMINADA', 'ANULADA'):
        messages.error(request, 'No se puede editar una orden que ya está terminada o anulada.')
        return redirect('detalle_orden', orden_id=orden.id)

    descripcion = request.POST.get('descripcion', '').strip()[:200]
    especificaciones = request.POST.get('especificaciones', '').strip()[:1000]
    cantidad_raw = request.POST.get('cantidad_unidades', orden.cantidad_unidades)
    prioridad = request.POST.get('prioridad', orden.prioridad).strip().upper()
    fecha_raw = request.POST.get('fecha_compromiso', '').strip()

    if not descripcion:
        messages.error(request, 'La descripción no puede quedar vacía.')
        return redirect('detalle_orden', orden_id=orden.id)

    try:
        validar_texto_sin_datos_sensibles(descripcion)
        validar_texto_sin_datos_sensibles(especificaciones)
        cantidad_unidades = validar_cantidad_unidades(cantidad_raw)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('detalle_orden', orden_id=orden.id)

    fecha_compromiso = None
    if fecha_raw:
        fecha_compromiso = parse_date(fecha_raw)
        if fecha_compromiso is None:
            messages.error(request, 'La fecha compromiso ingresada no es válida.')
            return redirect('detalle_orden', orden_id=orden.id)

    if prioridad not in ('NORMAL', 'URGENTE'):
        prioridad = orden.prioridad

    with transaction.atomic():
        orden.descripcion = descripcion
        orden.especificaciones = especificaciones
        orden.cantidad_unidades = cantidad_unidades
        orden.prioridad = prioridad
        orden.fecha_compromiso = fecha_compromiso
        orden.save()

        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=orden.etapa_actual,
            etapa_destino=orden.etapa_actual,
            accion='EDICION_ORDEN',
            observacion=f'Actualizó especificaciones/prioridad ({prioridad} · {cantidad_unidades} u.).',
        )

    messages.success(request, f'Orden {orden.codigo_orden} actualizada correctamente.')
    return redirect('detalle_orden', orden_id=orden.id)


@rol_requerido(['ADMIN'])
@require_POST
def anular_orden(request, orden_id):
    """Anula lógicamente una orden sin eliminarla de la BD, dejando motivo en bitácora."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    if orden.estado_general == 'TERMINADA':
        messages.error(request, 'No se puede anular una orden que ya fue terminada.')
        return redirect('detalle_orden', orden_id=orden.id)

    motivo = request.POST.get('motivo_anulacion', '').strip()[:250]
    if len(motivo) < 5:
        messages.error(request, 'Debes indicar un motivo claro (mínimo 5 caracteres) para anular la orden.')
        return redirect('detalle_orden', orden_id=orden.id)

    try:
        validar_texto_sin_datos_sensibles(motivo)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('detalle_orden', orden_id=orden.id)

    with transaction.atomic():
        orden.estado_general = 'ANULADA'
        orden.motivo_anulacion = motivo
        orden.save()
        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=orden.etapa_actual,
            etapa_destino=orden.etapa_actual,
            accion='ANULACION_ORDEN',
            observacion=f'Anulada: {motivo}',
        )

    messages.warning(request, f'Orden {orden.codigo_orden} marcada como ANULADA.')
    return redirect('tablero_admin')


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def aprobar_diseno(request, orden_id):
    """HU-05 / REQ-F-06: Administración o Coordinación desbloquean el avance a manufactura."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    if orden.estado_general == 'ANULADA':
        messages.error(request, 'No se puede aprobar una orden anulada.')
        return redirect('tablero_admin')

    with transaction.atomic():
        orden.diseno_aprobado = True
        orden.observacion_diseno = ''
        orden.aprobado_por = request.user
        orden.fecha_aprobacion = timezone.now()
        if orden.estado_general == 'PENDIENTE':
            orden.estado_general = 'EN_PROCESO' if orden.diseno_aprobado else 'PENDIENTE'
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


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def rechazar_diseno(request, orden_id):
    """Solicita corrección de diseño bloqueando manufactura hasta subir nueva versión."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    if orden.estado_general in ('TERMINADA', 'ANULADA'):
        messages.error(request, 'No se puede solicitar corrección en una orden cerrada.')
        return redirect('detalle_orden', orden_id=orden.id)

    observacion = request.POST.get('observacion_diseno', '').strip()[:250]
    if len(observacion) < 5:
        messages.error(request, 'Describe brevemente qué debe corregirse en el diseño.')
        return redirect('detalle_orden', orden_id=orden.id)

    try:
        validar_texto_sin_datos_sensibles(observacion)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('detalle_orden', orden_id=orden.id)

    with transaction.atomic():
        orden.diseno_aprobado = False
        orden.observacion_diseno = observacion
        orden.estado_general = 'PENDIENTE'
        orden.save()

        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=orden.etapa_actual,
            etapa_destino=orden.etapa_actual,
            accion='CORRECCION_DISENO',
            observacion=f'Corrección solicitada: {observacion}',
        )

    messages.warning(request, f'Corrección registrada en {orden.codigo_orden}. Manufactura pausada.')
    return redirect('detalle_orden', orden_id=orden.id)


@rol_requerido(['OPERARIO', 'PRODUCCION', 'ADMIN'])
@require_POST
def avanzar_etapa(request, orden_id):
    """HU-03 / REQ-F-03 / REQ-F-06: Avanza etapa con control de concurrencia y log inmutable."""
    etapa_esperada_raw = request.POST.get('etapa_actual_id', '').strip()

    with transaction.atomic():
        orden = get_object_or_404(OrdenTrabajo.objects.select_for_update(), id=orden_id)

        if orden.estado_general == 'ANULADA':
            return HttpResponseForbidden('No se puede avanzar una orden anulada.')

        if not orden.diseno_aprobado:
            return HttpResponseForbidden('Bloqueado: no se puede avanzar sin la aprobación de diseño.')

        if request.user.rol == 'OPERARIO' and orden.etapa_actual.nombre_area != request.user.area_especialidad:
            return HttpResponseForbidden('Acceso denegado: esta orden no corresponde a tu área de especialidad.')

        if orden.estado_general == 'TERMINADA':
            messages.info(request, f'La orden {orden.codigo_orden} ya está terminada.')
            return redirect('redireccion_rol')

        if etapa_esperada_raw and str(orden.etapa_actual_id) != etapa_esperada_raw:
            messages.warning(
                request,
                f'La orden {orden.codigo_orden} ya fue actualizada por otro integrante. Revisa su etapa actual.',
            )
            return redirect('redireccion_rol')

        etapa_anterior = orden.etapa_actual
        siguiente_etapa = orden.obtener_siguiente_etapa()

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


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def revertir_etapa(request, orden_id):
    """Administración o Coordinación pueden revertir una orden con control de concurrencia."""
    etapa_esperada_raw = request.POST.get('etapa_actual_id', '').strip()

    with transaction.atomic():
        orden = get_object_or_404(OrdenTrabajo.objects.select_for_update(), id=orden_id)
        if orden.estado_general == 'ANULADA':
            messages.error(request, 'No se puede revertir una orden anulada.')
            return redirect('tablero_admin')

        if etapa_esperada_raw and str(orden.etapa_actual_id) != etapa_esperada_raw:
            messages.warning(
                request,
                f'La orden {orden.codigo_orden} ya cambió de etapa por otra acción reciente. Revisa el tablero actualizado.',
            )
            return redirect('tablero_admin')

        etapa_anterior = Etapa.objects.filter(
            plantilla=orden.plantilla,
            orden_secuencia__lt=orden.etapa_actual.orden_secuencia,
        ).order_by('-orden_secuencia').first()

        if not etapa_anterior:
            messages.warning(request, 'La orden ya se encuentra en su primera etapa.')
            return redirect('tablero_admin')

        etapa_origen = orden.etapa_actual
        orden.etapa_actual = etapa_anterior
        orden.estado_general = 'EN_PROCESO' if orden.diseno_aprobado else 'PENDIENTE'
        orden.save()
        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=etapa_origen,
            etapa_destino=etapa_anterior,
            accion='REVERSION_ETAPA',
            observacion=f'Reversión autorizada ({etapa_origen.nombre_etapa} -> {etapa_anterior.nombre_etapa}).',
        )

    messages.success(request, f'Orden {orden.codigo_orden} revertida a {etapa_anterior.nombre_etapa}.')
    return redirect('tablero_admin')


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def subir_archivo_diseno(request, orden_id):
    """Sube una nueva versión numerada (v1, v2...) de un archivo de diseño."""
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)
    if orden.estado_general in ('TERMINADA', 'ANULADA'):
        messages.error(request, 'No se pueden subir archivos de diseño a una orden terminada o anulada.')
        return redirect('detalle_orden', orden_id=orden.id)

    archivo = request.FILES.get('archivo_diseno')
    comentario = request.POST.get('comentario', '').strip()[:200]

    if not archivo:
        messages.error(request, 'Debes seleccionar un archivo JPG, PNG o PDF.')
        return redirect('detalle_orden', orden_id=orden.id)

    try:
        validar_texto_sin_datos_sensibles(comentario)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('detalle_orden', orden_id=orden.id)

    error = _validar_archivo_diseno(archivo)
    if error:
        messages.error(request, error)
        return redirect('detalle_orden', orden_id=orden.id)

    huella = _calcular_sha256(archivo)
    with transaction.atomic():
        orden_bloqueada = OrdenTrabajo.objects.select_for_update().get(id=orden.id)
        ultima_version = orden_bloqueada.archivos_diseno.aggregate(max_v=Max('version'))['max_v'] or 0
        nueva_version = ultima_version + 1
        ArchivoDiseno.objects.create(
            orden=orden_bloqueada,
            archivo=archivo,
            nombre_original=archivo.name,
            version=nueva_version,
            comentario=comentario or f'Versión {nueva_version}',
            subido_por=request.user,
        )
        AuditoriaEstado.objects.create(
            orden=orden_bloqueada,
            usuario=request.user,
            etapa_origen=orden_bloqueada.etapa_actual,
            etapa_destino=orden_bloqueada.etapa_actual,
            accion='CARGA_DISENO',
            observacion=f'Subió diseño v{nueva_version}: {archivo.name[:80]} [SHA-256: {huella}]',
        )

    messages.success(request, f'Archivo versión v{nueva_version} cargado correctamente.')
    return redirect('detalle_orden', orden_id=orden.id)


@login_required
def ver_archivo_diseno(request, archivo_id):
    """Entrega archivos de diseño solo a usuarios autenticados (también sirve miniaturas)."""
    archivo_obj = get_object_or_404(ArchivoDiseno, id=archivo_id)
    if not archivo_obj.archivo or not os.path.exists(archivo_obj.archivo.path):
        raise Http404('Archivo de diseño no encontrado en el servidor.')
    return FileResponse(
        open(archivo_obj.archivo.path, 'rb'),
        as_attachment=False,
        filename=archivo_obj.nombre_original,
    )


@rol_requerido(['ADMIN', 'PRODUCCION', 'VENDEDOR'])
def descargar_avance_pdf(request, orden_id):
    """Genera un reporte PDF limpio de avance para compartir con el cliente (sin datos internos)."""
    orden = get_object_or_404(
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual').prefetch_related('plantilla__etapas'),
        id=orden_id,
    )
    ahora = timezone.localtime(timezone.now())

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    # Encabezado corporativo
    pdf.set_fill_color(30, 41, 59)
    pdf.rect(0, 0, 210, 32, style='F')
    pdf.set_text_color(255, 255, 255)
    pdf.set_font('Helvetica', 'B', 16)
    pdf.set_xy(15, 9)
    pdf.cell(0, 8, _limpiar_pdf('KotoduoOrganizer - Reporte de Avance de Pedido'), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font('Helvetica', '', 9)
    pdf.set_x(15)
    pdf.cell(
        0,
        6,
        _limpiar_pdf(f'Documento informativo para cliente - Emitido el {ahora.strftime("%d/%m/%Y %H:%M")}'),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    # Resumen general del pedido
    pdf.ln(12)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font('Helvetica', 'B', 13)
    pdf.cell(0, 8, _limpiar_pdf(f'Pedido {orden.codigo_orden} - {orden.descripcion}'), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(2)
    pdf.set_fill_color(248, 250, 252)
    pdf.set_draw_color(226, 232, 240)
    fecha_entrega = orden.fecha_compromiso.strftime('%d/%m/%Y') if orden.fecha_compromiso else 'Por confirmar'
    estado_diseno = 'Aprobado para taller' if orden.diseno_aprobado else 'En revision / por aprobar'

    filas_resumen = [
        ('Rubro / Ruta productiva:', orden.plantilla.nombre_rubro),
        ('Cantidad solicitada:', f'{orden.cantidad_unidades} unidades'),
        ('Estado actual:', f'{orden.get_estado_general_display()} ({orden.porcentaje_avance()}% de avance)'),
        ('Etapa en curso:', orden.etapa_actual.nombre_etapa),
        ('Validacion de diseno:', estado_diseno),
        ('Fecha compromiso:', fecha_entrega),
    ]
    for etiqueta, valor in filas_resumen:
        pdf.set_font('Helvetica', 'B', 10)
        pdf.cell(52, 8, _limpiar_pdf(etiqueta), border=1, fill=True)
        pdf.set_font('Helvetica', '', 10)
        pdf.cell(0, 8, _limpiar_pdf(valor), border=1, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Barra visual de avance
    pdf.ln(6)
    avance = orden.porcentaje_avance()
    pdf.set_font('Helvetica', 'B', 10)
    pdf.cell(0, 6, _limpiar_pdf(f'Progreso productivo: {avance}%'), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    y_barra = pdf.get_y() + 1
    pdf.set_fill_color(226, 232, 240)
    pdf.rect(15, y_barra, 180, 6, style='F')
    if avance > 0:
        if orden.estado_general == 'TERMINADA':
            pdf.set_fill_color(16, 185, 129)
        else:
            pdf.set_fill_color(79, 70, 229)
        pdf.rect(15, y_barra, 180 * (avance / 100.0), 6, style='F')
    pdf.ln(12)

    # Detalle de etapas de la ruta
    pdf.set_font('Helvetica', 'B', 11)
    pdf.cell(0, 8, _limpiar_pdf('Detalle de etapas de fabricacion'), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_fill_color(241, 245, 249)
    pdf.set_font('Helvetica', 'B', 9)
    pdf.cell(16, 8, 'Paso', border=1, fill=True, align='C')
    pdf.cell(76, 8, 'Etapa', border=1, fill=True)
    pdf.cell(48, 8, 'Area', border=1, fill=True)
    pdf.cell(40, 8, 'Estado', border=1, fill=True, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font('Helvetica', '', 9)
    for etapa in orden.plantilla.etapas.all():
        if orden.estado_general == 'ANULADA':
            estado_etapa = 'Anulada'
        elif orden.estado_general == 'TERMINADA' or etapa.orden_secuencia < orden.etapa_actual.orden_secuencia:
            estado_etapa = 'Completada'
        elif etapa.id == orden.etapa_actual.id:
            estado_etapa = 'En curso' if orden.diseno_aprobado else 'Esperando aprobacion'
        else:
            estado_etapa = 'Pendiente'

        pdf.cell(16, 8, str(etapa.orden_secuencia), border=1, align='C')
        pdf.cell(76, 8, _limpiar_pdf(etapa.nombre_etapa), border=1)
        pdf.cell(48, 8, _limpiar_pdf(etapa.get_nombre_area_display()), border=1)
        pdf.cell(40, 8, _limpiar_pdf(estado_etapa), border=1, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if orden.especificaciones:
        pdf.ln(6)
        pdf.set_font('Helvetica', 'B', 10)
        pdf.cell(0, 7, _limpiar_pdf('Especificaciones tecnicas registradas'), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font('Helvetica', '', 9)
        pdf.multi_cell(0, 6, _limpiar_pdf(orden.especificaciones), border=1)

    pdf.ln(8)
    pdf.set_text_color(100, 116, 139)
    pdf.set_font('Helvetica', 'I', 8)
    pdf.cell(
        0,
        5,
        _limpiar_pdf('Reporte generado por KotoduoOrganizer. No incluye informacion interna de personal ni valores comerciales.'),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    contenido_pdf = bytes(pdf.output())
    response = HttpResponse(contenido_pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="avance_{orden.codigo_orden}.pdf"'
    return response


@login_required
def detalle_orden(request, orden_id):
    orden = get_object_or_404(
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual', 'aprobado_por')
        .prefetch_related('archivos_diseno', 'plantilla__etapas'),
        id=orden_id,
    )
    historial = (
        orden.historial_estados.select_related('usuario', 'etapa_origen', 'etapa_destino')
        if request.user.rol == 'ADMIN'
        else None
    )
    return render(
        request,
        'ordenes/detalle_orden.html',
        {
            'orden': orden,
            'historial': historial,
            'etiquetas_accion': ETIQUETAS_ACCION,
        },
    )


@rol_requerido(['VENDEDOR', 'ADMIN', 'PRODUCCION'])
def vista_vendedor(request):
    """HU-06 / REQ-F-07: Consulta de estados e ingreso de pedidos en espera para ventas."""
    busqueda = request.GET.get('q', '').strip()
    estado_filtro = request.GET.get('estado', '').strip().upper()

    ordenes = (
        OrdenTrabajo.objects.select_related('plantilla', 'etapa_actual')
        .prefetch_related('archivos_diseno')
        .exclude(estado_general='ANULADA')
        .order_by('-prioridad', '-fecha_creacion')
    )
    if busqueda:
        ordenes = ordenes.filter(Q(codigo_orden__icontains=busqueda) | Q(descripcion__icontains=busqueda))
    if estado_filtro in ('PENDIENTE', 'EN_PROCESO', 'TERMINADA'):
        ordenes = ordenes.filter(estado_general=estado_filtro)

    plantillas = PlantillaRuta.objects.filter(activa=True).prefetch_related('etapas')
    return render(
        request,
        'ordenes/vista_vendedor.html',
        {
            'ordenes': ordenes,
            'busqueda': busqueda,
            'estado_filtro': estado_filtro,
            'plantillas': plantillas,
        },
    )


@rol_requerido(['ADMIN'])
def vista_auditoria(request):
    """SEG-04: Historial inmutable con filtros por orden/texto, usuario, evento y fecha."""
    q = request.GET.get('q', '').strip()
    usuario_id = request.GET.get('usuario', '').strip()
    accion_filtro = request.GET.get('accion', '').strip()
    fecha_filtro = request.GET.get('fecha', '').strip()

    logs = AuditoriaEstado.objects.select_related('orden', 'usuario', 'etapa_origen', 'etapa_destino')

    if q:
        logs = logs.filter(
            Q(orden__codigo_orden__icontains=q)
            | Q(observacion__icontains=q)
            | Q(usuario__username__icontains=q)
        )
    if usuario_id.isdigit():
        logs = logs.filter(usuario_id=int(usuario_id))
    if accion_filtro:
        logs = logs.filter(accion=accion_filtro)
    if fecha_filtro:
        fecha_obj = parse_date(fecha_filtro)
        if fecha_obj:
            logs = logs.filter(fecha_hora__date=fecha_obj)

    return render(
        request,
        'ordenes/auditoria.html',
        {
            'logs': logs[:150],
            'usuarios_filtro': Usuario.objects.all().order_by('username'),
            'acciones_filtro': list(ETIQUETAS_ACCION.items()),
            'etiquetas_accion': ETIQUETAS_ACCION,
            'filtros': {
                'q': q,
                'usuario': usuario_id,
                'accion': accion_filtro,
                'fecha': fecha_filtro,
            },
        },
    )


@login_required
def api_pulso_estado(request):
    """Endpoint liviano para polling cada 25 s: detecta cambios sin recargar innecesariamente."""
    ultimo_orden = OrdenTrabajo.objects.aggregate(ts=Max('fecha_actualizacion'))['ts']
    ultimo_log = AuditoriaEstado.objects.aggregate(ts=Max('fecha_hora'))['ts']
    ultima_alerta = AlertaInsumo.objects.aggregate(ts=Max('fecha_reporte'))['ts']

    marcas = [m for m in (ultimo_orden, ultimo_log, ultima_alerta) if m is not None]
    ultima_marca = max(marcas).isoformat() if marcas else ''

    return JsonResponse(
        {
            'ultima_marca': ultima_marca,
            'alertas_abiertas': AlertaInsumo.objects.filter(estado='ABIERTA').count(),
        }
    )