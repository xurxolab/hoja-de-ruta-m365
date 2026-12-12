#!/usr/bin/env python3
"""Reúne novedades públicas de Microsoft y las guarda normalizadas en hoja_de_ruta.json.

Fuentes (todas públicas):
  - Hoja de ruta de Microsoft 365 / Copilot (API oficial JSON): lo que viene.
  - Microsoft Learn «What's new» de Defender XDR, Entra y Purview: lo que ya ha salido.
  - Centro de mensajes de Windows (Learn) y blog de Windows Insider (RSS).

Solo usa la biblioteca estándar. Si una fuente secundaria falla, se conservan sus datos anteriores
y se avisa en el log; solo falla el proceso entero si la hoja de ruta principal no es válida.
Solo reescribe el archivo si algo ha cambiado, para no llenar el historial de commits.
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

URL = os.environ.get("HOJA_URL", "https://www.microsoft.com/releasecommunications/api/v1/m365")  # HOJA_URL solo para pruebas
SALIDA = Path(os.environ.get("HOJA_SALIDA", "") or Path(__file__).resolve().parent / "hoja_de_ruta.json")
UA = "hoja-de-ruta-m365/2.0 (lector personal de novedades publicas de Microsoft)"
MAX_BYTES = 40 * 1024 * 1024
MINIMO_ELEMENTOS = 500          # protección: si Microsoft devuelve muy pocos, algo va mal y no se sobrescribe
VENTANA_DIAS = 150              # las novedades de Learn más antiguas no se guardan
MAX_POR_FUENTE = 250
MESES = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                          "august", "september", "october", "november", "december"])}
MES3 = {k[:3]: v for k, v in MESES.items()}


# ---------- utilidades ----------
def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def descargar(url, intentos=3, aceptar="*/*"):
    ultimo = None
    for n in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": aceptar})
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


def fecha_de(texto):
    """Fecha en inglés dentro de un texto: 'December 10, 2026', 'Dec 10, 2026', 'November 2026', '2026-12-10', '12/10/2026'.
    Si solo hay mes y año, devuelve el día 1. Devuelve date o None."""
    t = texto or ""
    m = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b", t)
    if m and m.group(1)[:3].lower() in MES3:
        try:
            return date(int(m.group(3)), MES3[m.group(1)[:3].lower()], int(m.group(2)))
        except ValueError:
            pass
    m = re.search(r"\b([A-Za-z]{3,9})\.?\s+(20\d{2})\b", t)
    if m and m.group(1)[:3].lower() in MES3:
        return date(int(m.group(2)), MES3[m.group(1)[:3].lower()], 1)
    m = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", t)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    return None


def fin_de_mes(d):
    """Último día del mes de d."""
    siguiente = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return siguiente - timedelta(days=1)


def primera_frase(texto, maximo=140):
    texto = (texto or "").strip()
    m = re.match(r"(.+?[.!?])(\s|$)", texto)
    frase = m.group(1) if m and len(m.group(1)) >= 20 else texto
    return frase if len(frase) <= maximo else frase[:maximo].rsplit(" ", 1)[0] + "…"


def fase_de(texto):
    """'Preview', 'General Availability' o '' según las primeras palabras del texto."""
    t = (texto or "").lower()[:200]
    if re.search(r"private preview|limited preview|public preview|\bpreview\b|\bbeta\b", t):
        return "Preview"
    if re.search(r"general availability|generally available|\bga\b|now available", t):
        return "General Availability"
    return ""


# ---------- lector HTML genérico (bloques en orden de documento) ----------
class Bloques(HTMLParser):
    """Convierte una página en una lista plana de bloques: ('h2'|'h3'|'h4', texto, id), ('li', dict),
    ('p', texto, enlace) y ('tr', [celdas], [enlaces]). Ignora navegación, laterales y scripts."""
    SKIP = {"script", "style", "noscript", "template", "svg", "nav", "aside", "footer", "header", "button", "select", "form"}
    VOID = {"br", "hr", "img", "input", "link", "meta", "source", "wbr", "area", "base", "col", "embed", "param", "track"}
    MARCOS = {"h2", "h3", "h4", "li", "p", "tr", "td", "th"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.pila, self.marcos, self.skip, self.strong = [], [], [], 0, 0

    ESPACIO = {"div", "p", "br", "li", "ul", "ol", "tr", "td", "th", "table", "h2", "h3", "h4"}

    def _espacio(self):
        for f in self.marcos:
            f["t"].append(" ")
            if f["so"] and not f["sd"]:
                f["s"].append(" ")

    def handle_starttag(self, tag, attrs):
        if tag in self.ESPACIO and not self.skip:
            self._espacio()
        if tag in self.VOID:
            return
        self.pila.append(tag)
        if tag in self.SKIP:
            self.skip += 1
        if self.skip:
            return
        a = dict(attrs)
        if tag in self.MARCOS:
            self.marcos.append({"k": tag, "t": [], "s": [], "so": False, "sd": False, "h": "", "id": a.get("id", ""), "cells": [], "hrefs": []})
        elif tag in ("strong", "b"):
            self.strong += 1
            for f in self.marcos:
                if f["k"] in ("li", "p", "td", "th") and not f["sd"]:
                    f["so"] = True
        elif tag == "a" and a.get("href"):
            for f in self.marcos:   # el primer enlace se anota en todos los bloques abiertos que aún no tengan uno
                if f["k"] in ("li", "p", "td", "th") and not f["h"]:
                    f["h"] = a["href"]

    def handle_endtag(self, tag):
        if tag in self.ESPACIO and not self.skip:
            self._espacio()
        if tag in self.VOID or tag not in self.pila:
            return
        while self.pila:
            t = self.pila.pop()
            if t in self.SKIP:
                self.skip -= 1
            if not self.skip:
                self._cerrar(t)
            if t == tag:
                break

    def _cerrar(self, t):
        if t in ("strong", "b"):
            self.strong = max(0, self.strong - 1)
            if not self.strong:
                for f in self.marcos:
                    if f["so"]:
                        f["so"], f["sd"] = False, True
            return
        if t not in self.MARCOS:
            return
        for i in range(len(self.marcos) - 1, -1, -1):
            if self.marcos[i]["k"] == t:
                f = self.marcos.pop(i)
                break
        else:
            return
        texto = re.sub(r"\s+", " ", "".join(f["t"])).strip()
        if t in ("h2", "h3", "h4"):
            if texto:
                self.out.append((t, texto, f["id"]))
        elif t == "li":
            if texto:
                self.out.append(("li", {"text": texto, "strong": re.sub(r"\s+", " ", "".join(f["s"])).strip(), "href": f["h"]}))
        elif t == "p":
            if texto:
                self.out.append(("p", texto, f["h"]))
        elif t in ("td", "th"):
            for g in reversed(self.marcos):
                if g["k"] == "tr":
                    g["cells"].append(texto)
                    g["hrefs"].append(f["h"])
                    g.setdefault("strongs", []).append(re.sub(r"\s+", " ", "".join(f["s"])).strip())
                    break
        elif t == "tr":
            if f["cells"]:
                self.out.append(("tr", f["cells"], f["hrefs"], f.get("strongs", [])))

    def handle_data(self, data):
        if self.skip:
            return
        for f in self.marcos:
            f["t"].append(data)
            if f["so"] and not f["sd"]:
                f["s"].append(data)


def bloques_de(datos):
    p = Bloques()
    p.feed(datos.decode("utf-8", errors="replace"))
    p.close()
    return p.out


# ---------- un lector por diseño de página ----------
def _novedad(texto_fase, titulo, desc, d, enlace, etiqueta=""):
    return {"titulo": clean(titulo), "desc": clean(desc), "fecha": d, "enlace": enlace,
            "fase": fase_de(texto_fase), "etiqueta": etiqueta or ""}


def leer_defender(bloques, url):
    """Mes en un h2 y debajo una lista: cada li es «**Título**: descripción»."""
    mes, ancla, out = None, "", []
    for b in bloques:
        if b[0] == "h2":
            mes, ancla = fecha_de(b[1]), b[2]
        elif b[0] == "li" and mes:
            d = b[1]
            texto = d["text"]
            if len(texto) < 25:
                continue
            titulo = d["strong"] or primera_frase(texto)
            desc = texto[len(titulo):].lstrip(" :-–—") if texto.startswith(titulo) else texto
            enlace = urljoin(url, d["href"]) if d["href"] else f"{url}#{ancla}"
            out.append(_novedad(texto, titulo, desc or texto, mes, enlace))
    return out


def leer_entra(bloques, url):
    """Mes en un h2; cada novedad es un h3 «Public Preview - Título» seguido de párrafos (Type: … y descripción)."""
    mes, ancla, out, actual = None, "", [], None

    def cerrar():
        nonlocal actual
        if actual and mes:
            out.append(actual)
        actual = None

    for b in bloques:
        if b[0] == "h2":
            cerrar()
            mes, ancla = fecha_de(b[1]), b[2]
        elif b[0] == "h3" and mes:
            cerrar()
            prefijo, _, resto = b[1].partition(" - ")
            titulo = resto or b[1]
            etiqueta = prefijo if resto else ""
            actual = _novedad(prefijo if resto else b[1], titulo, "", mes, f"{url}#{b[2]}" if b[2] else url, etiqueta)
        elif b[0] == "p" and actual is not None:
            if b[1].startswith("Type:"):
                continue
            if not actual["desc"]:
                actual["desc"] = clean(b[1])
    cerrar()
    return out


def leer_purview(bloques, url):
    """Mes en un h2, categoría en un h3 y debajo una lista «General availability: texto…». Se omite «What's planned»."""
    mes, cat, ancla, out = None, "", "", []
    for b in bloques:
        if b[0] == "h2":
            mes, cat, ancla = fecha_de(b[1]), "", b[2]
        elif b[0] == "h3":
            cat = b[1]
        elif b[0] == "li" and mes:
            d = b[1]
            texto = d["text"]
            if len(texto) < 25:
                continue
            prefijo, sep, resto = texto.partition(":")
            etiqueta = prefijo if sep and len(prefijo) <= 40 else ""
            cuerpo = resto.strip() if etiqueta else texto
            titulo = (cat + ": " if cat else "") + primera_frase(cuerpo, 110)
            enlace = urljoin(url, d["href"]) if d["href"] else f"{url}#{ancla}"
            out.append(_novedad(prefijo if etiqueta else texto, titulo, cuerpo, mes, enlace, etiqueta))
    return out


