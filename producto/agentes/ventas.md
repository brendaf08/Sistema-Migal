# Agente de ventas

- **Responsable:** Brenda Mirano · **Revisión:** Alejandro · **Aprobación final:** Luis
- **Módulo:** `custom_addons/migal_agente_ventas` · **Modelo:** `migal.agente.ventas`
- **Roles:** VEN y GER. Trabaja con los permisos y la compañía activa del usuario.

## Funciones implementadas

| Herramienta | Resultado |
|---|---|
| `cotizaciones_por_vencer` | Cotizaciones próximas a vencer, filtrables por cliente o código, con días restantes y enlaces al documento. |
| `consultar_contexto_comercial` | Operaciones, cliente responsable, maestro referido, dirección de entrega y próxima actividad. |
| `consultar_cotizaciones_perdidas` | Contrato real para Marketing: motivos registrados, vencidas, canceladas sin motivo y oportunidades CRM perdidas. |
| `agenda_comercial` | Cola para revisar: recepción posterior a un faltante, actividad pendiente, vigencia y ausencia de próxima actividad. |
| `consultar_promociones_vigentes` | Desde una cotización, muestra las promociones dirigidas aprobadas y vigentes que el usuario puede consultar para su cliente o maestro. Disponible con Marketing instalado. |
| `preparar_recuperacion_cotizacion` | Borrador individual para cliente o maestro registrado; no envía mensajes. |
| `revisar_cotizacion_comercial` | Controles de versión, productos, cantidades, precios, vigencia y consultas permitidas a Suministro/Cobranzas. |
| `preparar_cambios_cotizacion` | Diferencias de cantidades, altas, bajas o sustituciones para revisión humana. Nunca recibe precios ni descuentos. |

El escáner, fuzzy, búsqueda de cotizaciones, WhatsApp y QR existentes se conservan. No se trasladó ni modificó su implementación en el núcleo.

## Uso diario sin paneles adicionales

En el asistente de una cotización aparecen las acciones correspondientes a su estado: registrar maestro/motivo, revisar y preparar seguimiento. Los datos opcionales quedan en **Otra información → Seguimiento comercial**. No se agregan tarjetas ni botones a la cabecera principal.

1. Clasificar al contacto con el marcador existente **Maestro de obra**.
2. Registrar **Maestro / referido por** en cada cotización que efectivamente corresponda a esa referencia. El cliente sigue siendo quien compra y debe pagar; la dirección de entrega sigue siendo otro dato.
3. Si no continúa, registrar el motivo y, para falta de stock, los productos concretos. También se puede cerrar el seguimiento para no insistir.
4. Pedir al agente un análisis o un borrador. Abrir **Revisar propuesta en Odoo** para editar el mensaje y programar una actividad o registrar el contacto realizado.

Las asociaciones genéricas entre contactos no atribuyen ventas. Una cotización vencida **no** se marca como rechazada. Se omiten revisiones reemplazadas; una cancelación sin motivo conserva esa incertidumbre. CRM se consulta con su motivo de pérdida registrado y sin duplicar el mismo caso de cotización.

Los borradores de seguimiento se reutilizan mientras estén pendientes, registran destinatario y resultado y crean actividades nativas solo cuando el usuario pulsa **Programar actividad**. El agente no interpreta silencio en WhatsApp como rechazo.

## Cambios desde instrucciones

La IA puede traducir una instrucción natural a cambios estructurados. El servidor verifica IDs de líneas, producto exacto, cantidades positivas, permisos, versión y ausencia de solicitudes activas. El fuzzy ofrece candidatos; una sustitución aproximada exige elegir el producto.

La propuesta conserva las diferencias y una huella de la cotización. **Aplicar cambios revisados** es una acción humana, disponible solo para una cotización abierta y vigente. Si cambiaron sus condiciones, el total previsto o la versión, se exige preparar otra propuesta. Aplicar dos veces no duplica líneas. Cambiar cantidad conserva precio/descuento; agregar o sustituir utiliza la tarifa e impuestos de Odoo.

## Odoo + IA

Los hechos, clasificaciones y cálculos salen del ORM. Las herramientas se registran automáticamente en el orquestador y quedan disponibles para la IA ya configurada. La IA puede interpretar y explicar; no inventa stock, precios, motivos, descuentos ni aprobaciones. Los borradores tienen un texto inicial utilizable aun sin proveedor de IA; el usuario puede editarlo.

Frases con reconocimiento determinista sin IA:

- «contexto de Brenda»
- «cotizaciones perdidas»
- «agenda comercial»
- «revisa S00726»
- «recuperar S00726 al maestro»
- «en S00726 cambia línea 123 a 6» — usar un ID devuelto por la revisión comercial.

## Integraciones

- Ofrece `consultar_cotizaciones_perdidas` con las claves originales `dias`, `perdidas`, `referencia`, `cliente`, `monto`, `motivo` y campos opcionales de trazabilidad.
- Consume exclusivamente con `_consultar`: `evaluar_cobertura_preliminar` y `consultar_situacion_credito`.
- Conserva EV-018 al confirmar por el flujo humano.
- EV-027 registra una señal canónica de una recepción realmente validada. La agenda relaciona productos explícitamente faltantes con recepciones posteriores; exige revisar cobertura, no promete disponibilidad ni envía avisos masivos.
- Las propuestas aprobadas de Marketing se conservan en Odoo; EV-057 registra su aprobación. No confirma ventas ni aplica beneficios.

