#!/usr/bin/env python3
"""Descarga la hoja de ruta pública de Microsoft 365 / Copilot y la guarda normalizada en hoja_de_ruta.json.

Solo usa la biblioteca estándar. Fuente oficial: https://www.microsoft.com/releasecommunications/api/v1/m365
Solo reescribe el archivo si algo ha cambiado, para no llenar el historial de commits.
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = os.environ.get("HOJA_URL", "https://www.microsoft.com/releasecommunications/api/v1/m365")  # HOJA_URL solo para pruebas
SALIDA = Path(__file__).resolve().parent / "hoja_de_ruta.json"
UA = "hoja-de-ruta-m365/1.0 (lector personal de la hoja de ruta publica)"
MAX_BYTES = 40 * 1024 * 1024
MINIMO_ELEMENTOS = 500          # protección: si Microsoft devuelve muy pocos, algo va mal y no se sobrescribe
MESES = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                          "august", "september", "october", "november", "december"])}


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def mes_de(texto):
    """'January CY2027' -> ('2027-01','mes'); 'Q2 CY2027' -> ('2027-04','periodo'); si no se entiende -> ('','')."""
    t = (texto or "").lower()
    y = re.search(r"cy\s*(\d{4})|\b(20\d{2})\b", t)
    if not y:
        return "", ""
    year = y.group(1) or y.group(2)
    for nombre, n in MESES.items():
        if nombre in t:
            return f"{year}-{n:02d}", "mes"
    q = re.search(r"q([1-4])|h([12])", t)
    if q:
        n = (int(q.group(1)) - 1) * 3 + 1 if q.group(1) else (int(q.group(2)) - 1) * 6 + 1
        return f"{year}-{n:02d}", "periodo"
    return "", ""


def descargar(url, intentos=3):
    ultimo = None
    for n in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                datos = resp.read(MAX_BYTES + 1)
            if len(datos) > MAX_BYTES:
                raise ValueError("la respuesta supera el tamaño máximo esperado")
            return datos
        except Exception as exc:
            ultimo = exc
            if n + 1 < intentos:
                time.sleep(5)
    raise ultimo


def normalizar(crudo):
    elementos = []
    for r in crudo:
        if r.get("id") is None or not r.get("title"):
            continue
        tags = r.get("tagsContainer") or {}

        def nombres(k):
            return [t["tagName"] for t in tags.get(k, []) if t.get("tagName")]

        prev, ga = r.get("publicPreviewDate") or "", r.get("publicDisclosureAvailabilityDate") or ""
        pm, pp = mes_de(prev)
        gm, gp = mes_de(ga)
        elementos.append({
            "id": r["id"], "titulo": clean(r["title"]), "descripcion": clean(r.get("description") or "")[:300],
            "estado": (r.get("status") or "").strip(), "productos": nombres("products"),
            "fases": nombres("releasePhase"), "nubes": nombres("cloudInstances"), "plataformas": nombres("platforms"),
            "preview": prev, "preview_mes": pm, "preview_precision": pp,
            "ga": ga, "ga_mes": gm, "ga_precision": gp,
            "creado": (r.get("created") or "")[:10], "modificado": (r.get("modified") or "")[:10],
            "enlace": f"https://www.microsoft.com/microsoft-365/roadmap?id={r['id']}",
            "mas_info": r.get("moreInfoLink") or "",
        })
    elementos.sort(key=lambda e: (e["modificado"], str(e["id"])), reverse=True)
    return elementos


def main():
    crudo = json.loads(descargar(URL))
    if not isinstance(crudo, list):
        sys.exit("ERROR: la API no devolvió una lista")
    elementos = normalizar(crudo)
    previo = {}
    if SALIDA.exists():
        try:
            previo = json.loads(SALIDA.read_text(encoding="utf-8"))
        except ValueError:
            previo = {}
    if len(elementos) < MINIMO_ELEMENTOS:
        sys.exit(f"ERROR: solo {len(elementos)} elementos (mínimo {MINIMO_ELEMENTOS}); no se sobrescribe el archivo")
    if previo.get("elementos") == elementos:
        print(f"Sin cambios ({len(elementos)} elementos).")
        return
    salida = {"version": 1, "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "fuente": "Microsoft 365 / Copilot roadmap (API oficial de Microsoft)",
              "total": len(elementos), "elementos": elementos}
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sin_fecha = sum(1 for e in elementos if not e["ga_mes"])
    print(f"Actualizado: {len(elementos)} elementos ({sin_fecha} sin mes de GA interpretable).")


if __name__ == "__main__":
    main()
