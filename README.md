# Hoja de ruta Microsoft 365 / Copilot (datos)

Este repositorio **solo contiene datos públicos**: una copia normalizada de información pública de Microsoft, actualizada cada hora por GitHub Actions en `hoja_de_ruta.json`.

Fuentes, todas públicas:
- **Hoja de ruta de Microsoft 365 y Copilot** (API oficial): lo que viene.
- **Microsoft Learn «What's new»** de Defender XDR, Entra, Purview, Intune (incluidas las funciones «en desarrollo», sin fecha), Sentinel y Defender for Cloud, y las notas de la versión de Microsoft 365 Copilot: lo ya publicado.
- **Centro de mensajes de Windows** (Learn), **blog de Windows Insider** (RSS) y la página de **versiones de Windows 11** (disponibilidad y fin de actualizaciones).

Cómo funciona:
- El archivo se reescribe solo si hay cambios.
- Si una fuente secundaria falla (por ejemplo, porque cambia el diseño de la página), se conservan sus datos anteriores y el log de la ejecución lo avisa. El estado de cada fuente va en el propio JSON (`fuentes`).
- Si la hoja de ruta principal devuelve muy pocos datos, no se sobrescribe nada.
- No contiene datos de clientes, de empresa ni credenciales. No hay secretos configurados.
- Las fechas de la hoja de ruta son previstas y pueden cambiar. En Learn solo se conoce el mes.

Ejecución manual: pestaña Actions → «Actualizar hoja de ruta» → Run workflow.
