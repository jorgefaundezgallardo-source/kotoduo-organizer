import hashlib
from io import BytesIO
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.urls import reverse

from alertas_app.models import AlertaInsumo, Insumo
from ordenes_app.models import ArchivoDiseno, AuditoriaEstado, Etapa, OrdenTrabajo, PlantillaRuta
from usuarios_app.models import Usuario


@pytest.fixture
def datos_base(db):
    admin = Usuario.objects.create_user(
        username='admin_test',
        password='PasswordSegura2026!',
        rol='ADMIN',
        area_especialidad='GENERAL',
        is_staff=True,
        is_superuser=True,
    )
    produccion = Usuario.objects.create_user(
        username='prod_test',
        password='PasswordSegura2026!',
        rol='PRODUCCION',
        area_especialidad='GENERAL',
    )
    operario = Usuario.objects.create_user(
        username='op_test',
        password='PasswordSegura2026!',
        rol='OPERARIO',
        area_especialidad='SUBLIMACION',
    )
    vendedor = Usuario.objects.create_user(
        username='vend_test',
        password='PasswordSegura2026!',
        rol='VENDEDOR',
        area_especialidad='GENERAL',
    )

    plantilla = PlantillaRuta.objects.create(nombre_rubro='Sublimación Test')
    etapa1 = Etapa.objects.create(
        plantilla=plantilla, nombre_etapa='Impresión', nombre_area='SUBLIMACION', orden_secuencia=1
    )
    etapa2 = Etapa.objects.create(
        plantilla=plantilla, nombre_etapa='Confección', nombre_area='CONFECCION', orden_secuencia=2
    )

    orden_aprobada = OrdenTrabajo.objects.create(
        codigo_orden='KOT-9001',
        descripcion='Poleras Prueba Aprobada',
        plantilla=plantilla,
        etapa_actual=etapa1,
        estado_general='EN_PROCESO',
        diseno_aprobado=True,
        aprobado_por=admin,
        creado_por=admin,
    )
    orden_bloqueada = OrdenTrabajo.objects.create(
        codigo_orden='KOT-9002',
        descripcion='Banderas Sin Aprobar',
        plantilla=plantilla,
        etapa_actual=etapa1,
        estado_general='PENDIENTE',
        diseno_aprobado=False,
        creado_por=admin,
    )
    insumo = Insumo.objects.create(nombre='Tinta Plotter Cyan', categoria='Sublimación')

    return {
        'admin': admin,
        'produccion': produccion,
        'operario': operario,
        'vendedor': vendedor,
        'plantilla': plantilla,
        'etapa1': etapa1,
        'etapa2': etapa2,
        'orden_aprobada': orden_aprobada,
        'orden_bloqueada': orden_bloqueada,
        'insumo': insumo,
    }


@pytest.mark.django_db
def test_cp01_autenticacion_y_redireccion_rol(datos_base):
    """CP-01 (REQ-NF-01): Login válido autentica y redirige según rol Operario."""
    client = Client()
    resp = client.post(reverse('login'), {'username': 'op_test', 'password': 'PasswordSegura2026!'})
    assert resp.status_code == 302
    assert resp.url == reverse('redireccion_rol')

    resp_dest = client.get(resp.url)
    assert resp_dest.status_code == 302
    assert resp_dest.url == reverse('bandeja_operario')


@pytest.mark.django_db
def test_cp02_contrasena_cifrada_argon2(datos_base):
    """CP-02 (SEG-02): Las contraseñas en BD usan hash Argon2 y jamás texto plano."""
    usuario = Usuario.objects.get(username='op_test')
    assert usuario.password.startswith('argon2$argon2id$')
    assert 'PasswordSegura2026!' not in usuario.password


@pytest.mark.django_db
def test_cp03_bloqueo_avance_sin_aprobacion_diseno(datos_base):
    """CP-03 (REQ-F-06): Operario no puede avanzar una orden con diseno_aprobado=False (HTTP 403)."""
    client = Client()
    client.force_login(datos_base['operario'])
    orden = datos_base['orden_bloqueada']

    resp = client.post(reverse('avanzar_etapa', args=[orden.id]))
    assert resp.status_code == 403
    orden.refresh_from_db()
    assert orden.etapa_actual == datos_base['etapa1']


