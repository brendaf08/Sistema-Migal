# Modo diario y modo avanzado

El modo diario se activa inicialmente para cada usuario y base de datos en el navegador.
En el menú del usuario se puede seleccionar **Activar modo avanzado** y volver al diario
sin modificar permisos, documentos, estados o configuraciones de negocio.

- `static/src/modo_interfaz.js`: selección de aplicaciones y menús según el modo.
- `static/src/reglas_operativas.js`: política de controles y columnas de líneas de pedidos.
- `static/src/modo_operativo.js`: integración reactiva con los componentes nativos.
- `views/compra_operativa.xml`: pedidos en modo diario y recepción conservada para el modo avanzado.
- `static/src/modo_operativo.scss`: ocultación de controles secundarios marcados en vistas.

El botón nativo de descuento permite aplicarlo desde Ventas. La columna muestra el porcentaje
cuando una línea tiene descuento; los descuentos globales representados por un producto
se siguen viendo como una línea del pedido. En avanzado se respetan las columnas y
preferencias nativas. La operación de recepciones queda apartada del modo diario; sus funciones se recuperan
en modo avanzado. Las opciones de contabilidad y configuración siguen accesibles
en sus módulos respectivos de acuerdo con los permisos.

Para ampliar el modo diario, editar las reglas anteriores en vez de borrar vistas, menús,
campos o métodos. Las decisiones anteriores del flujo de negocio, como la confirmación
directa de cotizaciones, son independientes de la presentación.
