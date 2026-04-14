from db import conectar


def migrar_tabla_laboratorio_si_es_necesario(conexion):
    cursor = conexion.cursor()

    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'laboratorio'
              AND column_name = 'id'
        );
        """
    )
    tiene_columna_id = cursor.fetchone()[0]

    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'laboratorio'
              AND column_name = 'id_laboratorio'
        );
        """
    )
    tiene_columna_id_laboratorio = cursor.fetchone()[0]

    if tiene_columna_id and not tiene_columna_id_laboratorio:
        cursor.execute("ALTER TABLE laboratorio RENAME COLUMN id TO id_laboratorio;")
        conexion.commit()
        print("Migracion aplicada: laboratorio.id -> laboratorio.id_laboratorio")

    # Si la tabla viene de una version anterior, agregamos columnas nuevas.
    cursor.execute(
        """
        ALTER TABLE laboratorio
        ADD COLUMN IF NOT EXISTS titulo VARCHAR(100),
        ADD COLUMN IF NOT EXISTS descripcion VARCHAR(200),
        ADD COLUMN IF NOT EXISTS estado VARCHAR(50) DEFAULT 'activo',
        ADD COLUMN IF NOT EXISTS id_materia INTEGER,
        ADD COLUMN IF NOT EXISTS id_docente INTEGER,
        ADD COLUMN IF NOT EXISTS fecha_creacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
        """
    )

    # Migracion de datos legados (nombre/activo) al nuevo esquema.
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'laboratorio'
              AND column_name = 'nombre'
        );
        """
    )
    tiene_columna_nombre = cursor.fetchone()[0]

    if tiene_columna_nombre:
        cursor.execute(
            """
            UPDATE laboratorio
            SET titulo = nombre
            WHERE titulo IS NULL AND nombre IS NOT NULL;
            """
        )

        cursor.execute(
            """
            UPDATE laboratorio
            SET descripcion = contexto
            WHERE descripcion IS NULL AND contexto IS NOT NULL;
            """
        )

        cursor.execute(
            """
            UPDATE laboratorio
            SET id_docente = usuario_id
            WHERE id_docente IS NULL AND usuario_id IS NOT NULL;
            """
        )

    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'laboratorio'
              AND column_name = 'activo'
        );
        """
    )
    tiene_columna_activo = cursor.fetchone()[0]

    if tiene_columna_activo:
        cursor.execute(
            """
            UPDATE laboratorio
            SET estado = CASE WHEN activo THEN 'activo' ELSE 'inactivo' END
            WHERE estado IS NULL;
            """
        )

    # Si aun faltan titulos, generamos uno tecnico para cumplir NOT NULL/UNIQUE.
    cursor.execute(
        """
        UPDATE laboratorio
        SET titulo = CONCAT('LAB-', id_laboratorio)
        WHERE titulo IS NULL;
        """
    )

    # Eliminamos columnas legacy del esquema anterior para evitar NOT NULL heredados.
    cursor.execute(
        """
        ALTER TABLE laboratorio
        DROP COLUMN IF EXISTS usuario_id,
        DROP COLUMN IF EXISTS nombre,
        DROP COLUMN IF EXISTS contexto,
        DROP COLUMN IF EXISTS tipo,
        DROP COLUMN IF EXISTS activo;
        """
    )

    # Restricciones compatibles para tabla existente.
    cursor.execute("ALTER TABLE laboratorio ALTER COLUMN titulo SET NOT NULL;")
    cursor.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'laboratorio_titulo_key'
            ) THEN
                ALTER TABLE laboratorio
                ADD CONSTRAINT laboratorio_titulo_key UNIQUE (titulo);
            END IF;
        END
        $$;
        """
    )
    cursor.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'laboratorio_id_materia_fkey'
            ) THEN
                ALTER TABLE laboratorio
                ADD CONSTRAINT laboratorio_id_materia_fkey
                FOREIGN KEY (id_materia)
                REFERENCES materia(id_materia)
                ON DELETE SET NULL;
            END IF;
        END
        $$;
        """
    )
    cursor.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'laboratorio_id_docente_fkey'
            ) THEN
                ALTER TABLE laboratorio
                ADD CONSTRAINT laboratorio_id_docente_fkey
                FOREIGN KEY (id_docente)
                REFERENCES usuario(id)
                ON DELETE SET NULL;
            END IF;
        END
        $$;
        """
    )

    conexion.commit()

    cursor.close()


def crear_tabla_materia(conexion):
    cursor = conexion.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS materia (
            id_materia SERIAL PRIMARY KEY,
            nombre VARCHAR(100) UNIQUE NOT NULL,
            descripcion VARCHAR(200),
            id_semestre INTEGER
        );
        """
    )
    conexion.commit()
    cursor.close()
    print("Tabla materia lista")


