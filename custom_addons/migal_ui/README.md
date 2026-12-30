# Interfaz MIGAL

Capa de presentación independiente del núcleo de Odoo. Aplica azul #00339F, tinta #0E1B3D y fondo #E8EDF7. Incorpora el verde de referencia #377E21 como acento para productos y estados positivos, con una variante oscura #2D642D y fondos claros. Los estados mantienen sus textos e iconos.

Incluye estilos del cliente web y POS, cabeceras blancas, estados explícitos de solicitud y navegación al panel Mi trabajo según los grupos existentes. El panel consulta con los permisos reales del usuario; no sustituye las reglas de acceso. La etiqueta theme-color de la aplicación web también utiliza azul.

No modifica aprobaciones, reservas, entregas, roles ni facturación. No constituye un rediseño individual completo de cada formulario de todas las aplicaciones; establece su estilo común y los recorridos principales de ventas/compras.

El botón de aplicaciones abre/cierra una barra lateral persistente por usuario y navegador que contiene solo las aplicaciones principales. El área de trabajo reserva espacio lateral: no se usa una capa superpuesta. Las opciones de cada aplicación se mantienen en su encabezado superior nativo. Ambos menús respetan los permisos existentes.

La barra agrupa las aplicaciones bajo encabezados: Inicio, Ventas, Compras, Almacén, Finanzas, Extras y Sistema. Personalizar menú permite cambiar de sección una aplicación, moverla con flechas, mostrarla u ocultarla y añadir, renombrar, ordenar o quitar encabezados. Solo aparecen secciones con aplicaciones visibles. La organización se guarda por usuario y base de datos en el navegador, manteniendo las aplicaciones que ya estaban ocultas; Restablecer organización conserva esa selección de visibilidad. Ninguna preferencia concede acceso a módulos nuevos.

Las tablas de datos muestran encabezados contrastados, bandas de filas y separadores horizontales, sin líneas verticales entre columnas. Las tablas que solo distribuyen campos de formulario no se tratan como rejillas de datos.

En ventas, compras, solicitudes y despachos, la información general usa fondos azules suaves y la zona de productos se distingue por pestañas en verde claro, encabezados verde oscuro y filas alternadas muy tenues. Los totales tienen un fondo verde suave. La barra superior y las acciones principales conservan el azul; no se agrega una franja verde a la navegación. Los cambios de color no modifican cantidades, saldos ni estados de negocio.

Las líneas de ventas y compras ofrecen Agregar un producto y Catálogo. Se retiran los controles para crear secciones y notas en las vistas de lista y tarjetas disponibles; las líneas existentes se conservan. El resumen financiero de ventas se presenta dentro de la hoja, debajo de los productos, con importes destacados y bloques de entrega y comprobante externo.

Las acciones priorizan Lista, excepto el tablero de Punto de venta, que abre en Kanban. En Otras vistas → Personalizar vistas cada usuario elige las vistas visibles y la inicial de ese apartado. La preferencia se guarda en su usuario, no cambia los permisos ni elimina formatos de la acción. Los formularios directos y ventanas de asistentes conservan su comportamiento. Guardar recarga la pantalla para aplicar la selección y renovar la caché de acciones.

La acción de abrir el chat del agente usa un modelo accesible a usuarios internos para que no se oculte por las restricciones de lectura de la bitácora. Los permisos de auditoría y de las herramientas del agente permanecen vigentes.

Los accesos duplicados al catálogo se ocultan en Ventas, Compras, Punto de venta y Finanzas; productos, variantes y sus clasificaciones se administran desde Inventario. Las listas de precios comerciales permanecen en la configuración de Ventas/Compras, y las categorías de pantalla del mostrador permanecen en Punto de venta. Clientes tiene un acceso en Contactos y proveedores conserva su acceso en Compras. Se conservan las relaciones y los selectores en los formularios de operaciones.

En Ventas hay un solo menú de Órdenes y se muestran Cotizaciones, Solicitudes, Órdenes, Comprobantes externos y Configuración. El escaneo permanece dentro de las cotizaciones abiertas, sin un acceso independiente en el menú.

La aplicación Reportes, ubicada inicialmente en Extras, reúne el menú Ventas con Resumen de ventas, análisis por vendedor/producto/cliente e Historial de solicitudes. Conserva los grupos de acceso de los informes originales. Es distinta de MIGAL, que contiene plantillas e impresión de documentos. Finanzas muestra Cobros y Pagos a proveedores; Saldos de clientes se encuentra en Finanzas → Cobros. No se muestran catálogos de productos ni facturas recurrentes internas.

Las etiquetas se distribuyen mediante XML y traducciones estándar. La instalación no requiere activar es_PE previamente; las traducciones incluidas actualizan las etiquetas de una base peruana existente. Ver la [guía de despliegue](../../infra/odoo/EXPERIENCIA_MIGAL.md).

## Inicio por tareas y menú diario

