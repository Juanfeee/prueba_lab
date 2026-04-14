from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any, TypedDict
from urllib import error, request

from langgraph.graph import END, START, StateGraph

from db import conectar


class PreguntasState(TypedDict, total=False):
    id_laboratorio: int
    cantidad_preguntas: int
    laboratorio: dict[str, Any]
    prompt: str
    respuesta_llm: str
    preguntas: list[dict[str, Any]]
    salida: dict[str, Any]


def _extraer_json_cadena(texto: str) -> Any:
    texto = texto.strip()
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", texto, re.DOTALL)
        if not match:
            match = re.search(r"\[.*\]", texto, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def cargar_laboratorio(conexion, id_laboratorio: int) -> dict[str, Any]:
    cursor = conexion.cursor()
    cursor.execute(
        """
        SELECT
            l.id_laboratorio,
            l.titulo,
            l.descripcion,
            l.estado,
            l.id_materia,
            l.id_docente,
            m.nombre AS materia_nombre,
            c.texto_completo,
            c.resumen,
            c.estructura_json,
            c.tipo_laboratorio,
            c.nivel_base
        FROM laboratorio l
        LEFT JOIN materia m ON m.id_materia = l.id_materia
        LEFT JOIN contexto_laboratorio c ON c.id_laboratorio = l.id_laboratorio
        WHERE l.id_laboratorio = %s;
        """,
        (id_laboratorio,),
    )
    fila = cursor.fetchone()
    cursor.close()

    if fila is None:
        raise ValueError(f"No existe laboratorio con id {id_laboratorio}")

    estructura_json = fila[9]
    if isinstance(estructura_json, str):
        try:
            estructura_json = json.loads(estructura_json)
        except json.JSONDecodeError:
            estructura_json = {"raw": estructura_json}

    return {
        "id_laboratorio": fila[0],
        "titulo": fila[1],
        "descripcion": fila[2],
        "estado": fila[3],
        "id_materia": fila[4],
        "id_docente": fila[5],
        "materia_nombre": fila[6],
        "texto_completo": fila[7],
        "resumen": fila[8],
        "estructura_json": estructura_json,
        "tipo_laboratorio": fila[10],
        "nivel_base": fila[11],
    }


def construir_prompt(laboratorio: dict[str, Any], cantidad_preguntas: int) -> str:
    contexto = laboratorio.get("texto_completo") or ""
    resumen = laboratorio.get("resumen") or ""
    tipo_laboratorio = laboratorio.get("tipo_laboratorio") or "quiz"
    nivel_base = laboratorio.get("nivel_base") or "intermedio"
    materia = laboratorio.get("materia_nombre") or "sin materia"
    estructura_json = laboratorio.get("estructura_json") or {}

    return f"""
Eres un agente experto en generar preguntas para laboratorios personalizados.

Debes devolver solo JSON valido con esta estructura exacta:
{{
  "preguntas": [
    {{
      "numero": 1,
      "pregunta": "...",
      "tipo": "opcion_multiple|abierta|verdadero_falso",
      "opciones": ["A", "B", "C", "D"],
      "respuesta_correcta": "...",
      "explicacion": "...",
      "nivel": "...",
      "tema": "..."
    }}
  ]
}}

Reglas:
- Genera exactamente {cantidad_preguntas} preguntas.
- Usa el contexto del laboratorio y el resumen como fuente principal.
- Las preguntas deben ser coherentes con la materia {materia}.
- Ajusta la dificultad al nivel {nivel_base}.
- Si el laboratorio es de tipo {tipo_laboratorio}, prioriza ese formato.
- No inventes contenido fuera del contexto.
- No agregues texto fuera del JSON.

Datos del laboratorio:
- Titulo: {laboratorio.get('titulo')}
- Descripcion: {laboratorio.get('descripcion')}
- Resumen: {resumen}
- Tipo: {tipo_laboratorio}
- Nivel base: {nivel_base}
- Estructura: {json.dumps(estructura_json, ensure_ascii=True)}

Contexto completo:
{contexto}
""".strip()


def generar_preguntas_llm(prompt: str) -> list[dict[str, Any]]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY no esta configurada. Este agente depende del LLM.")

    model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    payload = {
        "model": model,
        "input": prompt,
        "temperature": 0.3,
    }

    req = request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=60) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except error.URLError as exc:
        raise RuntimeError(f"Fallo la llamada al LLM: {exc}") from exc

    texto_modelo = raw.get("output_text", "")
    if not texto_modelo:
        output = raw.get("output", [])
        for bloque in output:
            for contenido_item in bloque.get("content", []):
                if contenido_item.get("type") == "output_text":
                    texto_modelo += contenido_item.get("text", "")

    if not texto_modelo:
        raise RuntimeError("El LLM no devolvio texto util para generar preguntas.")

    resultado = _extraer_json_cadena(texto_modelo)
    preguntas = resultado.get("preguntas", [])

    if not isinstance(preguntas, list) or not preguntas:
        raise RuntimeError("El LLM no devolvio una lista valida de preguntas.")

    return preguntas


def nodo_cargar_laboratorio(state: PreguntasState) -> dict[str, Any]:
    conexion = conectar()
    if conexion is None:
        raise RuntimeError("No hay conexion a base de datos")

    try:
        laboratorio = cargar_laboratorio(conexion, state["id_laboratorio"])
        if not laboratorio.get("texto_completo") or not laboratorio.get("resumen"):
            raise RuntimeError("El laboratorio no tiene contexto cargado")
        return {"laboratorio": laboratorio}
    finally:
        conexion.close()


def nodo_construir_prompt(state: PreguntasState) -> dict[str, Any]:
    prompt = construir_prompt(state["laboratorio"], state["cantidad_preguntas"])
    return {"prompt": prompt}


def nodo_llm(state: PreguntasState) -> dict[str, Any]:
    preguntas = generar_preguntas_llm(state["prompt"])
    return {"preguntas": preguntas}


def nodo_salida(state: PreguntasState) -> dict[str, Any]:
    return {
        "salida": {
            "mensaje": "Preguntas generadas",
            "id_laboratorio": state["id_laboratorio"],
            "cantidad": len(state.get("preguntas", [])),
            "preguntas": state.get("preguntas", []),
        }
    }


def construir_grafo() -> Any:
    grafo = StateGraph(PreguntasState)
    grafo.add_node("cargar_laboratorio", nodo_cargar_laboratorio)
    grafo.add_node("construir_prompt", nodo_construir_prompt)
    grafo.add_node("llm", nodo_llm)
    grafo.add_node("salida", nodo_salida)

    grafo.add_edge(START, "cargar_laboratorio")
    grafo.add_edge("cargar_laboratorio", "construir_prompt")
    grafo.add_edge("construir_prompt", "llm")
    grafo.add_edge("llm", "salida")
    grafo.add_edge("salida", END)

    return grafo.compile()


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera preguntas de un laboratorio usando LangGraph")
    parser.add_argument("--id-laboratorio", type=int, required=True, help="ID del laboratorio")
    parser.add_argument("--cantidad", type=int, default=5, help="Cantidad de preguntas a generar")

    args = parser.parse_args()

    grafo = construir_grafo()
    resultado = grafo.invoke(
        {
            "id_laboratorio": args.id_laboratorio,
            "cantidad_preguntas": args.cantidad,
        }
    )

    print(json.dumps(resultado["salida"], ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
