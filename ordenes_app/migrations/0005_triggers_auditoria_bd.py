from django.db import migrations


def poblar_snapshot_y_crear_triggers(apps, schema_editor):
    Usuario = apps.get_model('usuarios_app', 'Usuario')
    tabla_usuario = Usuario._meta.db_table
    vendor = schema_editor.connection.vendor

    with schema_editor.connection.cursor() as cursor:
        # 1. Rellena el rol y sector historico en registros existentes antes de activar los triggers
        cursor.execute(
            f"""
            UPDATE auditoria_estado
            SET rol_en_evento = (
                SELECT rol FROM {tabla_usuario} WHERE {tabla_usuario}.id = auditoria_estado.usuario_id
            ),
            area_en_evento = (
                SELECT area_especialidad FROM {tabla_usuario} WHERE {tabla_usuario}.id = auditoria_estado.usuario_id
            )
            WHERE rol_en_evento = '' OR area_en_evento = ''
            """
        )

        # 2. Triggers de inmutabilidad en motor de base de datos (bloquea UPDATE y DELETE por SQL directo)
        if vendor == 'sqlite':
            cursor.execute("DROP TRIGGER IF EXISTS trg_auditoria_no_update;")
            cursor.execute("DROP TRIGGER IF EXISTS trg_auditoria_no_delete;")
            cursor.execute(
                """
                CREATE TRIGGER trg_auditoria_no_update
                BEFORE UPDATE ON auditoria_estado
                BEGIN
                    SELECT RAISE(ABORT, 'Bitacora inmutable: UPDATE prohibido en auditoria_estado');
                END;
                """
            )
            cursor.execute(
                """
                CREATE TRIGGER trg_auditoria_no_delete
                BEFORE DELETE ON auditoria_estado
                BEGIN
                    SELECT RAISE(ABORT, 'Bitacora inmutable: DELETE prohibido en auditoria_estado');
                END;
                """
            )
        elif vendor == 'mysql':
            cursor.execute("DROP TRIGGER IF EXISTS trg_auditoria_no_update;")
            cursor.execute("DROP TRIGGER IF EXISTS trg_auditoria_no_delete;")
            cursor.execute(
                """
                CREATE TRIGGER trg_auditoria_no_update
                BEFORE UPDATE ON auditoria_estado
                FOR EACH ROW
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Bitacora inmutable: UPDATE prohibido en auditoria_estado'
                """
            )
            cursor.execute(
                """
                CREATE TRIGGER trg_auditoria_no_delete
                BEFORE DELETE ON auditoria_estado
                FOR EACH ROW
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Bitacora inmutable: DELETE prohibido en auditoria_estado'
                """
            )


def eliminar_triggers(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("DROP TRIGGER IF EXISTS trg_auditoria_no_update;")
        cursor.execute("DROP TRIGGER IF EXISTS trg_auditoria_no_delete;")


class Migration(migrations.Migration):

    dependencies = [
        ('ordenes_app', '0004_auditoria_snapshot'),
    ]

    operations = [
        migrations.RunPython(poblar_snapshot_y_crear_triggers, eliminar_triggers),
    ]