def leer_windows_mensajes(bloques, url):
    """Tabla «Message | Date» del centro de mensajes de Windows (título en negrita, fecha como 2026-12-11 14:00 PT)."""
    out = []
    for b in bloques:
        if b[0] != "tr" or len(b[1]) < 2:
            continue
        d = fecha_de(b[1][-1])
        texto = b[1][0]
        if not d or len(texto) < 15:
            continue
        titulo = (b[3][0] if len(b) > 3 and b[3] and b[3][0] else "") or primera_frase(texto, 140)
        resto = texto[len(titulo):].strip() if texto.startswith(titulo) else texto
        enlace = urljoin(url, b[2][0]) if b[2][0] else url
        out.append(_novedad("", titulo, resto or texto, d, enlace, "Aviso de Windows"))
    return out


def leer_insider(datos, url):
    """Blog de Windows Insider (RSS)."""
    out = []
    raiz = ET.fromstring(datos)
    for it in raiz.iter("item"):
        t = clean((it.findtext("title") or ""))
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate") or ""
        d = None
        try:
            from email.utils import parsedate_to_datetime
            d = parsedate_to_datetime(pub).date()
        except (TypeError, ValueError):
            d = fecha_de(pub)
        if not t or not d:
            continue
        desc = clean(it.findtext("description") or "")[:600]
        n = _novedad("preview", t, desc, d, link or url, "Windows Insider")
        n["fase"] = "Preview"
        out.append(n)
    return out