@pytest.mark.django_db
def test_cp04_avance_exitoso_y_registro_auditoria(datos_base):
    """CP-04 (REQ-F-03): Avanzar orden aprobada actualiza etapa y crea registro en AuditoriaEstado."""
    client = Client()
    client.force_login(datos_base['operario'])
    orden = datos_base['orden_aprobada']

    resp = client.post(reverse('avanzar_etapa', args=[orden.id]))
    assert resp.status_code == 302

    orden.refresh_from_db()
    assert orden.etapa_actual == datos_base['etapa2']
    log = AuditoriaEstado.objects.filter(orden=orden, accion='AVANCE_ETAPA').first()
    assert log is not None
    assert log.usuario == datos_base['operario']
    assert log.etapa_destino == datos_base['etapa2']


@pytest.mark.django_db
def test_cp05_vendedor_no_puede_aprobar_diseno(datos_base):
    """CP-05 (SEG-01): Intento de elevación de privilegios por Vendedor devuelve HTTP 403."""
    client = Client()
    client.force_login(datos_base['vendedor'])
    orden = datos_base['orden_bloqueada']

    resp = client.post(reverse('aprobar_diseno', args=[orden.id]))
    assert resp.status_code == 403
    orden.refresh_from_db()
    assert orden.diseno_aprobado is False


@pytest.mark.django_db
def test_cp07_inmutabilidad_bitacora_y_acceso_restringido(datos_base):
    """CP-07 (SEG-04): Bloquea acceso a /auditoria/, save/delete, QuerySet.update/delete y SQL directo vía triggers."""
    client = Client()
    client.force_login(datos_base['operario'])
    resp = client.get(reverse('vista_auditoria'))
    assert resp.status_code == 403

    log = AuditoriaEstado.objects.create(
        orden=datos_base['orden_aprobada'],
        usuario=datos_base['admin'],
        etapa_destino=datos_base['etapa1'],
        accion='CREACION_ORDEN',
        observacion='Registro original',
    )

    # 1. Bloqueo a nivel de modelo
    with pytest.raises(ValueError):
        log.observacion = 'Intento de alteración'
        log.save()
    with pytest.raises(ValueError):
        log.delete()

    # 2. Bloqueo a nivel de QuerySet masivo (ORM)
    with pytest.raises(ValueError):
        AuditoriaEstado.objects.filter(pk=log.pk).update(observacion='Alteración masiva')
    with pytest.raises(ValueError):
        AuditoriaEstado.objects.filter(pk=log.pk).delete()

    # 3. Bloqueo a nivel de motor de base de datos (triggers BEFORE UPDATE / BEFORE DELETE)
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE auditoria_estado SET observacion = 'SQL directo' WHERE id_log = %s",
                    [log.pk],
                )
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM auditoria_estado WHERE id_log = %s", [log.pk])

    log.refresh_from_db()
    assert log.observacion == 'Registro original'


@pytest.mark.django_db
def test_cp08_validacion_archivos_diseno_y_rechazo_malicioso(datos_base):
    """CP-08 (Seguridad Archivos): Rechaza ejecutables .exe y acepta imágenes PNG válidas versionadas."""
    client = Client()
    client.force_login(datos_base['admin'])
    orden = datos_base['orden_aprobada']

    archivo_malicioso = SimpleUploadedFile('virus.exe', b'MZ-fake-binary', content_type='application/octet-stream')
    client.post(reverse('subir_archivo_diseno', args=[orden.id]), {'archivo_diseno': archivo_malicioso})
    assert ArchivoDiseno.objects.filter(orden=orden).count() == 0

    buffer = BytesIO()
    Image.new('RGB', (20, 20), color='blue').save(buffer, format='PNG')
    buffer.seek(0)
    imagen_valida = SimpleUploadedFile('logo.png', buffer.read(), content_type='image/png')
    client.post(reverse('subir_archivo_diseno', args=[orden.id]), {'archivo_diseno': imagen_valida})
    assert ArchivoDiseno.objects.filter(orden=orden, version=1).exists()


@pytest.mark.django_db
def test_cp09_proteccion_csrf_y_sql_injection(datos_base):
    """CP-09 (SEG-03 / OWASP A03): Rechaza POST sin token CSRF (403) y neutraliza inyección SQL en buscador."""
    client_csrf = Client(enforce_csrf_checks=True)
    resp_csrf = client_csrf.post(reverse('login'), {'username': 'op_test', 'password': 'PasswordSegura2026!'})
    assert resp_csrf.status_code == 403

    client = Client()
    client.force_login(datos_base['vendedor'])
    payload_sqli = "' OR '1'='1; DROP TABLE orden_trabajo; --"
    resp_sqli = client.get(reverse('vista_vendedor'), {'q': payload_sqli})
    assert resp_sqli.status_code == 200
    assert OrdenTrabajo.objects.count() == 2