def crear_tabla_laboratorio(conexion):
    cursor = conexion.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS laboratorio (
            id_laboratorio SERIAL PRIMARY KEY,
            titulo VARCHAR(100) UNIQUE NOT NULL,
            descripcion VARCHAR(200),
            estado VARCHAR(50) DEFAULT 'activo',
            id_materia INTEGER REFERENCES materia(id_materia) ON DELETE SET NULL,
            id_docente INTEGER REFERENCES usuario(id) ON DELETE SET NULL,
            fecha_creacion TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conexion.commit()
    cursor.close()
    print("Tabla laboratorio lista")


def crear_tabla_contexto_laboratorio(conexion):
    cursor = conexion.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS contexto_laboratorio (
            id_contexto SERIAL PRIMARY KEY,
            texto_completo TEXT,
            resumen TEXT,
            estructura_json JSONB,
            tipo_laboratorio VARCHAR(50) DEFAULT 'quiz',
            nivel_base VARCHAR(50),
            id_laboratorio INTEGER NOT NULL UNIQUE
                REFERENCES laboratorio(id_laboratorio) ON DELETE CASCADE
        );
        """
    )
    conexion.commit()
    cursor.close()
    print("Tabla contexto_laboratorio lista")


def borrar_tablas_documento_quiz(conexion):
    cursor = conexion.cursor()
    cursor.execute("DROP TABLE IF EXISTS quiz;")
    cursor.execute("DROP TABLE IF EXISTS documento;")
    conexion.commit()
    cursor.close()
    print("Tablas quiz y documento eliminadas")


def insertar_materia(conexion, nombre, descripcion=None, id_semestre=None):
    cursor = conexion.cursor()
    cursor.execute(
        """
        INSERT INTO materia (nombre, descripcion, id_semestre)
        VALUES (%s, %s, %s)
        ON CONFLICT (nombre) DO UPDATE
        SET descripcion = EXCLUDED.descripcion
        RETURNING id_materia;
        """,
        (nombre, descripcion, id_semestre),
    )
    materia_id = cursor.fetchone()[0]
    conexion.commit()
    cursor.close()
    return materia_id


def crear_materias_por_defecto(conexion):
    materias = [
        ("Bases de Datos", "Modelado y consultas SQL", 1),
        ("Programacion", "Fundamentos de logica y estructuras", 1),
        ("Algoritmos", "Analisis y diseno de algoritmos", 2),
        ("Estructuras de Datos", "Listas, pilas, colas y arboles", 2),
        ("Inteligencia Artificial", "Conceptos base de IA y aprendizaje", 3),
    ]

    ids_por_nombre = {}
    for nombre, descripcion, id_semestre in materias:
        ids_por_nombre[nombre] = insertar_materia(
            conexion,
            nombre=nombre,
            descripcion=descripcion,
            id_semestre=id_semestre,
        )

    print(f"Materias por defecto listas: {len(ids_por_nombre)}")
    return ids_por_nombre


def insertar_laboratorio(
    conexion,
    titulo,
    descripcion,
    id_materia=None,
    id_docente=None,
    estado="activo",
):
    cursor = conexion.cursor()
    cursor.execute(
        """
        INSERT INTO laboratorio (titulo, descripcion, estado, id_materia, id_docente)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (titulo) DO UPDATE
        SET descripcion = EXCLUDED.descripcion,
            estado = EXCLUDED.estado,
            id_materia = EXCLUDED.id_materia,
            id_docente = EXCLUDED.id_docente
        RETURNING id_laboratorio;
        """,
        (titulo, descripcion, estado, id_materia, id_docente),
    )
    laboratorio_id = cursor.fetchone()[0]
    conexion.commit()
    cursor.close()
    return laboratorio_id


def insertar_contexto_laboratorio(
    conexion,
    id_laboratorio,
    texto_completo,
    resumen,
    estructura_json,
    tipo_laboratorio="quiz",
    nivel_base="intermedio",
):
    cursor = conexion.cursor()
    cursor.execute(
        """
        INSERT INTO contexto_laboratorio (
            texto_completo,
            resumen,
            estructura_json,
            tipo_laboratorio,
            nivel_base,
            id_laboratorio
        )
        VALUES (%s, %s, %s::jsonb, %s, %s, %s)
        ON CONFLICT (id_laboratorio) DO UPDATE
        SET texto_completo = EXCLUDED.texto_completo,
            resumen = EXCLUDED.resumen,
            estructura_json = EXCLUDED.estructura_json,
            tipo_laboratorio = EXCLUDED.tipo_laboratorio,
            nivel_base = EXCLUDED.nivel_base
        RETURNING id_contexto;
        """,
        (
            texto_completo,
            resumen,
            estructura_json,
            tipo_laboratorio,
            nivel_base,
            id_laboratorio,
        ),
    )
    contexto_id = cursor.fetchone()[0]
    conexion.commit()
    cursor.close()
    return contexto_id


def crear_estructura_labs(conexion):
    borrar_tablas_documento_quiz(conexion)
    migrar_tabla_laboratorio_si_es_necesario(conexion)
    crear_tabla_materia(conexion)
    crear_tabla_laboratorio(conexion)
    crear_tabla_contexto_laboratorio(conexion)


if __name__ == "__main__":
    conexion = conectar()

    if conexion is None:
        print("No hay conexion")
    else:
        try:
            crear_estructura_labs(conexion)
            crear_materias_por_defecto(conexion)
            print("Estructura base lista. No se crean laboratorios por defecto.")
        except Exception as error:
            print(f"No se pudo crear la estructura del laboratorio: {error}")
        finally:
            conexion.close()
