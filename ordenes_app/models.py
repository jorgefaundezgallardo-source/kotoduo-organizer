import os
import uuid
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from usuarios_app.models import Usuario
from ordenes_app.validators import validar_texto_sin_datos_sensibles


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
        ('ANULADA', 'Anulada'),
    ]

    PRIORIDAD_CHOICES = [
        ('NORMAL', 'Normal'),
        ('URGENTE', 'Urgente'),
    ]

    codigo_orden = models.CharField(max_length=20, unique=True, db_index=True)
    descripcion = models.CharField(
        max_length=200,
        validators=[validar_texto_sin_datos_sensibles],
        help_text='Referencia del trabajo sin datos personales ni montos.',
    )
    especificaciones = models.TextField(
        blank=True,
        validators=[validar_texto_sin_datos_sensibles],
        help_text='Medidas, telas, colores o notas técnicas de taller.',
    )
    cantidad_unidades = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(10000)],
        verbose_name='Cantidad de Unidades',
    )
    prioridad = models.CharField(
        max_length=15,
        choices=PRIORIDAD_CHOICES,
        default='NORMAL',
        db_index=True,
    )
    fecha_compromiso = models.DateField(null=True, blank=True, verbose_name='Fecha Compromiso')
    plantilla = models.ForeignKey(PlantillaRuta, on_delete=models.RESTRICT, related_name='ordenes')
    etapa_actual = models.ForeignKey(Etapa, on_delete=models.RESTRICT, related_name='ordenes_actuales')
    estado_general = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='PENDIENTE', db_index=True)
    diseno_aprobado = models.BooleanField(default=False, db_index=True)
    observacion_diseno = models.CharField(max_length=255, blank=True)
    motivo_anulacion = models.CharField(max_length=255, blank=True)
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
            models.Index(fields=['prioridad', 'estado_general']),
        ]

    def obtener_siguiente_etapa(self):
        return Etapa.objects.filter(
            plantilla=self.plantilla,
            orden_secuencia__gt=self.etapa_actual.orden_secuencia,
        ).order_by('orden_secuencia').first()

    def obtener_etapa_anterior(self):
        return Etapa.objects.filter(
            plantilla=self.plantilla,
            orden_secuencia__lt=self.etapa_actual.orden_secuencia,
        ).order_by('-orden_secuencia').first()

    def ultimo_archivo_diseno(self):
        return self.archivos_diseno.first()

    def porcentaje_avance(self):
        if self.estado_general == 'TERMINADA':
            return 100
        if self.estado_general == 'ANULADA' or not self.diseno_aprobado:
            return 0
        etapas = list(self.plantilla.etapas.all())
        total = len(etapas)
        if total == 0:
            return 0
        completadas = sum(
            1 for e in etapas if e.orden_secuencia < self.etapa_actual.orden_secuencia
        )
        return int((completadas / total) * 100)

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

    @property
    def es_imagen(self):
        ext = os.path.splitext(self.nombre_original)[1].lower()
        return ext in ('.jpg', '.jpeg', '.png', '.webp')

    def __str__(self):
        return f"Orden {self.orden.codigo_orden} - v{self.version} ({self.nombre_original})"


class AuditoriaQuerySet(models.QuerySet):
    """Bloquea modificaciones y borrados masivos vía ORM (QuerySet.update / delete)."""

    def update(self, **kwargs):
        raise ValueError('Los registros de auditoría son inmutables y no pueden modificarse masivamente.')

    def delete(self):
        raise ValueError('Los registros de auditoría son inmutables y no pueden eliminarse masivamente.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError('Los registros de auditoría son inmutables y no pueden modificarse masivamente.')


class AuditoriaEstado(models.Model):
    id_log = models.BigAutoField(primary_key=True)
    orden = models.ForeignKey(
        OrdenTrabajo,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='historial_estados',
    )
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name='acciones_auditoria')
    rol_en_evento = models.CharField(
        max_length=20,
        choices=Usuario.ROL_CHOICES,
        blank=True,
        default='',
        help_text='Foto histórica del rol que tenía el usuario al ejecutar la acción.',
    )
    area_en_evento = models.CharField(
        max_length=30,
        choices=Usuario.AREA_CHOICES,
        blank=True,
        default='',
        help_text='Foto histórica del sector del usuario al ejecutar la acción.',
    )
    etapa_origen = models.ForeignKey(
        Etapa,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='auditorias_origen',
    )
    etapa_destino = models.ForeignKey(
        Etapa,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='auditorias_destino',
    )
    accion = models.CharField(max_length=50, default='AVANCE_ETAPA', db_index=True)
    observacion = models.CharField(max_length=255, blank=True)
    fecha_hora = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = AuditoriaQuerySet.as_manager()

    class Meta:
        db_table = 'auditoria_estado'
        verbose_name = 'Auditoría de Estado'
        verbose_name_plural = 'Auditorías de Estado'
        ordering = ['-fecha_hora']
        indexes = [
            models.Index(fields=['orden', 'fecha_hora']),
            models.Index(fields=['accion', 'fecha_hora']),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Los registros de auditoría son inmutables y no pueden modificarse.')
        if self.usuario_id:
            if not self.rol_en_evento:
                self.rol_en_evento = self.usuario.rol
            if not self.area_en_evento:
                self.area_en_evento = self.usuario.area_especialidad
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Los registros de auditoría son inmutables y no pueden eliminarse.')

    def __str__(self):
        ref = self.orden.codigo_orden if self.orden else 'SISTEMA'
        rol_txt = self.get_rol_en_evento_display() or self.usuario.get_rol_display()
        return f"[{self.fecha_hora:%Y-%m-%d %H:%M}] {ref} ({self.accion}) por {self.usuario.username} [{rol_txt}]"