def leer_intune(bloques, url):
    """Intune: h2 «Week of November 16, 2026 (Service release 2611)» -> h3 categoría -> h4 función -> párrafos."""
    semana, cat, out, actual = None, "", [], None

    def cerrar():
        nonlocal actual
        if actual:
            out.append(actual)
        actual = None

    for b in bloques:
        if b[0] == "h2":
            cerrar()
            semana, cat = fecha_de(b[1]), ""
        elif b[0] == "h3":
            cerrar()
            cat = b[1]
        elif b[0] == "h4" and semana:
            cerrar()
            actual = _novedad("", b[1], "", semana, f"{url}#{b[2]}" if b[2] else url, cat)
            actual["_sin_enlace"] = True
        elif b[0] == "p" and actual is not None:
            if not actual["desc"] and not b[1].startswith("For more information"):
                actual["desc"] = clean(b[1])
                actual["fase"] = fase_de(b[1])
            if actual["_sin_enlace"] and b[2]:
                actual["enlace"], actual["_sin_enlace"] = urljoin(url, b[2]), False
    cerrar()
    for n in out:
        n.pop("_sin_enlace", None)
    return out


def leer_sentinel(bloques, url):
    """Sentinel: h2 mes -> h3 título (con «(Preview)» o «(GA)» a veces) -> primer párrafo = descripción."""
    mes, out, actual = None, [], None

    def cerrar():
        nonlocal actual
        if actual:
            out.append(actual)
        actual = None

    for b in bloques:
        if b[0] == "h2":
            cerrar()
            mes = fecha_de(b[1])
        elif b[0] == "h3" and mes:
            cerrar()
            actual = _novedad(b[1], b[1], "", mes, f"{url}#{b[2]}" if b[2] else url)
            actual["_sin_enlace"] = True
        elif b[0] == "p" and actual is not None and not actual["desc"]:
            actual["desc"] = clean(b[1])
            if b[2]:
                actual["enlace"], actual["_sin_enlace"] = urljoin(url, b[2]), False
    cerrar()
    for n in out:
        n.pop("_sin_enlace", None)
    return out


