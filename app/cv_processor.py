"""
Módulo de IA para procesamiento de hojas de vida.
Soporta formatos PDF y DOCX.
Usa Claude (Anthropic) para extracción estructurada de datos.
"""
import os
import json
import re


# ─────────────────────────────────────────────────
# Extracción de texto crudo
# ─────────────────────────────────────────────────

def extract_text_from_docx(file_path: str) -> str:
    from docx import Document
    doc = Document(file_path)
    lines = []
    for para in doc.paragraphs:
        if para.text.strip():
            lines.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            row_data = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_data:
                lines.append(" | ".join(row_data))
    return "\n".join(lines)


def extract_text_from_pdf(file_path: str) -> str:
    import pdfplumber
    pages = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
    return "\n".join(pages)


def extract_text(file_path: str, filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == "pdf":
        return extract_text_from_pdf(file_path)
    elif ext in ("docx", "doc"):
        return extract_text_from_docx(file_path)
    return ""


# ─────────────────────────────────────────────────
# Análisis con IA (Claude)
# ─────────────────────────────────────────────────

_AI_PROMPT = """Eres un asistente experto en análisis de hojas de vida académicas colombianas.
Analiza el siguiente CV y devuelve ÚNICAMENTE un JSON válido con la estructura indicada.
No incluyas texto antes ni después del JSON.

HOJA DE VIDA:
{cv_text}

ESTRUCTURA REQUERIDA:
{{
  "nombre_completo": "string",
  "cedula": "string",
  "email": "string",
  "telefono": "string",
  "ciudad": "string",
  "educacion": [
    {{
      "titulo": "string",
      "nivel": "pregrado|especializacion|maestria|doctorado|otro",
      "institucion": "string",
      "anio_finalizacion": null,
      "en_curso": false
    }}
  ],
  "experiencia_laboral": [
    {{
      "cargo": "string",
      "institucion": "string",
      "fecha_inicio": "string",
      "fecha_fin": "string o null si es actual",
      "anios_aproximados": 0,
      "es_docencia": false
    }}
  ],
  "publicaciones": [
    {{
      "titulo": "string",
      "tipo": "articulo|libro|capitulo|ponencia|otro",
      "anio": null
    }}
  ],
  "idiomas": [
    {{
      "idioma": "string",
      "nivel": "basico|intermedio|avanzado|nativo"
    }}
  ],
  "resumen_perfil": "string con un resumen de 2-3 oraciones del perfil del candidato"
}}"""


def analyze_cv_with_ai(cv_text: str) -> dict:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return _fallback_extraction(cv_text)

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        message = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=2048,
            messages=[{
                "role": "user",
                "content": _AI_PROMPT.format(cv_text=cv_text[:8000])
            }]
        )
        raw = message.content[0].text.strip()
        # Parse JSON - handle markdown code fences
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        return json.loads(raw)
    except json.JSONDecodeError:
        return _fallback_extraction(cv_text)
    except Exception as e:
        print(f"[cv_processor] AI error: {e}")
        return _fallback_extraction(cv_text)


def _fallback_extraction(cv_text: str) -> dict:
    """Extracción básica por expresiones regulares (sin API)."""
    email_m = re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", cv_text, re.I)
    phone_m = re.search(r"(\+?57[\s-]?)?[3][0-9]{9}", cv_text)
    cedula_m = re.search(r"[Cc][Ee][Dd][Uu][Ll][Aa][:\s]+(\d{6,12})", cv_text)

    return {
        "nombre_completo": "",
        "cedula": cedula_m.group(1) if cedula_m else "",
        "email": email_m.group(0) if email_m else "",
        "telefono": phone_m.group(0) if phone_m else "",
        "ciudad": "",
        "educacion": [],
        "experiencia_laboral": [],
        "publicaciones": [],
        "idiomas": [],
        "resumen_perfil": (cv_text[:600] + "…") if len(cv_text) > 600 else cv_text,
        "_extraccion": "basica_sin_ia"
    }


# ─────────────────────────────────────────────────
# Motor de evaluación
# ─────────────────────────────────────────────────

_NIVEL_EDU = {"pregrado": 1, "especializacion": 2, "maestria": 3, "doctorado": 4, "otro": 0}


def evaluar_aplicacion(datos_cv: dict, requisitos: list) -> tuple[float, str]:
    if not requisitos:
        return 0.0, "⚠️ Esta convocatoria no tiene requisitos configurados."

    # Pre-compute values from CV
    max_nivel = max(
        (_NIVEL_EDU.get(e.get("nivel", "otro"), 0) for e in datos_cv.get("educacion", [])),
        default=0
    )
    total_exp = sum(e.get("anios_aproximados", 0) for e in datos_cv.get("experiencia_laboral", []))
    exp_docencia = sum(
        e.get("anios_aproximados", 0)
        for e in datos_cv.get("experiencia_laboral", [])
        if e.get("es_docencia", False)
    )
    num_pub = len(datos_cv.get("publicaciones", []))
    idiomas_cv = {i["idioma"].lower() for i in datos_cv.get("idiomas", [])}

    puntaje_obtenido = 0.0
    peso_total = 0.0
    lines = []

    for req in requisitos:
        tipo = req.get("tipo", "")
        peso = float(req.get("peso", 10))
        peso_total += peso
        cumple = False

        if tipo == "educacion":
            nivel_req = _NIVEL_EDU.get(req.get("valor_minimo", "pregrado"), 1)
            cumple = max_nivel >= nivel_req
            nivel_nombre = req.get("valor_minimo", "pregrado").capitalize()
            cv_nivel = [k for k, v in _NIVEL_EDU.items() if v == max_nivel]
            cv_nivel_str = cv_nivel[0].capitalize() if cv_nivel else "Sin información"
            detail = f"Requerido: {nivel_nombre} | Candidato: {cv_nivel_str}"

        elif tipo == "experiencia":
            anios_req = float(req.get("valor_minimo", 0))
            cumple = total_exp >= anios_req
            detail = f"Requerido: {anios_req} años | Candidato: {total_exp} años"

        elif tipo == "experiencia_docencia":
            anios_req = float(req.get("valor_minimo", 0))
            cumple = exp_docencia >= anios_req
            detail = f"Requerido: {anios_req} años docencia | Candidato: {exp_docencia} años"

        elif tipo == "publicaciones":
            num_req = int(req.get("valor_minimo", 1))
            cumple = num_pub >= num_req
            detail = f"Requerido: {num_req} publicaciones | Candidato: {num_pub}"

        elif tipo == "idioma":
            idioma_req = str(req.get("valor_minimo", "inglés")).lower()
            cumple = idioma_req in idiomas_cv
            detail = f"Requiere: {idioma_req} | Candidato: {'sí' if cumple else 'no registra'}"

        else:
            detail = "Evaluación manual requerida"

        icon = "✅" if cumple else "❌"
        obligatorio_tag = " [OBLIGATORIO]" if req.get("obligatorio") else ""
        lines.append(f"{icon} {req.get('nombre', tipo)}{obligatorio_tag}: {detail}")

        if cumple:
            puntaje_obtenido += peso

    puntaje_final = round((puntaje_obtenido / peso_total) * 100, 2) if peso_total > 0 else 0.0
    return puntaje_final, "\n".join(lines)