## Validación

Pruebas en `tests/test_ventas.py` y `tests/test_comercial.py`: contrato real, clasificación, referencia explícita, seguimiento, roles, actividades, diferencias revisables, protección frente a cambios simultáneos, argumentos manipulados y reconocimiento de chat. Ejecutar también las pruebas del núcleo con IA desactivada en una base aislada.

No se necesita modificar el núcleo, el catálogo ni otros agentes. La revisión y aprobación del PR del equipo siguen pendientes hasta que se solicite publicar los cambios.

Validación local del 10/12/2026: núcleo + ambos módulos, **157 pruebas, 0 fallos y 0 errores**, en `migal_usabilidad_20261207`, con el proveedor de IA desactivado durante las pruebas.

Corrección del 11/12/2026: el módulo atiende directamente su prefijo de botones porque el despachador del núcleo evalúa un agente abstracto como un conjunto vacío. Conserva los contratos, roles, lectura del registro y bitácora. Las pruebas llaman al punto público `widget_ejecutar`, incluidos permisos y contexto desactualizado. Núcleo y ambos agentes: **159 pruebas, 0 fallos y 0 errores**, con IA desactivada en base aislada. Este puente local puede retirarse cuando el núcleo corrija su comprobación.

## Cotizaciones por vencer: consulta y acción

- Chat y texto del bot: «cotizaciones por vencer», «cotizaciones por vencer de Carmen Salazar», «cotizaciones por vencer en 14 días» o «cuándo vence S00798». La búsqueda por código informa también si está vencida, cancelada o confirmada. Una revisión reemplazada conduce a la actual accesible.
- Resultado: código enlazado, cliente, fecha de vigencia, días restantes, estado e importe con moneda. Con varios documentos se muestran opciones para abrir, sin seleccionar uno automáticamente. La lista por vencer incluye hoy hasta el plazo indicado; las vencidas se consultan por código o por las herramientas de recuperación.
- Contactos → ficha del cliente → bot → **Cotizaciones por vencer**. El botón **Abrir cotización** lleva al formulario si hay una sola; **Ver cotizaciones** abre la lista filtrada si hay varias. No se añaden botones a la cabecera de Ventas.
- Se muestran hasta 20 filas; se indica el total y se puede acotar o abrir la lista desde la ficha. Compañía, permisos y cliente se comprueban en el servidor al buscar y al abrir. Las consultas no modifican vencimientos ni confirman o envían documentos.
- Los argumentos opcionales nuevos son `cliente` y `referencia`; `dias` conserva su valor predeterminado de 7. El esquema se registra para IA y las frases anteriores funcionan sin IA.

Validación de vencimientos del 11/12/2026: núcleo + Ventas, **151 pruebas, 0 fallos y 0 errores**, con IA desactivada durante las pruebas. Incluye filtro por cliente, límites de fecha, código vencido/cancelado/confirmado, revisión reemplazada, HTML seguro, permisos, compañía y navegación desde el botón público.

Presentación de vencimientos: una sola tabla enlazada, sin repetir la enumeración de la IA ni el bloque «Detalle». Fechas breves según el idioma del usuario, vencimiento en una línea e importes en soles. El botón del bot muestra hasta tres referencias y permite abrir la lista completa.

Validación de presentación del 11/12/2026: **153 pruebas, 0 fallos y 0 errores** (núcleo + Ventas), incluida la composición de respuestas de IA sin duplicación y conservación de respuestas de otras funciones.

## Respuestas comerciales y cotizaciones vencidas

«Cotizaciones vencidas» utiliza `cotizaciones_vencidas`: solo cotizaciones abiertas, activas y no reemplazadas cuya fecha es anterior a hoy. «Cotizaciones por vencer» / «cotizaciones x vencer» incluye hoy y los próximos días. Ambas consultas explícitas se resuelven por reglas aun con IA habilitada; mantienen permisos, guardarraíles y bitácora del núcleo. La IA global sigue habilitada para otras solicitudes.

Las respuestas propias de Ventas y Marketing presentan cada resultado una vez. Las consultas usan tablas compactas; la agenda agrupa cotización y cliente, conserva el responsable y permite abrir documentos. Se muestran cinco filas y el resto queda bajo «Ver más». Los borradores presentan un mensaje y un enlace de revisión, sin repetirlo en otra tabla. Se conservan controles, advertencias, fechas y permisos. No cambia la presentación ni el contenido de las herramientas de otros especialistas.

Validación de presentación comercial y vigencia del 11/12/2026: **176 pruebas, 0 fallos y 0 errores** (núcleo + Ventas + Marketing), sin llamadas externas de IA. Se verifican enrutamiento con IA habilitada, permisos, límites temporales, ausencia de duplicados, detalles desplegables sanitizados y revisión humana de propuestas.
