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
| **Producción Cloud** | Ubuntu 22.04.5 LTS (PythonAnywhere) · Python 3.13 (`venv`) | SQLite3 relacional (`USE_SQLITE=True`) · WSGI + Force HTTPS |
| **App Móvil (APK)** | Android Studio · Kotlin (Min SDK API 24 / Android 7.0+) | WebView nativo con `CookieManager`, visor con zoom y alerta offline |

## Stack Tecnológico y Funcionalidades
- **Backend:** Python, Django (MVT modular en `kotoduo_core`, `usuarios_app`, `ordenes_app`, `alertas_app`), PyMySQL, python-dotenv, WhiteNoise, `fpdf2`.
- **Frontend:** HTML5, Tailwind CSS, tipografía Inter e íconos Lucide. Modo oscuro por defecto con cambio a modo claro, visor táctil con zoom para diseños y protección al retroceder con formularios sin guardar.
- **Flujo Productivo:** Vendedor ingresa pedidos en espera derivando por plantilla; Coordinador (`PRODUCCION`) y Administrador aprueban/corrigen diseños, gestionan el Kanban y revierten etapas; reporte de avance descargable en **PDF** para clientes sin datos internos.
- **Insumos Preventivos:** Reporte rápido sin duplicados abiertos, ordenamiento por urgencia e historial de quiebres, edición controlada por Coordinación y eliminación restringida al Administrador solo sin historial asociado.
- **Seguridad (OWASP y Ley 21.719 — reforma Ley 19.628):** Hashing Argon2id, RBAC de 4 perfiles con usuarios ilimitados por rol y revocación automática de `is_staff`/`is_superuser`, bloqueo fuerza bruta (`django-axes` HTTP 429), HTTPS + HSTS, control de concurrencia en cambios de etapa (`select_for_update` + validación de etapa esperada), validación binaria Pillow/`%PDF-` + huella `SHA-256` en bitácora + UUID, minimización de datos personales/montos por diseño, monitoreo de dependencias con GitHub Dependabot y bitácora inmutable reforzada en **tres capas** (`save/delete`, `QuerySet.update/delete` y **triggers SQL** `BEFORE UPDATE`/`BEFORE DELETE` con foto histórica de rol y sector).
- **Pruebas:** `pytest-django` (**24/24 PASSED**, `CP-01` a `CP-25`, evidencias en `evidencias_pytest.txt`) y `Locust` sobre SQLite en producción (`CP-06`, 134 peticiones con 0% de fallos en `evidencia_locust_sqlite.txt`).

## Ejecución Rápida en Local
1. Clonar el repositorio y crear la base de datos `db_kotoduo` en MySQL (WampServer/XAMPP).
2. Copiar `.env.example` a `.env` y completar credenciales (`SECRET_KEY`, `DB_USER`, `DB_PASSWORD`).
3. Crear y activar el entorno virtual e instalar dependencias fijadas:
   ```bash
   python -m venv venv
   pip install -r requirements.txt