@pytest.mark.django_db
def test_cp10_bloqueo_fuerza_bruta_axes_y_alerta_insumo(datos_base):
    """CP-10 (Fuerza Bruta + HU-04): Bloquea tras 5 intentos fallidos y permite reportar alerta de insumo."""
    client = Client()
    for _ in range(5):
        client.post(reverse('login'), {'username': 'vendedor_ataque', 'password': 'ClaveIncorrecta1!'})
    resp_bloqueo = client.post(reverse('login'), {'username': 'vendedor_ataque', 'password': 'ClaveIncorrecta1!'})
    assert resp_bloqueo.status_code == 429

    client.force_login(datos_base['operario'])
    resp_alerta = client.post(
        reverse('reportar_insumo'),
        {'insumo_id': datos_base['insumo'].id, 'urgencia': 'CRITICA', 'detalle': 'Queda poca tinta'},
    )
    assert resp_alerta.status_code == 302
    assert AlertaInsumo.objects.filter(insumo=datos_base['insumo'], estado='ABIERTA').exists()


@pytest.mark.django_db
def test_cp11_bloqueo_montos_y_datos_sensibles_al_crear_orden(datos_base):
    """CP-11 (Ley 19.628): Bloquea precios, correos, teléfonos y RUT; permite orden válida con prioridad y cantidad."""
    client = Client()
    client.force_login(datos_base['admin'])
    plantilla = datos_base['plantilla']
    url = reverse('crear_orden')

    intentos_bloqueados = [
        {'descripcion': 'Poleras $45.000', 'especificaciones': 'Tela dryfit'},
        {'descripcion': 'Poleras Club', 'especificaciones': 'Escribir a cliente@correo.cl'},
        {'descripcion': 'Banderas Evento', 'especificaciones': 'Llamar al +56 9 8765 4321'},
        {'descripcion': 'Uniformes', 'especificaciones': 'RUT 18.456.789-K'},
    ]
    for datos in intentos_bloqueados:
        client.post(url, {'plantilla_id': plantilla.id, 'cantidad_unidades': 10, **datos})
    assert OrdenTrabajo.objects.count() == 2

    resp = client.post(
        url,
        {
            'plantilla_id': plantilla.id,
            'descripcion': 'Poleras Deportivas Colegio Sur',
            'especificaciones': 'Tela dryfit azul marino, tallas M y L',
            'cantidad_unidades': 40,
            'prioridad': 'URGENTE',
        },
    )
    assert resp.status_code == 302
    assert OrdenTrabajo.objects.count() == 3
    nueva = OrdenTrabajo.objects.get(descripcion='Poleras Deportivas Colegio Sur')
    assert nueva.prioridad == 'URGENTE'
    assert nueva.cantidad_unidades == 40
    assert nueva.diseno_aprobado is False


@pytest.mark.django_db
def test_cp12_correccion_diseno_y_anulacion_con_auditoria(datos_base):
    """CP-12: Pedir corrección pausa manufactura; anular orden impide avanzar y guarda motivo en historial."""
    client = Client()
    client.force_login(datos_base['admin'])
    orden = datos_base['orden_aprobada']

    client.post(
        reverse('rechazar_diseno', args=[orden.id]),
        {'observacion_diseno': 'Ajustar tamaño del escudo frontal'},
    )
    orden.refresh_from_db()
    assert orden.diseno_aprobado is False
    assert orden.estado_general == 'PENDIENTE'
    assert AuditoriaEstado.objects.filter(orden=orden, accion='CORRECCION_DISENO').exists()

    client.post(
        reverse('anular_orden', args=[orden.id]),
        {'motivo_anulacion': 'Pedido ingresado por duplicado'},
    )
    orden.refresh_from_db()
    assert orden.estado_general == 'ANULADA'
    assert AuditoriaEstado.objects.filter(orden=orden, accion='ANULACION_ORDEN').exists()

    resp_avance = client.post(reverse('avanzar_etapa', args=[orden.id]))
    assert resp_avance.status_code == 403


