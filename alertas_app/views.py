from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ordenes_app.models import OrdenTrabajo
from usuarios_app.decorators import rol_requerido
from .models import AlertaInsumo, Insumo


@rol_requerido(['OPERARIO', 'PRODUCCION', 'ADMIN'])
def reportar_insumo(request):
    """UI-03 / HU-04: Reporte rápido de falta de insumo crítico en 1 clic."""
    if request.method == 'POST':
        insumo_id = request.POST.get('insumo_id')
        urgencia = request.POST.get('urgencia', 'ALTA')
        detalle = request.POST.get('detalle', '').strip()
        orden_id = request.POST.get('orden_id')

        insumo = get_object_or_404(Insumo, id=insumo_id, activo=True)
        orden = OrdenTrabajo.objects.filter(id=orden_id).first() if orden_id else None

        AlertaInsumo.objects.create(
            insumo=insumo,
            orden_relacionada=orden,
            reportado_por=request.user,
            urgencia=urgencia if urgencia in ('MEDIA', 'ALTA', 'CRITICA') else 'ALTA',
            detalle=detalle,
        )
        messages.success(request, f'Alerta enviada a Administración: falta de {insumo.nombre}.')
        return redirect('redireccion_rol')

    insumos = Insumo.objects.filter(activo=True)
    ordenes_activas = OrdenTrabajo.objects.exclude(estado_general='TERMINADA')[:20]
    return render(
        request,
        'alertas/reportar_insumo.html',
        {'insumos': insumos, 'ordenes_activas': ordenes_activas},
    )


@rol_requerido(['ADMIN', 'PRODUCCION'])
def panel_alertas(request):
    """REQ-F-05: Consolidado de alertas visible solo para Administración y Producción."""
    abiertas = AlertaInsumo.objects.select_related('insumo', 'reportado_por', 'orden_relacionada').filter(estado='ABIERTA')
    resueltas = AlertaInsumo.objects.select_related('insumo', 'reportado_por', 'resuelto_por').filter(estado='RESUELTA')[:20]
    return render(request, 'alertas/panel_alertas.html', {'abiertas': abiertas, 'resueltas': resueltas})


@rol_requerido(['ADMIN', 'PRODUCCION'])
@require_POST
def resolver_alerta(request, alerta_id):
    alerta = get_object_or_404(AlertaInsumo, id=alerta_id)
    alerta.estado = 'RESUELTA'
    alerta.resuelto_por = request.user
    alerta.fecha_resolucion = timezone.now()
    alerta.save()
    messages.success(request, f'Alerta de {alerta.insumo.nombre} marcada como resuelta.')
    return redirect('panel_alertas')