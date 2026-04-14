from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any, TypedDict
from urllib import error, request

from langgraph.graph import END, START, StateGraph
from pypdf import PdfReader

from db import conectar
from laboratorio import (
	crear_estructura_labs,
	crear_materias_por_defecto,
	insertar_contexto_laboratorio,
	insertar_laboratorio,
)


class LabState(TypedDict, total=False):
	ruta_pdf: str
	titulo: str
	id_materia: int
	id_docente: int
	texto_crudo: str
	texto_limpio: str
	chunks: list[str]
	analisis: dict[str, Any]
	id_laboratorio: int
	salida: dict[str, Any]


def leer_pdf(ruta_pdf: str) -> str:
	ruta = Path(ruta_pdf)
	if not ruta.exists() or ruta.suffix.lower() != ".pdf":
		raise FileNotFoundError(f"PDF no valido: {ruta}")

	reader = PdfReader(str(ruta))
	paginas: list[str] = []
	for pagina in reader.pages:
		texto = pagina.extract_text() or ""
		if texto.strip():
			paginas.append(texto)

	contenido = "\n".join(paginas).strip()
	if not contenido:
		raise ValueError("No se extrajo texto del PDF. Si es escaneado, aplica OCR primero.")
	return contenido


def limpiar_texto(texto: str) -> str:
	texto = texto.replace("\u00ad", "")
	texto = re.sub(r"\s+", " ", texto)
	return texto.strip()


def dividir_texto(texto: str, max_chars: int = 1200) -> list[str]:
	frases = re.split(r"(?<=[.!?])\s+", texto)
	chunks: list[str] = []
	actual = ""

	for frase in frases:
		f = frase.strip()
		if not f:
			continue
		if len(actual) + len(f) + 1 <= max_chars:
			actual = f if not actual else f"{actual} {f}"
		else:
			if actual:
				chunks.append(actual)
			actual = f

	if actual:
		chunks.append(actual)

	return chunks


def _extraer_json_cadena(texto: str) -> dict[str, Any]:
	texto = texto.strip()
	try:
		return json.loads(texto)
	except json.JSONDecodeError:
		match = re.search(r"\{.*\}", texto, re.DOTALL)
		if not match:
			raise
		return json.loads(match.group(0))