@pytest.mark.django_db
def test_cp13_prevencion_alertas_duplicadas_y_catalogo_insumos(datos_base):
    """CP-13: Evita alertas duplicadas abiertas y restringe la gestión del catálogo a Admin/Coordinación."""
    client = Client()
    client.force_login(datos_base['operario'])

    for _ in range(2):
        client.post(
            reverse('reportar_insumo'),
            {'insumo_id': datos_base['insumo'].id, 'urgencia': 'ALTA', 'detalle': 'Queda poco'},
        )
    assert AlertaInsumo.objects.filter(insumo=datos_base['insumo'], estado='ABIERTA').count() == 1

    resp_op = client.post(reverse('crear_insumo'), {'nombre': 'Tela Softshell', 'categoria': 'Confección'})
    assert resp_op.status_code == 403

    client.force_login(datos_base['admin'])
    client.post(reverse('crear_insumo'), {'nombre': 'Tela Softshell', 'categoria': 'Confección'})
    nuevo = Insumo.objects.get(nombre='Tela Softshell')
    assert nuevo.activo is True

    client.post(reverse('alternar_estado_insumo', args=[nuevo.id]))
    nuevo.refresh_from_db()
    assert nuevo.activo is False


@pytest.mark.django_db
def test_cp14_traspaso_admin_revocacion_y_cambio_clave_propia(datos_base):
    """CP-14: Traspaso de mando revoca is_staff/is_superuser al exjefe y cada usuario cambia su propia clave."""
    client = Client()
    client.force_login(datos_base['admin'])

    client.post(
        reverse('crear_usuario'),
        {
            'username': 'admin_nuevo',
            'first_name': 'Andrea',
            'last_name': 'Jefe',
            'rol': 'ADMIN',
            'area_especialidad': 'GENERAL',
            'password': 'PasswordSegura2026!',
        },
    )
    nuevo_admin = Usuario.objects.get(username='admin_nuevo')

    client.force_login(nuevo_admin)
    ex_admin = datos_base['admin']
    client.post(
        reverse('editar_usuario', args=[ex_admin.id]),
        {
            'first_name': 'René',
            'last_name': 'ExJefe',
            'rol': 'OPERARIO',
            'area_especialidad': 'CONFECCION',
        },
    )
    ex_admin.refresh_from_db()
    assert ex_admin.rol == 'OPERARIO'
    assert ex_admin.area_especialidad == 'CONFECCION'
    assert ex_admin.is_staff is False
    assert ex_admin.is_superuser is False

    client.force_login(ex_admin)
    assert client.get(reverse('gestionar_usuarios')).status_code == 403

    op = datos_base['operario']
    client.force_login(op)
    client.post(
        reverse('mi_perfil'),
        {
            'clave_actual': 'PasswordSegura2026!',
            'nueva_clave': 'ClaveNueva2026!',
            'confirmar_clave': 'ClaveNueva2026!',
        },
    )
    op.refresh_from_db()
    assert op.check_password('ClaveNueva2026!') is True


@pytest.mark.django_db
def test_cp15_importacion_csv_y_api_pulso_estado(datos_base):
    """CP-15: Importación masiva CSV cifra claves con Argon2 y el endpoint de pulso responde en JSON."""
    client = Client()
    client.force_login(datos_base['admin'])

    csv_contenido = (
        'username,first_name,last_name,rut,rol,area_especialidad,password\n'
        'op_csv_test,Camila,Rojas,19456789-2,OPERARIO,CONFECCION,Taller2026!\n'
    ).encode('utf-8')
    archivo_csv = SimpleUploadedFile('equipo.csv', csv_contenido, content_type='text/csv')
    client.post(reverse('importar_usuarios_csv'), {'archivo_csv': archivo_csv})

    creado = Usuario.objects.get(username='op_csv_test')
    assert creado.area_especialidad == 'CONFECCION'
    assert creado.password.startswith('argon2$argon2id$')

    resp_pulso = client.get(reverse('api_pulso_estado'))
    assert resp_pulso.status_code == 200
    data = resp_pulso.json()
    assert 'ultima_marca' in data
    assert 'alertas_abiertas' in data


