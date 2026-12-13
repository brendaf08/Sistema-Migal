# MIGAL | Tema Plano de obra

Este módulo cambia la apariencia del ERP sin modificar los módulos existentes. Al desinstalarlo, la interfaz anterior se restablece.

## Contenido

- Tipografía IBM Plex Sans, alojada en el módulo (cifras tabulares en listas, importes e identificadores).
- Paleta con un color por área y colores de estado distinguibles.
- Menú lateral con un icono por aplicación. En pantallas pequeñas se superpone al contenido y se cierra al elegir una opción.
- Pantalla «Mi trabajo» organizada por etapas, con una lista de facturas en borrador y movimientos de almacén pendientes.
- Estilos para listas, formularios, asistente flotante y pantalla de acceso.

La pantalla «Mi trabajo» reutiliza los contadores y permisos definidos en `migal_ui`. Un contador nuevo sin etapa asignada aparece en el grupo «Otros».

## Instalar

```bash
cd infra/odoo
docker compose run --rm --no-deps odoo odoo -d ferre_inversiones_migal -i migal_tema --stop-after-init --http-port=8070
docker compose restart odoo
```

Después de instalar, recargar el navegador con Ctrl+F5.

## Probar

```bash
cd infra/odoo
docker compose run --rm --no-deps odoo odoo -d ferre_inversiones_migal -u migal_tema --test-enable --test-tags /migal_tema --stop-after-init --http-port=8070
```

En Git Bash de Windows, anteponer `MSYS_NO_PATHCONV=1`.

El inicio admite tanto los contadores `pending` de la pantalla actual como `cards` de la versión anterior de `migal_ui`. Las solicitudes en revisión y por confirmar se agrupan en Ventas.

Comprobación de compatibilidad del inicio (requiere Node.js, sin base de datos):

```bash
node custom_addons/migal_tema/tests/inicio.test.mjs
```

## Licencia de las fuentes

IBM Plex Sans, Copyright 2017 IBM Corp., distribuida con la SIL Open Font License 1.1 (<https://openfontlicense.org>).
