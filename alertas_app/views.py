from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ordenes_app.models import AuditoriaEstado, OrdenTrabajo
from ordenes_app.validators import validar_texto_sin_datos_sensibles
from usuarios_app.decorators import rol_requerido
from .models import AlertaInsumo, Insumo


@rol_requerido(['OPERARIO', 'PRODUCCION', 'ADMIN'])
def reportar_insumo(request):
    """UI-03 / HU-04: Reporte rápido de falta de insumo crítico sin duplicados abiertos."""
    if request.method == 'POST':
        insumo_id = request.POST.get('insumo_id')
        urgencia = request.POST.get('urgencia', 'ALTA')
        detalle = request.POST.get('detalle', '').strip()[:250]
        orden_id = request.POST.get('orden_id')

        insumo = get_object_or_404(Insumo, id=insumo_id, activo=True)
        orden = OrdenTrabajo.objects.filter(id=orden_id).first() if orden_id else None

        try:
            validar_texto_sin_datos_sensibles(detalle)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
            return redirect('reportar_insumo')

        if AlertaInsumo.objects.filter(insumo=insumo, estado='ABIERTA').exists():
            messages.warning(
                request,
                f'Ya existe una alerta abierta por "{insumo.nombre}". Administración ya fue notificada.',
            )
            return redirect('redireccion_rol')

        urgencia_limpia = urgencia if urgencia in ('MEDIA', 'ALTA', 'CRITICA') else 'ALTA'
        AlertaInsumo.objects.create(
            insumo=insumo,
            orden_relacionada=orden,
            reportado_por=request.user,
            urgencia=urgencia_limpia,
            detalle=detalle,
        )
        AuditoriaEstado.objects.create(
            orden=orden,
            usuario=request.user,
            etapa_origen=orden.etapa_actual if orden else None,
            etapa_destino=orden.etapa_actual if orden else None,
            accion='ALERTA_INSUMO',
            observacion=f'Reportó faltante de {insumo.nombre} (Urgencia: {urgencia_limpia}).',
        )
        messages.success(request, f'Alerta enviada: falta de {insumo.nombre}.')
        return redirect('redireccion_rol')

    insumos = Insumo.objects.filter(activo=True).order_by('nombre')
    insumos_con_alerta = set(
        AlertaInsumo.objects.filter(estado='ABIERTA').values_list('insumo_id', flat=True)
    )
    ordenes_activas = OrdenTrabajo.objects.exclude(
        estado_general__in=('TERMINADA', 'ANULADA')
    )[:20]
    return render(
        request,
        'alertas/reportar_insumo.html',
        {
            'insumos': insumos,
            'insumos_con_alerta': insumos_con_alerta,
            'ordenes_activas': ordenes_activas,
        },
    )