@pytest.mark.django_db
def test_cp16_filtros_en_historial_auditoria(datos_base):
    """CP-16: El panel de Historial filtra correctamente por tipo de evento y búsqueda."""
    AuditoriaEstado.objects.create(
        orden=datos_base['orden_aprobada'],
        usuario=datos_base['admin'],
        etapa_destino=datos_base['etapa1'],
        accion='APROBACION_DISENO',
        observacion='Diseño aprobado en prueba',
    )
    client = Client()
    client.force_login(datos_base['admin'])

    resp = client.get(reverse('vista_auditoria'), {'accion': 'APROBACION_DISENO', 'q': 'KOT-9001'})
    assert resp.status_code == 200
    assert 'KOT-9001' in resp.content.decode('utf-8')


@pytest.mark.django_db
def test_cp17_creacion_orden_desde_plantilla_por_vendedor(datos_base):
    """CP-17 (Criterio 3.1.5.9): Vendedor crea pedido desde plantilla en espera, asignado a etapa 1 y bloqueado."""
    client = Client()
    client.force_login(datos_base['vendedor'])

    resp = client.post(
        reverse('crear_orden'),
        {
            'plantilla_id': datos_base['plantilla'].id,
            'descripcion': 'Camisetas Torneo Escolar',
            'especificaciones': '25 unidades sublimación completa',
            'cantidad_unidades': 25,
            'prioridad': 'NORMAL',
        },
    )
    assert resp.status_code == 302
    assert resp.url == reverse('vista_vendedor')

    orden = OrdenTrabajo.objects.get(descripcion='Camisetas Torneo Escolar')
    assert orden.plantilla == datos_base['plantilla']
    assert orden.etapa_actual == datos_base['etapa1']
    assert orden.estado_general == 'PENDIENTE'
    assert orden.diseno_aprobado is False
    assert orden.creado_por == datos_base['vendedor']
    assert AuditoriaEstado.objects.filter(orden=orden, accion='CREACION_ORDEN', usuario=datos_base['vendedor']).exists()

    # Vendedor sigue sin poder aprobar su propio pedido
    assert client.post(reverse('aprobar_diseno', args=[orden.id])).status_code == 403


@pytest.mark.django_db
def test_cp18_reversion_etapa_por_coordinador_con_auditoria(datos_base):
    """CP-18 (Criterio 3.1.5.9): Coordinador puede avanzar y revertir una orden a su etapa anterior con trazabilidad."""
    client = Client()
    client.force_login(datos_base['produccion'])
    orden = datos_base['orden_aprobada']

    client.post(reverse('avanzar_etapa', args=[orden.id]))
    orden.refresh_from_db()
    assert orden.etapa_actual == datos_base['etapa2']

    resp_rev = client.post(reverse('revertir_etapa', args=[orden.id]))
    assert resp_rev.status_code == 302
    orden.refresh_from_db()
    assert orden.etapa_actual == datos_base['etapa1']
    assert AuditoriaEstado.objects.filter(
        orden=orden,
        accion='REVERSION_ETAPA',
        usuario=datos_base['produccion'],
        etapa_origen=datos_base['etapa2'],
        etapa_destino=datos_base['etapa1'],
    ).exists()


@pytest.mark.django_db
def test_cp19_resolucion_alerta_insumo_con_trazabilidad(datos_base):
    """CP-19 (Criterio 3.1.5.9): Coordinador resuelve alerta de insumo y queda registrada en bitácora."""
    alerta = AlertaInsumo.objects.create(
        insumo=datos_base['insumo'],
        orden_relacionada=datos_base['orden_aprobada'],
        reportado_por=datos_base['operario'],
        urgencia='ALTA',
        detalle='Queda medio litro',
    )
    client = Client()
    client.force_login(datos_base['produccion'])

    resp = client.post(reverse('resolver_alerta', args=[alerta.id]))
    assert resp.status_code == 302
    alerta.refresh_from_db()
    assert alerta.estado == 'RESUELTA'
    assert alerta.resuelto_por == datos_base['produccion']
    assert alerta.fecha_resolucion is not None
    assert AuditoriaEstado.objects.filter(
        accion='ALERTA_RESUELTA',
        usuario=datos_base['produccion'],
        orden=datos_base['orden_aprobada'],
    ).exists()