def leer_intune_desarrollo(bloques, url):
    """Intune «In development»: h2 categoría -> h3 función anunciada -> primer párrafo. No traen fecha. Se detiene en «Notices»."""
    cat, out, actual = "", [], None

    def cerrar():
        nonlocal actual
        if actual:
            out.append(actual)
        actual = None

    for b in bloques:
        if b[0] == "h2":
            cerrar()
            if b[1].strip().lower() == "notices":
                break
            cat = "" if b[1].lower().startswith("in this article") else b[1]
        elif b[0] == "h3" and cat:
            cerrar()
            actual = {"titulo": clean(b[1]), "desc": "", "fecha": None, "enlace": f"{url}#{b[2]}" if b[2] else url,
                      "fase": "", "etiqueta": cat, "_sin_enlace": True}
        elif b[0] == "p" and actual is not None:
            if not actual["desc"] and not b[1].startswith("For more information"):
                actual["desc"] = clean(b[1])
            if actual["_sin_enlace"] and b[2]:
                actual["enlace"], actual["_sin_enlace"] = urljoin(url, b[2]), False
    cerrar()
    for n in out:
        n.pop("_sin_enlace", None)
    return out


def leer_defender_cloud(bloques, url):
    """Defender for Cloud: h2 mes -> h3 título -> primer párrafo = fecha exacta («November 4, 2026») -> descripción."""
    mes, out, actual = None, [], None

    def cerrar():
        nonlocal actual
        if actual:
            out.append(actual)
        actual = None

    for b in bloques:
        if b[0] == "h2":
            cerrar()
            mes = fecha_de(b[1])
        elif b[0] == "h3" and mes:
            cerrar()
            actual = _novedad(b[1], b[1], "", mes, f"{url}#{b[2]}" if b[2] else url)
            actual.update({"_sin_enlace": True, "_fechado": False, "precision": "mes"})
        elif b[0] == "p" and actual is not None:
            t = b[1].strip()
            if not actual["_fechado"] and re.fullmatch(r"[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+20\d\d", t):
                d = fecha_de(t)
                if d and (d.year, d.month) == (mes.year, mes.month):
                    actual["fecha"], actual["precision"], actual["_fechado"] = d, "dia", True
                    continue
            if not actual["desc"]:
                actual["desc"] = clean(t)
            if actual["_sin_enlace"] and b[2]:
                actual["enlace"], actual["_sin_enlace"] = urljoin(url, b[2]), False
    cerrar()
    for n in out:
        n.pop("_sin_enlace", None)
        n.pop("_fechado", None)
    return out


