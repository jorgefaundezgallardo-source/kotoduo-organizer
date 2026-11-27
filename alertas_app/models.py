from django.conf import settings
from django.db import models
from ordenes_app.models import OrdenTrabajo


class Insumo(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    categoria = models.CharField(max_length=50)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = 'insumo'
        verbose_name = 'Insumo Crítico'
        verbose_name_plural = 'Insumos Críticos'
        ordering = ['categoria', 'nombre']

    def __str__(self):
        return f"{self.nombre} ({self.categoria})"


class AlertaInsumo(models.Model):
    URGENCIA_CHOICES = [
        ('MEDIA', 'Media'),
        ('ALTA', 'Alta'),
        ('CRITICA', 'Crítica'),
    ]
    ESTADO_CHOICES = [
        ('ABIERTA', 'Abierta'),
        ('RESUELTA', 'Resuelta'),
    ]

    insumo = models.ForeignKey(Insumo, on_delete=models.RESTRICT, related_name='alertas')
    orden_relacionada = models.ForeignKey(
        OrdenTrabajo,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='alertas_insumo',
    )
    reportado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name='alertas_reportadas',
    )
    urgencia = models.CharField(max_length=15, choices=URGENCIA_CHOICES, default='ALTA')
    detalle = models.CharField(max_length=255, blank=True)
    estado = models.CharField(max_length=15, choices=ESTADO_CHOICES, default='ABIERTA', db_index=True)
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='alertas_resueltas',
    )
    fecha_reporte = models.DateTimeField(auto_now_add=True, db_index=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'alerta_insumo'
        verbose_name = 'Alerta de Insumo'
        verbose_name_plural = 'Alertas de Insumo'
        ordering = ['-fecha_reporte']
        indexes = [
            models.Index(fields=['estado', 'fecha_reporte']),
        ]

    def __str__(self):
        return f"{self.insumo.nombre} [{self.get_estado_display()}]"