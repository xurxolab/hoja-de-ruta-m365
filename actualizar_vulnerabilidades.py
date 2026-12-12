#!/usr/bin/env python3
"""
Vulnerabilidades de Microsoft: boletines mensuales del MSRC + catálogo KEV de CISA.

Escribe vulnerabilidades.json (aparte de hoja_de_ruta.json). Solo usa datos públicos y la
biblioteca estándar de Python.

Qué se guarda (de las ~1.100-1.500 CVE que Microsoft publica cada mes):
  - las que Microsoft marca como explotadas o divulgadas públicamente,
  - las de gravedad Crítica o con CVSS 9 o más,
  - las que están en el catálogo KEV de CISA (explotación confirmada).
Se descartan las de Azure Linux/Mariner y las que publican terceros (Chromium, Linux, etc.).
Cada boletín mensual pesa 20-30 MB, así que solo se vuelve a descargar si cambia su fecha de revisión.
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

MSRC = os.environ.get("MSRC_URL", "https://api.msrc.microsoft.com/cvrf/v3.0")   # solo se cambia para pruebas
KEV_URL = os.environ.get("KEV_URL", "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json")
SALIDA = Path(os.environ.get("VULN_SALIDA", "") or Path(__file__).resolve().parent / "vulnerabilidades.json")
UA = "hoja-de-ruta-m365/2.0 (lector personal de avisos publicos de seguridad de Microsoft)"
MAX_BYTES = 90 * 1024 * 1024
VENTANA_DIAS = 180
MAX_BOLETINES = 8
ORDEN_GRAVEDAD = {"Critical": 4, "Important": 3, "Moderate": 2, "Low": 1}
ES_MARINER = re.compile(r"mariner|azure linux", re.I)


def descargar(url, intentos=3, aceptar="application/json"):
    ultimo = None
    for n in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": aceptar})
            with urllib.request.urlopen(req, timeout=180) as resp:
                datos = resp.read(MAX_BYTES + 1)
            if len(datos) > MAX_BYTES:
                raise ValueError("la respuesta supera el tamaño máximo esperado")
            return datos
        except Exception as exc:
            ultimo = exc
            if n + 1 < intentos:
                time.sleep(5)
    raise ultimo


def texto(html_txt, maximo=300):
    t = re.sub(r"<[^>]+>", " ", html.unescape(str(html_txt or "")))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= maximo else t[: maximo - 1].rstrip() + "…"


def valor(x):
    """Los textos del CVRF vienen como {"Value": "..."}."""
    return (x.get("Value") if isinstance(x, dict) else x) or ""


def enlace_msrc(cve):
    return "https://msrc.microsoft.com/update-guide/vulnerability/" + cve


# ---------- boletines mensuales (MSRC) ----------
def listar_boletines(hoy):
    datos = json.loads(descargar(MSRC + "/updates"))
    corte = (hoy - timedelta(days=VENTANA_DIAS)).isoformat()
    sal = []
    for b in datos.get("value", []):
        titulo = b.get("DocumentTitle") or ""
        ini = (b.get("InitialReleaseDate") or "")[:10]
        if "security updates" not in titulo.lower() or not ini or ini < corte:
            continue
        sal.append({"id": b.get("ID") or b.get("Alias"), "titulo": titulo, "fecha": ini, "revision": b.get("CurrentReleaseDate") or ""})
    sal.sort(key=lambda b: b["fecha"], reverse=True)   # la lista del MSRC no viene ordenada por fecha
    return sal[:MAX_BOLETINES]


def leer_boletin(doc, b):
    """Devuelve (elementos filtrados, estadísticas del mes)."""
    vulns = doc.get("Vulnerability")
    if not isinstance(vulns, list):
        raise ValueError("el boletín no tiene la lista «Vulnerability»")
    st = {"total": 0, "criticas": 0, "explotadas": 0, "publicas": 0}
    items = []
    for v in vulns:
        cve = v.get("CVE") or ""
        if not cve:
            continue
        notas = v.get("Notes") or []
        if "Microsoft" not in [n.get("Value") for n in notas if n.get("Type") == 8]:
            continue   # lo publican terceros (Chromium, Linux, bases de datos…)
        prods = [n.get("Value") for n in notas if n.get("Type") == 7 and n.get("Value")]
        prods = [p for p in prods if not ES_MARINER.search(p)]
        if not prods:
            continue   # solo Azure Linux/Mariner
        threats = v.get("Threats") or []
        expl = valor((next((t for t in threats if t.get("Type") == 1), {}) or {}).get("Description"))
        exp_msrc = bool(re.search(r"Exploited:\s*Yes", expl, re.I))
        publica = bool(re.search(r"Publicly Disclosed:\s*Yes", expl, re.I))
        sevs = {valor(t.get("Description")) for t in threats if t.get("Type") == 3}
        gravedad = max((s for s in sevs if s in ORDEN_GRAVEDAD), key=lambda s: ORDEN_GRAVEDAD[s], default="")
        impactos = [valor(t.get("Description")) for t in threats if t.get("Type") == 0 and valor(t.get("Description"))]
        puntos = [c.get("BaseScore") or 0 for c in (v.get("CVSSScoreSets") or [])]
        cvss = max(puntos) if puntos and max(puntos) > 0 else None
        st["total"] += 1
        st["criticas"] += gravedad == "Critical"
        st["explotadas"] += exp_msrc
        st["publicas"] += publica
        if not (exp_msrc or publica or gravedad == "Critical" or (cvss or 0) >= 9):
            continue
        desc = next((n.get("Value") for n in notas if n.get("Type") == 2), "")
        items.append({
            "id": "v-" + cve, "cve": cve, "titulo": valor(v.get("Title")) or cve,
            "producto": prods[0], "productos": prods[:4], "impacto": impactos[0] if impactos else "",
            "gravedad": gravedad, "cvss": cvss, "exp_msrc": exp_msrc, "publica": publica,
            "fecha": b["fecha"], "boletin": b["id"], "descripcion": texto(desc), "enlace": enlace_msrc(cve),
        })
    return items, st


# ---------- catálogo KEV (CISA) ----------
def leer_kev():
    datos = json.loads(descargar(KEV_URL))
    lista = datos.get("vulnerabilities")
    if not isinstance(lista, list) or not lista:
        raise ValueError("el catálogo KEV no tiene la lista «vulnerabilities»")
    ms = {x["cveID"]: x for x in lista if "microsoft" in (x.get("vendorProject") or "").lower() and x.get("cveID")}
    return ms, {"fecha": (datos.get("dateReleased") or "")[:10], "version": datos.get("catalogVersion") or "", "n_microsoft": len(ms)}


# ---------- combinación ----------
def finalizar(elementos, kev, hoy, previos_por_cve, kev_ok):
    """Aplica KEV, añade las de KEV sin boletín reciente y calcula los motivos."""
    corte = (hoy - timedelta(days=VENTANA_DIAS)).isoformat()
    por_cve = {e["cve"]: e for e in reversed(elementos)}   # si una CVE sale en dos boletines, gana el más reciente
    if kev_ok:
        for e in por_cve.values():   # se recalcula desde cero: una CVE retirada del KEV deja de marcarse
            e["kev"] = False
            for c in ("kev_fecha", "kev_limite", "ransomware"):
                e.pop(c, None)
        for cve, k in kev.items():
            e = por_cve.get(cve)
            if e is None:
                if (k.get("dateAdded") or "") < corte:
                    continue
                e = por_cve[cve] = {
                    "id": "v-" + cve, "cve": cve, "titulo": k.get("vulnerabilityName") or cve,
                    "producto": k.get("product") or "", "productos": [k.get("product") or ""], "impacto": "",
                    "gravedad": "", "cvss": None, "exp_msrc": False, "publica": False,
                    "fecha": k["dateAdded"], "boletin": "KEV", "descripcion": texto(k.get("shortDescription")), "enlace": enlace_msrc(cve)}
            e["kev"] = True
            e["kev_fecha"] = k.get("dateAdded") or ""
            e["kev_limite"] = k.get("dueDate") or ""
            e["ransomware"] = k.get("knownRansomwareCampaignUse") or ""
    else:   # KEV no disponible: se conserva lo que ya se sabía
        for cve, p in previos_por_cve.items():
            if p.get("kev"):
                e = por_cve.setdefault(cve, dict(p))
                for c in ("kev", "kev_fecha", "kev_limite", "ransomware"):
                    if c in p:
                        e[c] = p[c]
    for e in por_cve.values():
        e.setdefault("kev", False)
        e["explotada"] = bool(e.get("exp_msrc") or e["kev"])
        m = []
        if e["explotada"]:
            m.append("Explotada")
        if e["publica"]:
            m.append("Divulgada")
        if e["gravedad"] == "Critical":
            m.append("Crítica")
        if (e["cvss"] or 0) >= 9:
            m.append("CVSS 9+")
        if e["kev"]:
            m.append("KEV")
        e["motivos"] = m
    return sorted(por_cve.values(), key=lambda e: (e["fecha"], e["cvss"] or 0), reverse=True)


def main():
    hoy = datetime.now(timezone.utc).date()
    previo = {}
    if SALIDA.exists():
        try:
            previo = json.loads(SALIDA.read_text(encoding="utf-8"))
        except ValueError:
            previo = {}
    prev_meses = {m["id"]: m for m in previo.get("meses", [])}
    prev_items = previo.get("elementos", [])
    prev_por_boletin = {}
    for e in prev_items:
        prev_por_boletin.setdefault(e.get("boletin"), []).append(e)
    prev_por_cve = {e["cve"]: e for e in prev_items}

    estado = []
    meses, elementos = [], []
    # 1) boletines mensuales
    try:
        lista = listar_boletines(hoy)
        if not lista:
            raise ValueError("la lista de boletines del MSRC no contiene boletines de seguridad recientes")
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        print(f"  ERROR  MSRC (lista de boletines): {msg} (se conserva lo anterior)")
        print(f"::warning title=MSRC::{msg}")
        lista = []
        meses = list(previo.get("meses", []))
        elementos = [e for e in prev_items if e.get("boletin") != "KEV"]
        estado.append({"nombre": "MSRC: boletines de seguridad", "ok": False, "n": len(elementos), "error": msg[:160]})
    else:
        errores = 0
        for b in lista:
            p = prev_meses.get(b["id"])
            if p and p.get("revision") == b["revision"]:
                meses.append(p)
                elementos += prev_por_boletin.get(b["id"], [])
                print(f"  =      MSRC {b['id']}: sin cambios desde la última revisión ({p.get('incluidas', 0)} guardadas)")
                continue
            try:
                doc = json.loads(descargar(f"{MSRC}/cvrf/{b['id']}"))
                items, st = leer_boletin(doc, b)
                meses.append({**b, **st, "incluidas": len(items)})
                elementos += items
                print(f"  OK     MSRC {b['id']}: {len(items)} guardadas de {st['total']} de Microsoft (críticas {st['criticas']}, explotadas {st['explotadas']}, públicas {st['publicas']})")
            except Exception as exc:
                errores += 1
                msg = f"{type(exc).__name__}: {exc}"
                antiguos = prev_por_boletin.get(b["id"], [])
                print(f"  ERROR  MSRC {b['id']}: {msg} (se conservan {len(antiguos)} anteriores)")
                print(f"::warning title=MSRC {b['id']}::{msg}")
                if p:
                    meses.append(p)
                elementos += antiguos
        estado.append({"nombre": "MSRC: boletines de seguridad", "ok": errores == 0, "n": len([e for e in elementos if e.get("boletin") != "KEV"]),
                       "error": f"{errores} boletín(es) no se pudieron leer" if errores else ""})
    # 2) KEV
    kev, kev_meta, kev_ok = {}, previo.get("kev", {}), False
    try:
        kev, kev_meta = leer_kev()
        kev_ok = True
        print(f"  OK     CISA KEV: {kev_meta['n_microsoft']} entradas de Microsoft en el catálogo {kev_meta['version']}")
        estado.append({"nombre": "CISA: catálogo KEV", "ok": True, "n": kev_meta["n_microsoft"], "error": ""})
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        print(f"  ERROR  CISA KEV: {msg} (se conserva lo anterior)")
        print(f"::warning title=CISA KEV::{msg}")
        estado.append({"nombre": "CISA: catálogo KEV", "ok": False, "n": len([e for e in prev_items if e.get("kev")]), "error": msg[:160]})

    if not elementos and not kev_ok:
        sys.exit("ERROR: no se pudo leer ninguna fuente y no hay datos anteriores válidos; no se sobrescribe el archivo")

    elementos = finalizar([e for e in elementos if e.get("boletin") != "KEV"], kev, hoy, prev_por_cve, kev_ok)
    estado[0]["n"] = sum(1 for e in elementos if e.get("boletin") != "KEV")   # contado ya sin duplicados, para que no cambie entre ejecuciones
    if previo.get("elementos") == elementos and previo.get("meses") == meses and previo.get("fuentes") == estado and previo.get("kev") == kev_meta:
        print(f"Sin cambios ({len(elementos)} elementos).")
        return
    salida = {"version": 1, "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "fuente": "Boletines de seguridad del MSRC y catálogo KEV de CISA", "total": len(elementos),
              "fuentes": estado, "meses": meses, "kev": kev_meta, "elementos": elementos}
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Actualizado: {len(elementos)} vulnerabilidades ({sum(1 for e in elementos if e['explotada'])} explotadas, {sum(1 for e in elementos if e['kev'])} en KEV).")


if __name__ == "__main__":
    main()