def leer_windows_versiones(bloques, url):
    """Windows 11, información de versiones: tabla «Version | Servicing option | Availability date | End of updates…».
    Genera la disponibilidad de cada versión (novedad) y las fechas de fin de actualizaciones (aviso)."""
    out, modo = [], None
    for b in bloques:
        if b[0] != "tr":
            continue
        c = b[1]
        if c and c[0].strip() == "Version":
            modo = "ciclo" if any("End of updates" in x for x in c) else None
            continue
        if modo != "ciclo" or len(c) < 5:
            continue
        m = re.match(r"^(\d{2}H[12])", c[0].strip())
        if not m:
            continue
        v = m.group(1)
        disp, home, ent = fecha_de(c[2]), c[3], c[4]
        if disp:
            n = _novedad("general availability", f"Windows 11 {v}: ya disponible (GA)",
                         f"Disponibilidad general de Windows 11 {v}. Fin de actualizaciones: Home y Pro {home}; Enterprise y Education {ent}.", disp, url, "Nueva versión")
            n["fase"], n["tipo"] = "General Availability", "novedad"
            out.append(n)
        for edicion, valor in (("Home y Pro", home), ("Enterprise y Education", ent)):
            d = fecha_de(valor) if re.search(r"20\d\d", valor or "") else None
            if d:
                out.append(_novedad("", f"Windows 11 {v}: fin de actualizaciones ({edicion})",
                                    f"Última fecha de actualizaciones de seguridad para Windows 11 {v} en {edicion}. Conviene planificar la migración a una versión posterior.", d, url, "Fin de soporte"))
    return out


PLATAFORMAS = r"(?:Windows|Web|Android|iOS|Mac)"
RE_COPILOT = re.compile(r"^(.{5,220}?)\s*\[(" + PLATAFORMAS + r"(?:,\s*" + PLATAFORMAS + r")*)\]\s*(.*)$", re.S)


def leer_copilot(bloques, url):
    """Notas de la versión de Microsoft 365 Copilot: h2 fecha -> h3 producto -> li «**Título** [Plataformas]» + descripción.
    Cada li de primer nivel trae dentro listas anidadas; solo cuenta el que empieza por «Título [Plataformas]»."""
    d, prod, ancla, out = None, "", "", []
    for b in bloques:
        if b[0] == "h2":
            d, prod, ancla = fecha_de(b[1]), "", b[2]
        elif b[0] == "h3":
            prod, ancla = b[1], b[2]
        elif b[0] == "li" and d:
            m = RE_COPILOT.match(b[1]["text"])
            if not m:
                continue
            titulo, desc = m.group(1).strip(), m.group(3).strip()
            if titulo.lower().startswith("dynamics 365"):
                continue
            enlace = urljoin(url, b[1]["href"]) if b[1]["href"] else (f"{url}#{ancla}" if ancla else url)
            out.append(_novedad(desc, titulo, desc, d, enlace, prod))
    return out


FUENTES = [
    {"nombre": "Defender XDR", "precision": "mes", "url": "https://learn.microsoft.com/en-us/defender-xdr/whats-new", "producto": "Microsoft Defender XDR", "tipo": "novedad", "lector": leer_defender, "html": True},
    {"nombre": "Entra", "precision": "mes", "url": "https://learn.microsoft.com/en-us/entra/fundamentals/whats-new", "producto": "Microsoft Entra", "tipo": "novedad", "lector": leer_entra, "html": True},
    {"nombre": "Purview", "precision": "mes", "url": "https://learn.microsoft.com/en-us/purview/whats-new", "producto": "Microsoft Purview", "tipo": "novedad", "lector": leer_purview, "html": True},
    {"nombre": "Windows: centro de mensajes", "precision": "dia", "url": "https://learn.microsoft.com/en-us/windows/release-health/windows-message-center", "producto": "Windows", "tipo": "aviso", "lector": leer_windows_mensajes, "html": True},
    {"nombre": "Intune", "precision": "dia", "url": "https://learn.microsoft.com/en-us/intune/whats-new/", "producto": "Microsoft Intune", "tipo": "novedad", "lector": leer_intune, "html": True},
    {"nombre": "Intune: en desarrollo", "precision": "", "sin_fecha": True, "url": "https://learn.microsoft.com/en-us/intune/whats-new/in-development", "producto": "Microsoft Intune", "tipo": "roadmap", "lector": leer_intune_desarrollo, "html": True},
    {"nombre": "Sentinel", "precision": "mes", "url": "https://learn.microsoft.com/en-us/azure/sentinel/whats-new", "producto": "Microsoft Sentinel", "tipo": "novedad", "lector": leer_sentinel, "html": True},
    {"nombre": "Copilot: notas de la versión", "precision": "dia", "url": "https://learn.microsoft.com/en-us/copilot/improve/release-notes", "producto": "Microsoft 365 Copilot", "tipo": "novedad", "lector": leer_copilot, "html": True},
    {"nombre": "Defender for Cloud", "precision": "dia", "url": "https://learn.microsoft.com/en-us/azure/defender-for-cloud/release-notes", "producto": "Microsoft Defender for Cloud", "tipo": "novedad", "lector": leer_defender_cloud, "html": True},
    {"nombre": "Windows 11: versiones y fin de soporte", "precision": "dia", "adelante": 730, "url": "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information", "producto": "Windows 11", "tipo": "aviso", "lector": leer_windows_versiones, "html": True},
    {"nombre": "Windows Insider", "precision": "dia", "url": "https://blogs.windows.com/windows-insider/feed/", "producto": "Windows (Insider)", "tipo": "novedad", "lector": leer_insider, "html": False},
]
FUENTE_ROADMAP = "Hoja de ruta M365"


