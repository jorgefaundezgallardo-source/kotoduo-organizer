from django.contrib.auth.models import AbstractUser
from django.db import models


class Usuario(AbstractUser):
    ROL_CHOICES = [
        ('ADMIN', 'Administrador'),
        ('PRODUCCION', 'Encargada de Producción'),
        ('OPERARIO', 'Operario de Taller'),
        ('VENDEDOR', 'Vendedor'),
    ]

    AREA_CHOICES = [
        ('DISENO', 'Diseño'),
        ('SUBLIMACION', 'Sublimación'),
        ('CONFECCION', 'Confección'),
        ('LETREROS', 'Letreros'),
        ('TERMINACION', 'Terminación'),
        ('GENERAL', 'General / Administración'),
    ]

    rut = models.CharField(max_length=15, unique=True, null=True, blank=True, verbose_name='RUT')
    rol = models.CharField(max_length=20, choices=ROL_CHOICES, default='OPERARIO', db_index=True)
    area_especialidad = models.CharField(
        max_length=30,
        choices=AREA_CHOICES,
        default='GENERAL',
        db_index=True,
        verbose_name='Área de Especialidad',
    )

    class Meta:
        db_table = 'usuario'
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.get_rol_display()})"