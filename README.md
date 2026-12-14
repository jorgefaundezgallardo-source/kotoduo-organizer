# KotoduoOrganizer – Sistema Web y Móvil de Gestión y Trazabilidad Productiva

Proyecto Integrado (TIHV43) · INACAP Sede Temuco · Grupo 7 (Sección AP-N4-C1-CI2)  
**Integrantes:** Jorge Faúndez Gallardo · Sebastián Valderrama  
**Docente:** Manuel Alfredo Sánchez Cárcamo  

## Acceso en Producción (Cloud Linux 24/7)
* **Web HTTPS:** https://kotoduoapp.pythonanywhere.com
* **Cliente Móvil:** Aplicación instalable `KotoduoOrganizer.apk` (Android Studio / Kotlin)

## Stack Tecnológico y Seguridad
* **Backend:** Python, Django (MVT), PyMySQL, python-dotenv, WhiteNoise.
* **Base de Datos:** MySQL (InnoDB, 3FN) en entorno local / SQLite3 relacional en nube gratuita.
* **Frontend:** HTML5, Tailwind CSS (Mobile-First, botones táctiles >= 48px).
* **Seguridad (OWASP):** Hashing Argon2, RBAC de 4 roles (`ADMIN`, `PRODUCCION`, `OPERARIO`, `VENDEDOR`), bloqueo fuerza bruta (`django-axes` HTTP 429), validación Pillow + UUID en diseños y bitácora inmutable `AuditoriaEstado`.
* **Pruebas:** `pytest-django` (9/9 PASSED) y `Locust` (50 usuarios concurrentes, 0% fallos, P95 1.800 ms).

## Ejecución Rápida en Local
1. Crear base de datos `db_kotoduo` en MySQL (WAMP/XAMPP) y configurar `.env`.
2. Activar entorno virtual e instalar dependencias: `pip install -r requirements.txt`.
3. Ejecutar migraciones y datos de prueba:
   `python manage.py migrate`
   `python manage.py poblar_kotoduo`
   `python manage.py runserver`
4. Ejecutar pruebas automatizadas: `pytest -v`.
