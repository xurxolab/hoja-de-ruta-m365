# Hoja de ruta Microsoft 365 / Copilot (datos)

Este repositorio **solo contiene datos públicos**: una copia normalizada de la hoja de ruta oficial de Microsoft 365 y Copilot, actualizada cada hora por GitHub Actions.

- Fuente: API pública de Microsoft, `https://www.microsoft.com/releasecommunications/api/v1/m365`
- Salida: `hoja_de_ruta.json` (se reescribe solo si hay cambios)
- No contiene datos de clientes, de empresa ni credenciales. No hay secretos configurados.
- Las fechas son las que Microsoft publica: son previstas y pueden cambiar.

Ejecución manual: pestaña Actions → «Actualizar hoja de ruta» → Run workflow.
