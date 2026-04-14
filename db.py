import os

import pg8000

def conectar():
    try:
        conexion = pg8000.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=os.getenv("DB_PORT", "5432"),
            database=os.getenv("DB_NAME", "laboratorio_db"),
            user=os.getenv("DB_USER", "postgres"),
            password=os.getenv("DB_PASSWORD", "12345678"),
            timeout=5,
        )
        print("✅ Conectado")
        return conexion
    except Exception as e:
        print("❌ No se pudo conectar a PostgreSQL:", ascii(e))
        return None