def procesar_con_llm(chunks: list[str]) -> dict[str, Any]:
	api_key = os.getenv("OPENAI_API_KEY", "").strip()
	if not api_key:
		raise RuntimeError("OPENAI_API_KEY no esta configurada. Este flujo depende del LLM.")

	model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
	contenido = "\n\n".join(chunks[:3])
	prompt = f"""
Analiza el contenido y devuelve solo JSON valido con esta estructura:
{{
  "resumen": "...",
  "temas": ["..."],
  "nivel": "basico|intermedio|avanzado",
  "tipo_laboratorio": "quiz|analisis|practico"
}}

Contenido:
{contenido}
""".strip()

	payload = {
		"model": model,
		"input": prompt,
		"temperature": 0.2,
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
		with request.urlopen(req, timeout=45) as resp:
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
		raise RuntimeError("El LLM no devolvio texto util para construir el contexto.")

	resultado = _extraer_json_cadena(texto_modelo)

	resumen = str(resultado.get("resumen", "")).strip()
	temas = resultado.get("temas", [])
	nivel = str(resultado.get("nivel", "")).strip()
	tipo_laboratorio = str(resultado.get("tipo_laboratorio", "")).strip()

	if not resumen:
		raise RuntimeError("El LLM devolvio un resumen vacio.")
	if not isinstance(temas, list):
		raise RuntimeError("El campo 'temas' debe ser una lista.")
	if not nivel:
		raise RuntimeError("El LLM devolvio un nivel vacio.")
	if not tipo_laboratorio:
		raise RuntimeError("El LLM devolvio un tipo_laboratorio vacio.")

	return {
		"resumen": resumen[:2000],
		"temas": temas,
		"nivel": nivel,
		"tipo_laboratorio": tipo_laboratorio,
	}


def validar_referencias(conexion, id_materia: int, id_docente: int) -> None:
	cursor = conexion.cursor()

	cursor.execute("SELECT 1 FROM materia WHERE id_materia = %s", (id_materia,))
	if cursor.fetchone() is None:
		cursor.close()
		raise ValueError(f"No existe materia con id {id_materia}")

	cursor.execute("SELECT 1 FROM usuario WHERE id = %s", (id_docente,))
	if cursor.fetchone() is None:
		cursor.close()
		raise ValueError(f"No existe usuario/docente con id {id_docente}")

	cursor.close()


def nodo_leer_pdf(state: LabState) -> dict[str, Any]:
	return {"texto_crudo": leer_pdf(state["ruta_pdf"])}


def nodo_limpiar_texto(state: LabState) -> dict[str, Any]:
	return {"texto_limpio": limpiar_texto(state["texto_crudo"])}


def nodo_dividir_texto(state: LabState) -> dict[str, Any]:
	return {"chunks": dividir_texto(state["texto_limpio"])}


def nodo_llm(state: LabState) -> dict[str, Any]:
	chunks = state.get("chunks", [])
	if not chunks:
		raise ValueError("No se generaron chunks del PDF")
	return {"analisis": procesar_con_llm(chunks)}


def nodo_persistir(state: LabState) -> dict[str, Any]:
	conexion = conectar()
	if conexion is None:
		raise RuntimeError("No hay conexion a base de datos")

	try:
		crear_estructura_labs(conexion)
		crear_materias_por_defecto(conexion)
		validar_referencias(conexion, id_materia=state["id_materia"], id_docente=state["id_docente"])

		analisis = state["analisis"]
		id_lab = insertar_laboratorio(
			conexion=conexion,
			titulo=state["titulo"],
			descripcion=analisis["resumen"][:200],
			id_materia=state["id_materia"],
			id_docente=state["id_docente"],
			estado="borrador",
		)

		estructura = {
			"temas": analisis.get("temas", []),
			"chunks_total": len(state.get("chunks", [])),
			"fuente": Path(state["ruta_pdf"]).name,
		}

		insertar_contexto_laboratorio(
			conexion=conexion,
			id_laboratorio=id_lab,
			texto_completo=state["texto_limpio"],
			resumen=analisis["resumen"],
			estructura_json=json.dumps(estructura, ensure_ascii=True),
			tipo_laboratorio=analisis["tipo_laboratorio"],
			nivel_base=analisis["nivel"],
		)

		return {
			"id_laboratorio": id_lab,
			"salida": {
				"mensaje": "Laboratorio creado",
				"id_laboratorio": id_lab,
			},
		}
	finally:
		conexion.close()


def construir_grafo():
	grafo = StateGraph(LabState)
	grafo.add_node("leer_pdf", nodo_leer_pdf)
	grafo.add_node("limpiar_texto", nodo_limpiar_texto)
	grafo.add_node("dividir_texto", nodo_dividir_texto)
	grafo.add_node("llm", nodo_llm)
	grafo.add_node("persistir", nodo_persistir)

	grafo.add_edge(START, "leer_pdf")
	grafo.add_edge("leer_pdf", "limpiar_texto")
	grafo.add_edge("limpiar_texto", "dividir_texto")
	grafo.add_edge("dividir_texto", "llm")
	grafo.add_edge("llm", "persistir")
	grafo.add_edge("persistir", END)

	return grafo.compile()


def main() -> None:
	parser = argparse.ArgumentParser(description="Crea laboratorio desde PDF usando LangGraph")
	parser.add_argument("--pdf", required=True, help="Ruta del archivo PDF")
	parser.add_argument("--titulo", required=True, help="Titulo del laboratorio")
	parser.add_argument("--id-materia", type=int, required=True, help="ID de materia")
	parser.add_argument("--id-docente", type=int, required=True, help="ID de docente (tabla usuario)")

	args = parser.parse_args()

	grafo = construir_grafo()
	resultado = grafo.invoke(
		{
			"ruta_pdf": args.pdf,
			"titulo": args.titulo,
			"id_materia": args.id_materia,
			"id_docente": args.id_docente,
		}
	)

	print(json.dumps(resultado["salida"], ensure_ascii=True, indent=2))


if __name__ == "__main__":
	main()