@rol_requerido(['ADMIN', 'PRODUCCION'])
def panel_alertas(request):
    """REQ-F-05: Consolidado preventivo de alertas y catálogo de insumos."""
    abiertas = AlertaInsumo.objects.select_related(
        'insumo', 'reportado_por', 'orden_relacionada'
    ).filter(estado='ABIERTA')
    resueltas = AlertaInsumo.objects.select_related(
        'insumo', 'reportado_por', 'resuelto_por'
    ).filter(estado='RESUELTA')[:20]

    catalogo_insumos = Insumo.objects.annotate(
        total_alertas=Count('alertas'),
        alertas_abiertas=Count('alertas', filter=Q(alertas__estado='ABIERTA')),
    ).order_by('-activo', '-alertas_abiertas', '-total_alertas', 'nombre')

    return render(
        request,
        'alertas/panel_alertas.html',
        {
            'abiertas': abiertas,
            'resueltas': resueltas,
            'catalogo_insumos': catalogo_insumos,
        },
    )


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def resolver_alerta(request, alerta_id):
    alerta = get_object_or_404(AlertaInsumo, id=alerta_id)
    if alerta.estado != 'RESUELTA':
        alerta.estado = 'RESUELTA'
        alerta.resuelto_por = request.user
        alerta.fecha_resolucion = timezone.now()
        alerta.save()
        AuditoriaEstado.objects.create(
            orden=alerta.orden_relacionada,
            usuario=request.user,
            etapa_origen=None,
            etapa_destino=None,
            accion='ALERTA_RESUELTA',
            observacion=f'Resolvió alerta de insumo: {alerta.insumo.nombre}.',
        )
        messages.success(request, f'Alerta de {alerta.insumo.nombre} marcada como resuelta.')
    return redirect('panel_alertas')


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def crear_insumo(request):
    """Permite a Administración o Coordinación sumar nuevos materiales al catálogo."""
    nombre = request.POST.get('nombre', '').strip()[:100]
    categoria = request.POST.get('categoria', '').strip()[:50] or 'General'

    if len(nombre) < 3:
        messages.error(request, 'El nombre del insumo debe tener al menos 3 caracteres.')
        return redirect('panel_alertas')

    try:
        validar_texto_sin_datos_sensibles(nombre)
        validar_texto_sin_datos_sensibles(categoria)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('panel_alertas')

    if Insumo.objects.filter(nombre__iexact=nombre).exists():
        messages.warning(request, f'El insumo "{nombre}" ya existe en el catálogo.')
        return redirect('panel_alertas')

    insumo = Insumo.objects.create(nombre=nombre, categoria=categoria, activo=True)
    AuditoriaEstado.objects.create(
        orden=None,
        usuario=request.user,
        etapa_origen=None,
        etapa_destino=None,
        accion='GESTION_INSUMO',
        observacion=f'Agregó insumo al catálogo: {insumo.nombre} ({insumo.categoria}).',
    )
    messages.success(request, f'Insumo "{insumo.nombre}" agregado al catálogo.')
    return redirect('panel_alertas')


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def editar_insumo(request, insumo_id):
    """Permite corregir el nombre o categoría de un insumo sin perder su historial."""
    insumo = get_object_or_404(Insumo, id=insumo_id)
    nombre_anterior = insumo.nombre
    nuevo_nombre = request.POST.get('nombre', '').strip()[:100]
    nueva_categoria = request.POST.get('categoria', '').strip()[:50] or insumo.categoria

    if len(nuevo_nombre) < 3:
        messages.error(request, 'El nombre del insumo debe tener al menos 3 caracteres.')
        return redirect('panel_alertas')

    try:
        validar_texto_sin_datos_sensibles(nuevo_nombre)
        validar_texto_sin_datos_sensibles(nueva_categoria)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('panel_alertas')

    if Insumo.objects.filter(nombre__iexact=nuevo_nombre).exclude(id=insumo.id).exists():
        messages.error(request, f'Ya existe otro insumo con el nombre "{nuevo_nombre}".')
        return redirect('panel_alertas')

    insumo.nombre = nuevo_nombre
    insumo.categoria = nueva_categoria
    insumo.save()

    AuditoriaEstado.objects.create(
        orden=None,
        usuario=request.user,
        etapa_origen=None,
        etapa_destino=None,
        accion='GESTION_INSUMO',
        observacion=f'Editó insumo: "{nombre_anterior}" -> "{insumo.nombre}" ({insumo.categoria}).',
    )
    messages.success(request, f'Insumo actualizado a "{insumo.nombre}".')
    return redirect('panel_alertas')


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def alternar_estado_insumo(request, insumo_id):
    """Activa o pausa un insumo en el catálogo sin borrarlo de alertas históricas."""
    insumo = get_object_or_404(Insumo, id=insumo_id)
    insumo.activo = not insumo.activo
    insumo.save()
    estado = 'activado' if insumo.activo else 'pausado'
    AuditoriaEstado.objects.create(
        orden=None,
        usuario=request.user,
        etapa_origen=None,
        etapa_destino=None,
        accion='GESTION_INSUMO',
        observacion=f'Insumo "{insumo.nombre}" {estado}.',
    )
    messages.success(request, f'Insumo "{insumo.nombre}" {estado}.')
    return redirect('panel_alertas')


@rol_requerido(['ADMIN'])
@require_POST
def eliminar_insumo(request, insumo_id):
    """Solo Administración puede borrar un insumo, siempre que no tenga alertas históricas."""
    insumo = get_object_or_404(Insumo, id=insumo_id)
    if insumo.alertas.exists():
        messages.error(
            request,
            f'No se puede eliminar "{insumo.nombre}" porque tiene alertas registradas. Puedes editar su nombre o pausarlo.',
        )
        return redirect('panel_alertas')

    nombre = insumo.nombre
    insumo.delete()
    AuditoriaEstado.objects.create(
        orden=None,
        usuario=request.user,
        etapa_origen=None,
        etapa_destino=None,
        accion='GESTION_INSUMO',
        observacion=f'Eliminó insumo sin alertas históricas: "{nombre}".',
    )
    messages.success(request, f'Insumo "{nombre}" eliminado del catálogo.')
    return redirect('panel_alertas')