from django.contrib import admin
from django.urls import path
from usuarios_app import views as usuarios_views
from ordenes_app import views as ordenes_views
from alertas_app import views as alertas_views

urlpatterns = [
    path('admin/', admin.site.urls),

    # Autenticación y gestión de usuarios
    path('', usuarios_views.login_view, name='login'),
    path('logout/', usuarios_views.logout_view, name='logout'),
    path('inicio/', usuarios_views.redireccion_rol, name='redireccion_rol'),
    path('usuarios/', usuarios_views.gestionar_usuarios, name='gestionar_usuarios'),
    path('usuarios/<int:user_id>/estado/', usuarios_views.alternar_estado_usuario, name='alternar_estado_usuario'),
    path('usuarios/<int:user_id>/clave/', usuarios_views.restablecer_clave_usuario, name='restablecer_clave_usuario'),

    # Órdenes, Kanban, Diseños y Auditoría
    path('taller/', ordenes_views.bandeja_operario, name='bandeja_operario'),
    path('tablero/', ordenes_views.tablero_admin, name='tablero_admin'),
    path('ordenes/crear/', ordenes_views.crear_orden, name='crear_orden'),
    path('ordenes/<int:orden_id>/', ordenes_views.detalle_orden, name='detalle_orden'),
    path('ordenes/<int:orden_id>/aprobar/', ordenes_views.aprobar_diseno, name='aprobar_diseno'),
    path('ordenes/<int:orden_id>/avanzar/', ordenes_views.avanzar_etapa, name='avanzar_etapa'),
    path('ordenes/<int:orden_id>/revertir/', ordenes_views.revertir_etapa, name='revertir_etapa'),
    path('ordenes/<int:orden_id>/diseno/', ordenes_views.subir_archivo_diseno, name='subir_archivo_diseno'),
    path('disenos/<int:archivo_id>/ver/', ordenes_views.ver_archivo_diseno, name='ver_archivo_diseno'),
    path('vendedor/', ordenes_views.vista_vendedor, name='vista_vendedor'),
    path('auditoria/', ordenes_views.vista_auditoria, name='vista_auditoria'),

    # Alertas de insumos críticos
    path('alertas/reportar/', alertas_views.reportar_insumo, name='reportar_insumo'),
    path('alertas/', alertas_views.panel_alertas, name='panel_alertas'),
    path('alertas/<int:alerta_id>/resolver/', alertas_views.resolver_alerta, name='resolver_alerta'),
]