from django.contrib import admin
from django.urls import path
from usuarios_app import views as usuarios_views
from ordenes_app import views as ordenes_views
from alertas_app import views as alertas_views

urlpatterns = [
    path('admin/', admin.site.urls),

    # Autenticación, perfil y gestión de equipo
    path('', usuarios_views.login_view, name='login'),
    path('logout/', usuarios_views.logout_view, name='logout'),
    path('inicio/', usuarios_views.redireccion_rol, name='redireccion_rol'),
    path('perfil/', usuarios_views.mi_perfil, name='mi_perfil'),
    path('usuarios/', usuarios_views.gestionar_usuarios, name='gestionar_usuarios'),
    path('usuarios/crear/', usuarios_views.crear_usuario, name='crear_usuario'),
    path('usuarios/<int:user_id>/editar/', usuarios_views.editar_usuario, name='editar_usuario'),
    path('usuarios/<int:user_id>/estado/', usuarios_views.alternar_estado_usuario, name='alternar_estado_usuario'),
    path('usuarios/<int:user_id>/clave/', usuarios_views.restablecer_clave_usuario, name='restablecer_clave_usuario'),
    path('usuarios/plantilla-csv/', usuarios_views.descargar_plantilla_csv, name='descargar_plantilla_csv'),
    path('usuarios/importar-csv/', usuarios_views.importar_usuarios_csv, name='importar_usuarios_csv'),

    # Órdenes, Kanban, Diseños, PDF, Auditoría y Pulso en vivo
    path('taller/', ordenes_views.bandeja_operario, name='bandeja_operario'),
    path('tablero/', ordenes_views.tablero_admin, name='tablero_admin'),
    path('ordenes/crear/', ordenes_views.crear_orden, name='crear_orden'),
    path('ordenes/<int:orden_id>/', ordenes_views.detalle_orden, name='detalle_orden'),
    path('ordenes/<int:orden_id>/pdf/', ordenes_views.descargar_avance_pdf, name='descargar_avance_pdf'),
    path('ordenes/<int:orden_id>/editar/', ordenes_views.editar_orden, name='editar_orden'),
    path('ordenes/<int:orden_id>/anular/', ordenes_views.anular_orden, name='anular_orden'),
    path('ordenes/<int:orden_id>/aprobar/', ordenes_views.aprobar_diseno, name='aprobar_diseno'),
    path('ordenes/<int:orden_id>/rechazar/', ordenes_views.rechazar_diseno, name='rechazar_diseno'),
    path('ordenes/<int:orden_id>/avanzar/', ordenes_views.avanzar_etapa, name='avanzar_etapa'),
    path('ordenes/<int:orden_id>/revertir/', ordenes_views.revertir_etapa, name='revertir_etapa'),
    path('ordenes/<int:orden_id>/diseno/', ordenes_views.subir_archivo_diseno, name='subir_archivo_diseno'),
    path('disenos/<int:archivo_id>/ver/', ordenes_views.ver_archivo_diseno, name='ver_archivo_diseno'),
    path('vendedor/', ordenes_views.vista_vendedor, name='vista_vendedor'),
    path('auditoria/', ordenes_views.vista_auditoria, name='vista_auditoria'),
    path('api/pulso-estado/', ordenes_views.api_pulso_estado, name='api_pulso_estado'),

    # Alertas y catálogo de insumos críticos
    path('alertas/reportar/', alertas_views.reportar_insumo, name='reportar_insumo'),
    path('alertas/', alertas_views.panel_alertas, name='panel_alertas'),
    path('alertas/<int:alerta_id>/resolver/', alertas_views.resolver_alerta, name='resolver_alerta'),
    path('insumos/crear/', alertas_views.crear_insumo, name='crear_insumo'),
    path('insumos/<int:insumo_id>/editar/', alertas_views.editar_insumo, name='editar_insumo'),
    path('insumos/<int:insumo_id>/estado/', alertas_views.alternar_estado_insumo, name='alternar_estado_insumo'),
    path('insumos/<int:insumo_id>/eliminar/', alertas_views.eliminar_insumo, name='eliminar_insumo'),
]