@pytest.mark.django_db
def test_cp20_foto_historica_rol_en_bitacora(datos_base):
    """CP-20: Si un Vendedor asciende a Coordinador, sus eventos pasados conservan su rol histórico VENDEDOR."""
    client = Client()
    vendedor = datos_base['vendedor']
    client.force_login(vendedor)

    client.post(
        reverse('crear_orden'),
        {
            'plantilla_id': datos_base['plantilla'].id,
            'descripcion': 'Banderines Históricos',
            'cantidad_unidades': 10,
            'prioridad': 'NORMAL',
        },
    )
    log_pasado = AuditoriaEstado.objects.filter(usuario=vendedor, accion='CREACION_ORDEN').first()
    assert log_pasado is not None
    assert log_pasado.rol_en_evento == 'VENDEDOR'

    # Administrador asciende al vendedor a Coordinador (PRODUCCION)
    client.force_login(datos_base['admin'])
    client.post(
        reverse('editar_usuario', args=[vendedor.id]),
        {
            'first_name': 'Juan',
            'last_name': 'Ascendido',
            'rol': 'PRODUCCION',
            'area_especialidad': 'GENERAL',
        },
    )
    vendedor.refresh_from_db()
    log_pasado.refresh_from_db()
    assert vendedor.rol == 'PRODUCCION'
    assert log_pasado.rol_en_evento == 'VENDEDOR'


@pytest.mark.django_db
def test_cp21_gestion_insumos_editar_y_eliminar_controlado(datos_base):
    """CP-21: Coordinador edita nombre erróneo; solo Admin elimina insumos sin alertas históricas."""
    client = Client()
    client.force_login(datos_base['produccion'])

    client.post(reverse('crear_insumo'), {'nombre': 'Vinilo Erronio', 'categoria': 'Letreros'})
    ins = Insumo.objects.get(nombre='Vinilo Erronio')

    client.post(reverse('editar_insumo', args=[ins.id]), {'nombre': 'Vinilo Reflectante', 'categoria': 'Letreros'})
    ins.refresh_from_db()
    assert ins.nombre == 'Vinilo Reflectante'

    # Coordinador no puede borrar insumos
    assert client.post(reverse('eliminar_insumo', args=[ins.id])).status_code == 403

    # Admin sí puede eliminar un insumo sin alertas históricas
    client.force_login(datos_base['admin'])
    client.post(reverse('eliminar_insumo', args=[ins.id]))
    assert not Insumo.objects.filter(id=ins.id).exists()

    # Admin NO puede eliminar un insumo que ya tiene alertas registradas
    AlertaInsumo.objects.create(
        insumo=datos_base['insumo'],
        reportado_por=datos_base['operario'],
        urgencia='MEDIA',
    )
    client.post(reverse('eliminar_insumo', args=[datos_base['insumo'].id]))
    assert Insumo.objects.filter(id=datos_base['insumo'].id).exists()


@pytest.mark.django_db
def test_cp22_descarga_reporte_avance_pdf(datos_base):
    """CP-22: Vendedor/Coordinador/Admin descargan reporte PDF limpio para cliente; Operario recibe 403."""
    orden = datos_base['orden_aprobada']
    client = Client()

    client.force_login(datos_base['operario'])
    assert client.get(reverse('descargar_avance_pdf', args=[orden.id])).status_code == 403

    client.force_login(datos_base['vendedor'])
    resp = client.get(reverse('descargar_avance_pdf', args=[orden.id]))
    assert resp.status_code == 200
    assert resp['Content-Type'] == 'application/pdf'
    assert resp.content.startswith(b'%PDF')
    assert b'op_test' not in resp.content

@pytest.mark.django_db
def test_cp23_control_concurrencia_avanzar_y_revertir(datos_base):
    """CP-23: Bloquea doble avance o reversión con etapa desactualizada por acciones simultáneas."""
    client = Client()
    orden = datos_base['orden_aprobada']
    etapa1 = datos_base['etapa1']
    etapa2 = datos_base['etapa2']

    # Primer operario avanza normalmente desde etapa1 a etapa2
    client.force_login(datos_base['operario'])
    client.post(reverse('avanzar_etapa', args=[orden.id]), {'etapa_actual_id': str(etapa1.id)})
    orden.refresh_from_db()
    assert orden.etapa_actual == etapa2

    # Segundo intento concurrente llega tarde enviando aún etapa1: no debe finalizar la orden
    client.force_login(datos_base['produccion'])
    client.post(reverse('avanzar_etapa', args=[orden.id]), {'etapa_actual_id': str(etapa1.id)})
    orden.refresh_from_db()
    assert orden.etapa_actual == etapa2
    assert orden.estado_general == 'EN_PROCESO'
    assert not AuditoriaEstado.objects.filter(orden=orden, accion='FINALIZACION_ORDEN').exists()

    # Intento de reversión con etapa desactualizada tampoco debe moverla
    client.post(reverse('revertir_etapa', args=[orden.id]), {'etapa_actual_id': str(etapa1.id)})
    orden.refresh_from_db()
    assert orden.etapa_actual == etapa2
    assert not AuditoriaEstado.objects.filter(orden=orden, accion='REVERSION_ETAPA').exists()

