from django.core.management.base import BaseCommand
from django.utils import timezone
from usuarios_app.models import Usuario
from ordenes_app.models import PlantillaRuta, Etapa, OrdenTrabajo, AuditoriaEstado
from alertas_app.models import Insumo, AlertaInsumo


class Command(BaseCommand):
    help = 'Carga datos iniciales de prueba para KotoduoOrganizer con contraseñas Argon2.'

    def handle(self, *args, **options):
        # 1. Usuarios con los 4 roles RBAC (clave común de pruebas: Kotoduo2026!)
        usuarios_data = [
            ('admin_rene', 'René', 'López', 'ADMIN', 'GENERAL', True),
            ('prod_bianca', 'Bianca', 'Producción', 'PRODUCCION', 'GENERAL', False),
            ('op_sublimacion', 'Jorge', 'Faúndez', 'OPERARIO', 'SUBLIMACION', False),
            ('op_confeccion', 'Sebastián', 'Valderrama', 'OPERARIO', 'CONFECCION', False),
            ('op_letreros', 'Carlos', 'Mendoza', 'OPERARIO', 'LETREROS', False),
            ('vendedor_koto', 'Koto', 'Ventas', 'VENDEDOR', 'GENERAL', False),
        ]

        usuarios = {}
        for username, first, last, rol, area, is_super in usuarios_data:
            user, created = Usuario.objects.get_or_create(
                username=username,
                defaults={
                    'first_name': first,
                    'last_name': last,
                    'rol': rol,
                    'area_especialidad': area,
                    'is_staff': is_super,
                    'is_superuser': is_super,
                },
            )
            if created:
                user.set_password('Kotoduo2026!')
                user.save()
            usuarios[username] = user

        # 2. Plantillas de rutas productivas y etapas secuenciales
        rutas = {
            'Sublimación Textil': [
                ('Impresión y Sublimación', 'SUBLIMACION'),
                ('Corte y Confección', 'CONFECCION'),
                ('Control de Calidad y Empaque', 'TERMINACION'),
            ],
            'Confección Uniformes': [
                ('Trazado y Confección', 'CONFECCION'),
                ('Estampado / Detalles', 'SUBLIMACION'),
                ('Terminación Final', 'TERMINACION'),
            ],
            'Fabricación Letreros': [
                ('Diseño y Vectorizado', 'DISENO'),
                ('Impresión y Montaje Letrero', 'LETREROS'),
                ('Revisión Final', 'TERMINACION'),
            ],
        }

        plantillas = {}
        for nombre_rubro, lista_etapas in rutas.items():
            plantilla, _ = PlantillaRuta.objects.get_or_create(nombre_rubro=nombre_rubro)
            plantillas[nombre_rubro] = plantilla
            for idx, (nombre_etapa, area) in enumerate(lista_etapas, start=1):
                Etapa.objects.get_or_create(
                    plantilla=plantilla,
                    orden_secuencia=idx,
                    defaults={'nombre_etapa': nombre_etapa, 'nombre_area': area},
                )

        # 3. Insumos críticos
        insumos_data = [
            ('Tinta Plotter Cyan', 'Sublimación'),
            ('Tinta Plotter Magenta', 'Sublimación'),
            ('Papel de Sublimación 100m', 'Sublimación'),
            ('Tela Dryfit Blanca', 'Confección'),
            ('Vinilo Adhesivo Exterior', 'Letreros'),
        ]
        insumos = {}
        for nombre, cat in insumos_data:
            ins, _ = Insumo.objects.get_or_create(nombre=nombre, defaults={'categoria': cat})
            insumos[nombre] = ins

        # 4. Órdenes de trabajo de prueba (mezcla de aprobadas y bloqueadas)
        ordenes_data = [
            ('KOT-1201', 'Poleras Deportivas Colegio Sur (30 u.)', 'Tela Dryfit, tallas S-XL, cuello V.', 'Sublimación Textil', 1, True, 'EN_PROCESO'),
            ('KOT-1202', 'Banderas Publicitarias Evento Municipal', '2x1 metros, doble costura lateral.', 'Sublimación Textil', 1, False, 'PENDIENTE'),
            ('KOT-1203', 'Uniformes Institucionales Fundación', 'Polerones con bordado frontal.', 'Confección Uniformes', 1, True, 'EN_PROCESO'),
            ('KOT-1204', 'Letrero Acrílico Fachada Local Centro', '180x60 cm con iluminación LED.', 'Fabricación Letreros', 2, True, 'EN_PROCESO'),
            ('KOT-1205', 'Pendones Roller Feria Escolar (5 u.)', 'Lona mate 80x200 cm.', 'Fabricación Letreros', 1, False, 'PENDIENTE'),
        ]

        for codigo, desc, espec, rubro, seq, aprobada, estado in ordenes_data:
            plantilla = plantillas[rubro]
            etapa = plantilla.etapas.get(orden_secuencia=seq)
            orden, created = OrdenTrabajo.objects.get_or_create(
                codigo_orden=codigo,
                defaults={
                    'descripcion': desc,
                    'especificaciones': espec,
                    'plantilla': plantilla,
                    'etapa_actual': etapa,
                    'estado_general': estado,
                    'diseno_aprobado': aprobada,
                    'aprobado_por': usuarios['admin_rene'] if aprobada else None,
                    'fecha_aprobacion': timezone.now() if aprobada else None,
                    'creado_por': usuarios['admin_rene'],
                },
            )
            if created:
                AuditoriaEstado.objects.create(
                    orden=orden,
                    usuario=usuarios['admin_rene'],
                    etapa_origen=None,
                    etapa_destino=etapa,
                    accion='CREACION_ORDEN',
                    observacion='Carga inicial de orden en sistema.',
                )

        # 5. Una alerta inicial de ejemplo (tinta del plotter del diagnóstico)
        if not AlertaInsumo.objects.exists():
            AlertaInsumo.objects.create(
                insumo=insumos['Tinta Plotter Cyan'],
                reportado_por=usuarios['op_sublimacion'],
                urgencia='CRITICA',
                detalle='Nivel bajo el 15% durante tiraje de poleras.',
            )

        self.stdout.write(self.style.SUCCESS('Datos iniciales de KotoduoOrganizer cargados correctamente (Argon2 activo).'))