def a_elemento_sin_fecha(f, n):
    """Función anunciada sin fecha prevista (Intune «In development»): vive en el listado como elemento de hoja de ruta."""
    clave = hashlib.sha1(f"{f['nombre']}|{n['titulo']}".encode()).hexdigest()[:12]
    return {
        "id": "n-" + clave, "titulo": n["titulo"], "descripcion": n["desc"][:300],
        "estado": "In development", "productos": [f["producto"]], "fases": [], "nubes": [], "plataformas": [],
        "preview": "", "preview_mes": "", "preview_precision": "", "ga": "", "ga_mes": "", "ga_precision": "",
        "creado": "", "modificado": "", "enlace": n["enlace"], "mas_info": "",
        "fuente": f["nombre"], "tipo": f["tipo"], "fecha": "", "precision_fecha": "", "etiqueta": n["etiqueta"],
    }


def a_elemento(f, n):
    d = n["fecha"]
    mes = d.strftime("%Y-%m")
    etiqueta = n["etiqueta"] or {"Preview": "Preview", "General Availability": "GA"}.get(n["fase"], "")
    clave = hashlib.sha1(f"{f['nombre']}|{n['titulo']}|{d.isoformat()}".encode()).hexdigest()[:12]
    prev = n["fase"] == "Preview"
    ga = n["fase"] == "General Availability"
    return {
        "id": "n-" + clave, "titulo": n["titulo"], "descripcion": n["desc"][:300],
        "estado": "Launched", "productos": [f["producto"]], "fases": [n["fase"]] if n["fase"] else [],
        "nubes": [], "plataformas": [],
        "preview": d.strftime("%B %Y") if prev else "", "preview_mes": mes if prev else "", "preview_precision": "mes" if prev else "",
        "ga": d.strftime("%B %Y") if ga else "", "ga_mes": mes if ga else "", "ga_precision": "mes" if ga else "",
        "creado": d.isoformat(), "modificado": d.isoformat(), "enlace": n["enlace"], "mas_info": "",
        "fuente": f["nombre"], "tipo": n.get("tipo") or f["tipo"], "fecha": d.isoformat(), "precision_fecha": n.get("precision") or f["precision"], "etiqueta": etiqueta,
    }


def leer_fuente(f, hoy):
    datos = descargar(f["url"], aceptar="text/html,application/xhtml+xml" if f["html"] else "application/rss+xml,*/*")
    nuevas = f["lector"](bloques_de(datos), f["url"]) if f["html"] else f["lector"](datos, f["url"])
    leidas = len(nuevas)
    if f.get("sin_fecha"):
        if leidas == 0:
            raise ValueError("0 novedades leídas: el diseño de la página puede haber cambiado")
        vistos, unicas = set(), []
        for n in nuevas:
            if n["titulo"] not in vistos:
                vistos.add(n["titulo"])
                unicas.append(n)
        return [a_elemento_sin_fecha(f, n) for n in unicas[:MAX_POR_FUENTE]], leidas
    corte = hoy - timedelta(days=VENTANA_DIAS)
    def efectiva(n):   # con precisión de mes, la novedad puede ser de cualquier día del mes: se cuenta hasta fin de mes
        return fin_de_mes(n["fecha"]) if (n.get("precision") or f["precision"]) == "mes" else n["fecha"]

    recientes = [n for n in nuevas if efectiva(n) >= corte and n["fecha"] <= hoy + timedelta(days=f.get("adelante", 31))]
    if leidas == 0:
        raise ValueError("0 novedades leídas: el diseño de la página puede haber cambiado")
    vistos, unicas = set(), []
    for n in recientes:   # la misma novedad puede aparecer dos veces (pestañas de la página)
        k = (n["titulo"], n["fecha"])
        if k not in vistos:
            vistos.add(k)
            unicas.append(n)
    recientes = unicas
    recientes.sort(key=lambda n: n["fecha"], reverse=True)
    return [a_elemento(f, n) for n in recientes[:MAX_POR_FUENTE]], leidas