Mi trabajo ofrece vender/cotizar, comprar, recibir/entregar, cobrar/pagar y revisar pendientes según los permisos existentes. Los contadores se pueden actualizar. El menú diario prioriza las áreas operativas; Ver menú completo recupera los demás accesos autorizados y conserva las preferencias personales. Este filtro visual no sustituye permisos.

## Búsquedas y formularios diarios

Los contactos se encuentran también por los dígitos del teléfono, respetando sus permisos. Productos habituales abre el catálogo nativo filtrado a los veinte productos más repetidos en las últimas cuarenta operaciones confirmadas del operador; no añade líneas por sí solo ni sustituye precios o impuestos. Sin historial se indica usar el catálogo completo. Los términos de pago y la vigencia quedan visibles, las demás condiciones y fechas de venta quedan desplegables y Guardar y continuar después conserva la etapa de borrador.

Validación del 7 de diciembre: integración de 480 pruebas sin fallos; después del ajuste observado en pantalla, 41 pruebas de interfaz/finanzas sin fallos. Comprobados visualmente el inicio por tareas, menú diario, explicación de saldo y simulación de adelanto sin registrar dinero. Las pruebas de cobros y reintentos se ejecutaron en una base aislada.

### Simplificación del 10 de diciembre
Se retiraron de Ventas y Compras los bloques de productos habituales y el botón adicional de guardar. Se mantiene el guardado nativo. Las condiciones se despliegan sin tarjeta ni instrucciones permanentes. La búsqueda por teléfono y el catálogo nativo se conservan.

El agente muestra sus áreas en una lista vertical, con el chat de 460 px adaptable al ancho disponible. Los nombres y descripciones se ajustan sin desplazamiento horizontal del panel. Los accesos de escaneo y WhatsApp se conservan en el agente.

### Acciones por etapa en las demás aplicaciones

| Área | Criterio aplicado |
| --- | --- |
| Contactos | Estado de cuenta, su PDF y su envío se consultan desde el agente; se ocultan los accesos repetidos del cliente. Se conservan PDF y WhatsApp general del proveedor, sin equivalente en el agente. |
| Compras | Confirmar, aprobar, enviar e imprimir requieren proveedor y algún producto con cantidad positiva. Recibir aparece con recepciones abiertas; al cerrarlas queda el acceso al historial, sin duplicar ambos botones. |
| Inventario | Una impresión MIGAL al estar listo o finalizado. Devolver solo después de validar. Comprobar disponibilidad se conserva: reserva stock y es diferente de una consulta del agente. |
| Finanzas | El recibo se imprime para pagos en proceso o pagados. Registrar y aplicar pagos se conserva con sus permisos y etapas. |
| CRM | Crear cotización solo en una oportunidad activa; consultar cotizaciones cuando existen. Se conservan convertir, ganar, perder y restaurar según las condiciones nativas. |
| Punto de venta, Solicitudes y Reportes | Sin duplicados equivalentes en el agente: se conservan las acciones de operación, autorización, historial e impresión. |

Los ajustes heredan las vistas en módulos propios. No modifican el núcleo de Odoo, las herramientas de los agentes ni los permisos. Ocultar un acceso no reemplaza las validaciones del servidor.


## Interfaz de uso diario (19.0.1.17.0)

- Lectura: tamaño base de 16 px según el zoom del navegador, etiquetas de 15 px,
  separación de filas y objetivos de 44 px en acciones principales. Tipografía
  de sistema, azul de marca, verde de confirmación, ámbar y rojo de alerta.
- Menú diario: Mi trabajo, Ventas, Punto de venta, Contactos, Compras, Inventario
  y Finanzas, si el usuario ya dispone de acceso. Se ocultan los accesos de
  configuración y los informes técnicos de compras, almacén, POS y contabilidad;
  se conservan las operaciones, productos, cobros y pagos.
- Para cambiar configuraciones o vistas: menú de usuario (parte superior derecha)
  → Activar modo avanzado. Allí reaparecen los menús autorizados, Otras vistas y
  Personalizar menú. Volver al modo diario no recarga ni altera el documento en curso.
  El modo se guarda por usuario, navegador y base; una instalación nueva empieza
  en modo diario. No sustituye una regla de seguridad. Las preferencias previas
  de vistas y orden de aplicaciones siguen vigentes.
- Ventas: se desactiva Mis cotizaciones en las dos acciones estándar; el filtro
  sigue disponible y los favoritos personales guardados no se borran.
- POS: tarjetas de productos y botones de cobro más legibles, conservando sus
  operaciones y validaciones nativas.
- El despliegue requiere actualizar migal_ui y recargar los recursos del navegador.
  La comprobación estática no reemplaza una prueba visual en Odoo con usuarios reales.


## Ventas directas (19.0.1.18.0)

