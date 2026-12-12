# Hoja de ruta Microsoft 365 / Copilot (datos)

Este repositorio **solo contiene datos públicos** y el visor que los muestra: una copia normalizada de información pública de Microsoft, actualizada cada hora por GitHub Actions en `hoja_de_ruta.json`, y `index.html`, un visor que se abre en el navegador y lee ese archivo.

Fuentes, todas públicas:
- **Hoja de ruta de Microsoft 365 y Copilot** (API oficial): lo que viene.
- **Microsoft Learn «What's new»** de Defender XDR, Entra, Purview, Intune y Sentinel, y las notas de la versión de Microsoft 365 Copilot: lo ya publicado.
- **Centro de mensajes de Windows** (Learn) y **blog de Windows Insider** (RSS).

Cómo funciona:
- El archivo se reescribe solo si hay cambios.
- Si una fuente secundaria falla (por ejemplo, porque cambia el diseño de la página), se conservan sus datos anteriores y el log de la ejecución lo avisa. El estado de cada fuente va en el propio JSON (`fuentes`).
- Si la hoja de ruta principal devuelve muy pocos datos, no se sobrescribe nada.
- No contiene datos de clientes, de empresa ni credenciales. No hay secretos configurados.
- Las fechas de la hoja de ruta son previstas y pueden cambiar. En Learn solo se conoce el mes.

Ejecución manual: pestaña Actions → «Actualizar hoja de ruta» → Run workflow.
