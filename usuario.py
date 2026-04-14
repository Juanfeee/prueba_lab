from db import conectar

def crear_tabla_usuario(conexion):
    cursor = conexion.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS usuario (
        id SERIAL PRIMARY KEY,
        nombre VARCHAR(100),
        email VARCHAR(100) UNIQUE,
        password TEXT
    );
    """)

    conexion.commit()
    print("✅ Tabla creada")

    cursor.close()


def insertar_usuario(conexion, nombre, email, password):
    cursor = conexion.cursor()

    cursor.execute(
        """
        INSERT INTO usuario (nombre, email, password)
        VALUES (%s, %s, %s)
        ON CONFLICT (email) DO NOTHING;
        """,
        (nombre, email, password),
    )

    conexion.commit()
    print("✅ Dato insertado")

    cursor.close()


conexion = conectar()

if conexion is None:
    print("❌ No hay conexión")
else:
    crear_tabla_usuario(conexion)
    insertar_usuario(conexion, "Juan", "juan@example.com", "123456")
    conexion.close()