# ---------- hoja de ruta principal ----------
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
        mod = (r.get("modified") or "")[:10]
        elementos.append({
            "id": r["id"], "titulo": clean(r["title"]), "descripcion": clean(r.get("description") or "")[:300],
            "estado": (r.get("status") or "").strip(), "productos": nombres("products"),
            "fases": nombres("releasePhase"), "nubes": nombres("cloudInstances"), "plataformas": nombres("platforms"),
            "preview": prev, "preview_mes": pm, "preview_precision": pp,
            "ga": ga, "ga_mes": gm, "ga_precision": gp,
            "creado": (r.get("created") or "")[:10], "modificado": mod,
            "enlace": f"https://www.microsoft.com/microsoft-365/roadmap?id={r['id']}",
            "mas_info": r.get("moreInfoLink") or "",
            "fuente": FUENTE_ROADMAP, "tipo": "roadmap", "fecha": mod, "etiqueta": "",
        })
    elementos.sort(key=lambda e: (e["modificado"], str(e["id"])), reverse=True)
    return elementos


def main():
    hoy = datetime.now(timezone.utc).date()
    crudo = json.loads(descargar(URL, aceptar="application/json"))
    if not isinstance(crudo, list):
        sys.exit("ERROR: la API no devolvió una lista")
    roadmap = normalizar(crudo)
    if len(roadmap) < MINIMO_ELEMENTOS:
        sys.exit(f"ERROR: solo {len(roadmap)} elementos (mínimo {MINIMO_ELEMENTOS}); no se sobrescribe el archivo")
    sin_fecha = sum(1 for e in roadmap if not e["ga_mes"])
    print(f"{FUENTE_ROADMAP}: {len(roadmap)} elementos ({sin_fecha} sin mes de GA interpretable).")

    previo = {}
    if SALIDA.exists():
        try:
            previo = json.loads(SALIDA.read_text(encoding="utf-8"))
        except ValueError:
            previo = {}
    previos_por_fuente = {}
    for e in previo.get("elementos", []):
        previos_por_fuente.setdefault(e.get("fuente"), []).append(e)

    estado_fuentes = [{"nombre": FUENTE_ROADMAP, "ok": True, "n": len(roadmap), "error": ""}]
    novedades = []
    for f in FUENTES:
        try:
            items, leidas = leer_fuente(f, hoy)
            print(f"  OK     {f['nombre']}: {len(items)} guardadas de {leidas} leídas")
            estado_fuentes.append({"nombre": f["nombre"], "ok": True, "n": len(items), "error": ""})
            novedades += items
        except Exception as exc:
            antiguos = previos_por_fuente.get(f["nombre"], [])
            msg = f"{type(exc).__name__}: {exc}"
            print(f"  ERROR  {f['nombre']}: {msg} (se conservan {len(antiguos)} anteriores)")
            print(f"::warning title=Fuente {f['nombre']}::{msg}")
            estado_fuentes.append({"nombre": f["nombre"], "ok": False, "n": len(antiguos), "error": msg[:160]})
            novedades += antiguos

    elementos = roadmap + novedades
    if previo.get("elementos") == elementos and previo.get("fuentes") == estado_fuentes:
        print(f"Sin cambios ({len(elementos)} elementos).")
        return
    salida = {"version": 2, "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "fuente": "Hoja de ruta de Microsoft 365 y novedades públicas de Microsoft Learn y Windows",
              "total": len(elementos), "fuentes": estado_fuentes, "elementos": elementos}
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Actualizado: {len(elementos)} elementos ({len(roadmap)} de la hoja de ruta, {len(novedades)} novedades).")


if __name__ == "__main__":
    main()