Decisión de MIGAL: Cotización → Confirmar venta → Orden de venta. El vendedor autorizado
elige Factura, Boleta o Sin comprobante; la misma cotización cambia a orden mediante
la confirmación nativa. Se mantiene la validación de la revisión vigente, la gestión de
existencias y entregas, los cobros y la referencia externa de Key Fácil. No se crea
una solicitud ni se requiere la aprobación de Abastecimiento o Transporte.
Las solicitudes anteriores se conservan como registros históricos y no se borran,
convierten ni declaran aprobadas automáticamente. El menú de solicitudes operativas
y sus pendientes desaparecen; Reportes conserva el historial bajo sus permisos previos.
La integración de los agentes conserva su veto a confirmar ventas automáticamente.

### Ubicación física de productos y caja

En **Inventario → Productos → Muebles de la tienda**, el responsable de inventario
puede crear códigos únicos (por ejemplo, M-01) y nombres de muebles. Desde la ficha
del producto se selecciona el campo **Mueble / ubicación física**; se puede usar
el mismo mueble para varios productos y sus variantes comparten la ubicación.
Este dato no controla stock, reservas ni almacenes.

En Punto de venta, las tarjetas muestran el precio unitario según tarifa activa
y el código asignado, al pasar el cursor se muestra nombre completo, precio y ubicación.
La línea del carrito muestra el nombre del mueble sin incluirlo en el recibo.
Tras cambiar ubicaciones, recarga la interfaz de caja para actualizar sus datos.
La interfaz operativa (incluida la caja) usa texto de 18 px; las rejillas y
controles se adaptan sin reducir ese tamaño. Los comprobantes conservan su formato.
Los configurables muestran un precio orientativo.

### Revisión de usabilidad a 18 px

- Menús y controles compactos, objetivos principales de 44–48 px y foco visible.
- Listas con encabezados y nombres que admiten varias líneas; importes sin partir.
- Ventas, compras y recepciones aprovechan el ancho si los mensajes están cerrados.
- Tarjetas de contactos, inventario y finanzas con texto adaptable.
- En pantallas estrechas, menú lateral superpuesto y desplazamiento horizontal
  dentro de las tablas, sin ocultar campos ni acciones de negocio.

### Cabecera de ventas

El menú lateral conserva solo el icono y su etiqueta accesible. Dentro de una
cotización se conserva el botón Guardar de la operación; la opción **Descartar
cambios** queda en el engranaje y no guarda antes de descartar. Se elimina el
segundo Nuevo al estar dentro de una venta (el listado conserva Nuevo).
La dirección de entrega puntual es opcional y se muestra en el despacho de esa
venta y en sus formatos MIGAL, sin alterar el cliente, las direcciones nativas
de Odoo ni las reglas de stock o impuestos. Los términos de pago están visibles.

Los controles de nueva versión, versiones anteriores y versión actual se ocultan
en ventas. Los registros históricos y sus vínculos permanecen intactos.

### Revisión operativa (19.0.1.25.0)

- Ventas: cliente a la izquierda, pago y vencimiento a la derecha; "Agregar dirección"
  habilita la referencia de entrega sin mostrar el domicilio del contacto. Desactivar
  el interruptor elimina la referencia de esa venta al guardar. Las referencias
  previamente registradas se mantienen visibles. Los campos técnicos conservan sus
  reglas y se consultan en Otra información, sin un desplegable vacío.
- Ventas y compras: anchos nativos de Odoo para cantidades, unidades, precio,
  impuestos, descuento e importe; nombres largos con salto de línea y desplazamiento
  horizontal en pantallas estrechas. Subtotal, IGV y total en un bloque de lectura.
- Inventario: cantidades y unidades con anchos explícitos; ubicación de tienda
  destacada en la ficha y lista de productos.
- Contactos: distintivo legible debajo de la foto y nombre con ajuste de línea.
- Punto de venta: precio visible y total de cobro con mayor énfasis. Finanzas:
  importe y saldos diferenciados por peso y tamaño.
- La lectura general sigue a 18 px; precios de mostrador (20 px), importes clave
  (22 px) y totales (24 px) son excepciones deliberadas. Los informes impresos
  no se rediseñan.

Validar después de actualizar: crear una cotización con/sin dirección, editar y
guardar; reabrir la venta; agregar un producto con nombre largo, unidad, IGV y
descuento; verificar los importes; comprobar una compra, recepción, ficha de
producto/ubicación, contacto y cobro en POS y Finanzas. Comprobar también ambos
bundles CSS y un ancho de pantalla reducido.

### Estados de venta y corrección del POS (19.0.1.27.0)

- La interfaz presenta Cotización → Orden de venta; Cancelado solo cuando
  corresponde. Los estados nativos borrador/enviada siguen almacenados y
  se agrupan como Cotización en la barra, listas, tarjetas y calendario.
  Los envíos confirmados se conservan en su historial de WhatsApp.
- El POS ya no declara una variable de plantilla con el mismo nombre que
  un getter de solo lectura de ProductCard (error OWL al renderizar).
  Conserva nombre completo, precio y referencia de ubicación.
- Después de actualizar, recargar la página del POS normalmente. No
  borrar datos de navegador ni cerrar la sesión de caja para resolver
  este error de interfaz.
