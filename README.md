# Hoja de ruta Microsoft 365 / Copilot (datos)

Este repositorio **solo contiene datos públicos**: una copia normalizada de información pública de Microsoft, actualizada cada hora por GitHub Actions en `hoja_de_ruta.json`.

Fuentes, todas públicas:
- **Hoja de ruta de Microsoft 365 y Copilot** (API oficial): lo que viene.
- **Microsoft Learn «What's new»** de Defender XDR, Entra, Purview, Intune (incluidas las funciones «en desarrollo», sin fecha), Sentinel y Defender for Cloud, y las notas de la versión de Microsoft 365 Copilot: lo ya publicado.
- **Centro de mensajes de Windows** (Learn), **blog de Windows Insider** (RSS) y la página de **versiones de Windows 11** (disponibilidad y fin de actualizaciones).
- **Vulnerabilidades de Microsoft**, en un archivo aparte (`vulnerabilidades.json`): los boletines mensuales de seguridad del **MSRC** y el catálogo **KEV de CISA** (explotación confirmada).

Vulnerabilidades (`actualizar_vulnerabilidades.py`):
- Microsoft publica entre 1.100 y 1.500 CVE al mes. Solo se guardan las relevantes: explotadas, divulgadas públicamente, críticas (o CVSS 9 o más) y las que están en el KEV. Se descartan Azure Linux/Mariner y las que publican terceros (Chromium, Linux…).
- Cada boletín pesa 20-30 MB, así que solo se vuelve a descargar cuando cambia su fecha de revisión.
- Es un paso independiente: si falla, la hoja de ruta se actualiza igualmente, y al revés.
- Las cifras de cada mes (total, críticas, explotadas, públicas) se guardan en `meses`, aunque no se guarde cada CVE.

Cómo funciona:
- El archivo se reescribe solo si hay cambios.
- Si una fuente secundaria falla (por ejemplo, porque cambia el diseño de la página), se conservan sus datos anteriores y el log de la ejecución lo avisa. El estado de cada fuente va en el propio JSON (`fuentes`).
- Si la hoja de ruta principal devuelve muy pocos datos, no se sobrescribe nada.
- No contiene datos de clientes, de empresa ni credenciales. No hay secretos configurados.
- Las fechas de la hoja de ruta son previstas y pueden cambiar. En Learn solo se conoce el mes.

Ejecución manual: pestaña Actions → «Actualizar hoja de ruta» → Run workflow.
