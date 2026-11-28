from io import BytesIO
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from alertas_app.models import AlertaInsumo, Insumo
from ordenes_app.models import ArchivoDiseno, AuditoriaEstado, Etapa, OrdenTrabajo, PlantillaRuta
from usuarios_app.models import Usuario


@pytest.fixture
def datos_base(db):
    admin = Usuario.objects.create_user(
        username='admin_test', password='PasswordSegura2026!', rol='ADMIN', area_especialidad='GENERAL'
    )
    operario = Usuario.objects.create_user(
        username='op_test', password='PasswordSegura2026!', rol='OPERARIO', area_especialidad='SUBLIMACION'
    )
    vendedor = Usuario.objects.create_user(
        username='vend_test', password='PasswordSegura2026!', rol='VENDEDOR', area_especialidad='GENERAL'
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
        'operario': operario,
        'vendedor': vendedor,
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
    """CP-07 (SEG-04): Un Operario no accede a /auditoria/ y los registros no pueden editarse ni borrarse."""
    client = Client()
    client.force_login(datos_base['operario'])
    resp = client.get(reverse('vista_auditoria'))
    assert resp.status_code == 403

    log = AuditoriaEstado.objects.create(
        orden=datos_base['orden_aprobada'],
        usuario=datos_base['admin'],
        etapa_destino=datos_base['etapa1'],
        accion='CREACION_ORDEN',
    )
    with pytest.raises(ValueError):
        log.observacion = 'Intento de alteración'
        log.save()
    with pytest.raises(ValueError):
        log.delete()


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