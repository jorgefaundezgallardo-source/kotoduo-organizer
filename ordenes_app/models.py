import os
import uuid
from django.conf import settings
from django.db import models
from usuarios_app.models import Usuario


def ruta_archivo_diseno(instance, filename):
    """Renombra archivos con UUID para evitar sobrescrituras y ataques de ruta."""
    ext = os.path.splitext(filename)[1].lower()
    nuevo_nombre = f"{uuid.uuid4().hex}{ext}"
    return f"disenos/orden_{instance.orden.codigo_orden}/{nuevo_nombre}"


class PlantillaRuta(models.Model):
    nombre_rubro = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    activa = models.BooleanField(default=True)

    class Meta:
        db_table = 'plantilla_ruta'
        verbose_name = 'Plantilla de Ruta'
        verbose_name_plural = 'Plantillas de Ruta'
        ordering = ['nombre_rubro']

    def __str__(self):
        return self.nombre_rubro


class Etapa(models.Model):
    plantilla = models.ForeignKey(PlantillaRuta, on_delete=models.RESTRICT, related_name='etapas')
    nombre_etapa = models.CharField(max_length=100)
    nombre_area = models.CharField(max_length=30, choices=Usuario.AREA_CHOICES, db_index=True)
    orden_secuencia = models.PositiveIntegerField()

    class Meta:
        db_table = 'etapa'
        verbose_name = 'Etapa Operativa'
        verbose_name_plural = 'Etapas Operativas'
        unique_together = ('plantilla', 'orden_secuencia')
        ordering = ['plantilla', 'orden_secuencia']
        indexes = [
            models.Index(fields=['plantilla', 'orden_secuencia']),
        ]

    def __str__(self):
        return f"{self.plantilla.nombre_rubro} - {self.orden_secuencia}. {self.nombre_etapa}"


class OrdenTrabajo(models.Model):
    ESTADO_CHOICES = [
        ('PENDIENTE', 'Pendiente'),
        ('EN_PROCESO', 'En Proceso'),
        ('TERMINADA', 'Terminada'),
    ]

    codigo_orden = models.CharField(max_length=20, unique=True, db_index=True)
    descripcion = models.CharField(max_length=200, help_text='Referencia del trabajo sin datos personales ni montos.')
    especificaciones = models.TextField(blank=True, help_text='Medidas, telas, colores o notas técnicas de taller.')
    plantilla = models.ForeignKey(PlantillaRuta, on_delete=models.RESTRICT, related_name='ordenes')
    etapa_actual = models.ForeignKey(Etapa, on_delete=models.RESTRICT, related_name='ordenes_actuales')
    estado_general = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='PENDIENTE', db_index=True)
    diseno_aprobado = models.BooleanField(default=False, db_index=True)
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='ordenes_aprobadas',
    )
    fecha_aprobacion = models.DateTimeField(null=True, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name='ordenes_creadas',
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True, db_index=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'orden_trabajo'
        verbose_name = 'Orden de Trabajo'
        verbose_name_plural = 'Órdenes de Trabajo'
        ordering = ['-fecha_creacion']
        indexes = [
            models.Index(fields=['estado_general', 'etapa_actual']),
            models.Index(fields=['diseno_aprobado', 'estado_general']),
        ]

    def obtener_siguiente_etapa(self):
        return Etapa.objects.filter(
            plantilla=self.plantilla,
            orden_secuencia__gt=self.etapa_actual.orden_secuencia,
        ).order_by('orden_secuencia').first()

    def porcentaje_avance(self):
        if self.estado_general == 'TERMINADA':
            return 100
        total = self.plantilla.etapas.count()
        if total == 0:
            return 0
        return int((self.etapa_actual.orden_secuencia / total) * 100)

    def __str__(self):
        return f"#{self.codigo_orden} - {self.descripcion}"


class ArchivoDiseno(models.Model):
    orden = models.ForeignKey(OrdenTrabajo, on_delete=models.RESTRICT, related_name='archivos_diseno')
    archivo = models.FileField(upload_to=ruta_archivo_diseno)
    nombre_original = models.CharField(max_length=255)
    version = models.PositiveIntegerField(default=1)
    comentario = models.CharField(max_length=200, blank=True)
    subido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.RESTRICT)
    fecha_subida = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'archivo_diseno'
        verbose_name = 'Archivo de Diseño'
        verbose_name_plural = 'Archivos de Diseño'
        unique_together = ('orden', 'version')
        ordering = ['-version']

    def __str__(self):
        return f"Orden {self.orden.codigo_orden} - v{self.version} ({self.nombre_original})"


class AuditoriaEstado(models.Model):
    id_log = models.BigAutoField(primary_key=True)
    orden = models.ForeignKey(OrdenTrabajo, on_delete=models.RESTRICT, related_name='historial_estados')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name='acciones_auditoria')
    etapa_origen = models.ForeignKey(
        Etapa,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='auditorias_origen',
    )
    etapa_destino = models.ForeignKey(Etapa, on_delete=models.RESTRICT, related_name='auditorias_destino')
    accion = models.CharField(max_length=50, default='AVANCE_ETAPA')
    observacion = models.CharField(max_length=255, blank=True)
    fecha_hora = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'auditoria_estado'
        verbose_name = 'Auditoría de Estado'
        verbose_name_plural = 'Auditorías de Estado'
        ordering = ['-fecha_hora']
        indexes = [
            models.Index(fields=['orden', 'fecha_hora']),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Los registros de auditoría son inmutables y no pueden modificarse.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Los registros de auditoría son inmutables y no pueden eliminarse.')

    def __str__(self):
        return f"[{self.fecha_hora:%Y-%m-%d %H:%M}] {self.orden.codigo_orden} por {self.usuario.username}"