@pytest.mark.django_db
def test_cp24_validacion_binaria_pdf_y_huella_sha256(datos_base):
    """CP-24: Rechaza archivos renombrados a .pdf sin firma %PDF- y guarda SHA-256 en bitácora."""
    client = Client()
    client.force_login(datos_base['admin'])
    orden = datos_base['orden_aprobada']

    pdf_falso = SimpleUploadedFile('malware.pdf', b'MZ-ejecutable-falso', content_type='application/pdf')
    client.post(reverse('subir_archivo_diseno', args=[orden.id]), {'archivo_diseno': pdf_falso})
    assert ArchivoDiseno.objects.filter(orden=orden).count() == 0

    contenido_pdf = b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF'
    huella_esperada = hashlib.sha256(contenido_pdf).hexdigest()
    pdf_valido = SimpleUploadedFile('ficha_tecnica.pdf', contenido_pdf, content_type='application/pdf')
    client.post(reverse('subir_archivo_diseno', args=[orden.id]), {'archivo_diseno': pdf_valido})

    assert ArchivoDiseno.objects.filter(orden=orden, version=1).exists()
    log = AuditoriaEstado.objects.filter(orden=orden, accion='CARGA_DISENO').first()
    assert log is not None
    assert huella_esperada in log.observacion

@pytest.mark.django_db
def test_cp25_retoques_qa_avance_codigo_y_subida_cerrada(datos_base):
    """CP-25: Valida avance real por etapas cerradas, código KOT-1XXX, reversión pendiente y bloqueo en órdenes cerradas."""
    client = Client()
    orden = datos_base['orden_aprobada']
    assert datos_base['orden_bloqueada'].porcentaje_avance() == 0
    assert orden.porcentaje_avance() == 0

    # Avanza a etapa 2 de 2 -> 50% (nunca 100% antes de finalizar)
    client.force_login(datos_base['operario'])
    client.post(reverse('avanzar_etapa', args=[orden.id]))
    orden.refresh_from_db()
    assert orden.porcentaje_avance() == 50

    # Si se solicita corrección en etapa 2 y se revierte a etapa 1, mantiene estado PENDIENTE
    client.force_login(datos_base['produccion'])
    client.post(reverse('rechazar_diseno', args=[orden.id]), {'observacion_diseno': 'Corregir color de logo'})
    client.post(reverse('revertir_etapa', args=[orden.id]))
    orden.refresh_from_db()
    assert orden.etapa_actual == datos_base['etapa1']
    assert orden.diseno_aprobado is False
    assert orden.estado_general == 'PENDIENTE'

    # Código generado automáticamente mantiene formato KOT-1XXX
    client.force_login(datos_base['admin'])
    client.post(
        reverse('crear_orden'),
        {
            'plantilla_id': datos_base['plantilla'].id,
            'descripcion': 'Polerones Taller QA',
            'cantidad_unidades': 15,
            'prioridad': 'NORMAL',
        },
    )
    nueva = OrdenTrabajo.objects.get(descripcion='Polerones Taller QA')
    assert nueva.codigo_orden.startswith('KOT-1')

    # Bloquea datos sensibles en comentario y subidas en órdenes cerradas
    pdf_valido = SimpleUploadedFile('ok.pdf', b'%PDF-1.4\n%%EOF', content_type='application/pdf')
    client.post(
        reverse('subir_archivo_diseno', args=[nueva.id]),
        {'archivo_diseno': pdf_valido, 'comentario': 'Cobrar $25.000 al entregar'},
    )
    assert ArchivoDiseno.objects.filter(orden=nueva).count() == 0

    nueva.estado_general = 'TERMINADA'
    nueva.save()
    assert nueva.porcentaje_avance() == 100

    pdf_valido_2 = SimpleUploadedFile('ok2.pdf', b'%PDF-1.4\n%%EOF', content_type='application/pdf')
    client.post(reverse('subir_archivo_diseno', args=[nueva.id]), {'archivo_diseno': pdf_valido_2})
    assert ArchivoDiseno.objects.filter(orden=nueva).count() == 0