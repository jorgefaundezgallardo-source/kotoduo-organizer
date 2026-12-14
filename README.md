# KotoduoOrganizer – Sistema Web y Móvil de Gestión y Trazabilidad Productiva

Proyecto Integrado (TIHV43) · INACAP Sede Temuco · Grupo 7 (Sección AP-N4-C1-CI2)  
**Integrantes:** Jorge Faúndez Gallardo · Sebastián Valderrama  
**Docente:** Manuel Alfredo Sánchez Cárcamo  

## Acceso en Producción (Cloud Linux 24/7)
- **Web HTTPS:** https://kotoduoapp.pythonanywhere.com
- **Cliente Móvil:** Aplicación instalable `KotoduoOrganizer.apk` (Android Studio / Kotlin, API 24+)

## Ficha Técnica de Entornos (Replicación)
| Entorno | Sistema y Runtime | Base de Datos y Servidor |
| :--- | :--- | :--- |
| **Desarrollo Local** | Windows 11 · Python 3.11.9 (`venv`) · Django 5.2.19 | MySQL 8 (motor InnoDB, 3FN) vía WampServer |
| **Producción Cloud** | Linux (PythonAnywhere) · Python 3.13.1 (`venv`) · Django 6.1.3 | SQLite3 relacional (`USE_SQLITE=True`) · WSGI + Force HTTPS |
| **App Móvil (APK)** | Android Studio · Kotlin (Min SDK API 24 / Android 7.0+) | WebView nativo con `CookieManager`, carga de archivos y vista offline |

## Stack Tecnológico y Funcionalidades
- **Backend:** Python, Django (MVT modular en `kotoduo_core`, `usuarios_app`, `ordenes_app`, `alertas_app`), PyMySQL, python-dotenv, WhiteNoise.
- **Frontend:** HTML5, Tailwind CSS, tipografía Inter e íconos Lucide. Modo oscuro por defecto con cambio instantáneo a modo claro, barra lateral en PC y barra de navegación inferior en móvil.
- **Flujo Productivo:** Tablero Kanban con indicadores KPI, búsqueda, filtros por prioridad (`Normal` / `Urgente`), cantidades, fechas de entrega, miniaturas protegidas de diseño, bandeja móvil por sector y actualización liviana en vivo (`/api/pulso-estado/`).
- **Gestión Administrativa:** Creación, edición, corrección de diseño y anulación lógica de pedidos; gestión completa de equipo (creación manual, cambio de rol/sector, importación masiva CSV y cambio de contraseña en *Mi Cuenta*); catálogo de insumos con prevención de alertas duplicadas; e historial filtrable.
- **Seguridad (OWASP y Ley 19.628):** Hashing Argon2, RBAC de 4 roles (`ADMIN`, `PRODUCCION`, `OPERARIO`, `VENDEDOR`), revocación automática de privilegios al cambiar rol, bloqueo por fuerza bruta (`django-axes`, 5 intentos / 15 min, pantalla `HTTP 429`), validación Pillow + UUID en diseños, bloqueo activo de montos/datos personales en órdenes y bitácora inmutable `AuditoriaEstado`.
- **Pruebas:** `pytest-django` (**15/15 PASSED**, `CP-01` a `CP-16`, detalle en `evidencias_pytest.txt`) y `Locust` (50 usuarios concurrentes, 1.450 solicitudes, 0% fallos, P95 de 1.800 ms en consultas).

## Ejecución Rápida en Local
1. Clonar el repositorio y crear la base de datos `db_kotoduo` en MySQL (WampServer/XAMPP).
2. Copiar `.env.example` a `.env` y completar las credenciales locales (`SECRET_KEY`, `DB_USER`, `DB_PASSWORD`).
3. Crear y activar el entorno virtual, luego instalar dependencias:
   ```bash
   python -m venv venv
   pip install -r requirements.txt