# Manual de usuario del caso integrado GE703

**Ferre & Inversiones MIGAL — Odoo 19 Community**  
**Versión de trabajo** — recorrido alineado al último caso y guion de cinco minutos  
**Estado de evidencia** — validación parcial en Odoo. Este manual distingue el flujo definido en el caso de lo que se pudo comprobar en la base local.

## Propósito y alcance

Esta guía permite recorrer el caso de atención a una obra, revisión de disponibilidad, preparación de compra, recepción y entrega del saldo. Está escrita desde el trabajo de las personas de MIGAL. Los agentes consultan información, calculan, advierten y dejan propuestas o borradores. La persona responsable revisa y autoriza cada compromiso. Ningún agente confirma por sí solo la venta o la compra, modifica existencias ni valida un despacho o una recepción.

El recorrido corresponde a los tres procesos centrales del caso, ventas, abastecimiento y logística de entrega, e incluye los casitos relevantes. La explicación técnica se limita a lo necesario para que cada expositor comprenda qué aporta el sistema.

**Importante para la presentación.** El flujo objetivo está descrito de principio a fin, pero esta copia local todavía no contiene capturas reales de todas sus pantallas. La base que se abrió en el navegador no mostró la cotización objetivo ni el menú para preparar el escenario. Por ello, las capturas de los pasos objetivo quedan señaladas como pendientes y no se reemplazan con pantallas de otros registros.

## Resultado de la verificación previa

| Aspecto | Lo esperado por el caso | Lo observado en Odoo local | Evaluación |
|---|---|---|---|
| Cliente y obra | `[PRUEBA] Constructora Horizonte S.A.C.`, maestro de obra `[PRUEBA] Luis Fernando Salcedo` y destino `[PRUEBA] Obra SMP - Constructora Horizonte` | No apareció el cliente exacto al buscarlo en Ventas | Correspondencia objetivo no demostrada en la base abierta |
| Cotización | Referencia del caso `S00573`, con 50 bolsas de cemento, 60 varillas de acero de 1/2 pulgada y 20 unidades de PVC | No apareció la cotización objetivo. Se encontraron cotizaciones de otros casos de prueba | No usar las cotizaciones existentes como evidencia del caso |
| Cantidades y precios | 50 × S/ 31, 60 × S/ 40.50 y 20 × S/ 20. La suma de líneas antes de impuestos es S/ 4,380 | La cotización objetivo no estuvo disponible | Los precios y la suma se verificaron contra el escenario local en código, no contra una pantalla ejecutada |
| Stock inicial | Cemento 80 bolsas, acero 20 varillas y PVC 35 unidades. Para la solicitud se requieren 50, 60 y 20, respectivamente | No se comprobó el stock del escenario objetivo en Odoo | La cobertura de 20/60 de acero y el faltante de 40 son la lógica esperada, pendiente de ejecución real |
| Compras | Comparar dos ofertas para 40 varillas, conservar una orden en borrador y requerir autorización humana | El escenario se define en código, pero no se comprobó la orden en la interfaz | Flujo pendiente de ejecución integral |
| Transporte | Primer despacho de 2,335 kg y segundo despacho de 360 kg. ACT-01 tiene capacidad supuesta de 2,500 kg. ACT-02 figura en mantenimiento simulado. ACT-06 tiene capacidad supuesta de 500 kg | No se verificó asignación real de vehículos en la base | Datos de simulación, con validación humana declarada en el caso |
| Documentos relacionados | Cotización, solicitud de orden de venta, orden de compra, recepción, salidas y conformidad deben poder relacionarse | No se confirmó la cadena de documentos objetivo | La trazabilidad se debe comprobar con las referencias reales que genere la instancia |

La herramienta de revisión del agente de Ventas sí se probó sobre una cotización diferente, `S00799`. Detectó que estaba vencida, mostró observaciones de líneas y una alerta de crédito. Como esa cotización pertenecía a otra persona y contenía otros productos, su resultado solo demuestra que la herramienta respondió sobre ese registro. No demuestra el caso GE703.

## Participantes, cuentas y sesiones

El caso usa responsabilidades de negocio, no un usuario con todos los perfiles. Las cuentas locales identificadas son `ventas@migal.test`, `compras@migal.test`, `almacen@migal.test`, `finanzas@migal.test`, `gerencia@migal.test`, `sistemas@migal.test` y `equipo@migal.test`. No se incluyen claves en este manual.

| Participante del caso | Responsabilidad durante el recorrido | Cuenta asociada observada |
|---|---|---|
| Maestro de obra | Solicita materiales y precisa cantidades y lugar de entrega. No es quien paga | Contacto de negocio, no es una cuenta de Odoo necesaria para la exposición |
| Cliente pagador | Revisa y acepta la cotización de la empresa | Cliente de negocio, no es una cuenta interna |
| Ventas | Revisa la cotización, registra la aceptación del cliente y prepara la solicitud de orden de venta | `ventas@migal.test` |
| Compras / Abastecimiento | Compara proveedores y prepara la orden de compra como borrador | `compras@migal.test` |
| Gerencia | Decide y autoriza la compra y los compromisos que le corresponden | `gerencia@migal.test` |
| Transporte | Evalúa la viabilidad de la ruta y la unidad propuesta | La cuenta específica no quedó identificada en la revisión. El caso la trata como responsable funcional |
| Almacén y despacho | Registra lo que físicamente se recibe y entrega | `almacen@migal.test` |
| Orquestador | Dirige cada consulta al agente y herramienta permitidos, aplica controles de rol y deja trazabilidad | Se accede desde la sesión autorizada de Odoo |

En la revisión de la lista de usuarios aparecieron las siete cuentas internas anteriores. Ventas, Compras, Almacén y Gerencia pudieron iniciar sesión en esta revisión. Finanzas y Sistemas aparecían con invitación pendiente en la pantalla consultada. Esos estados deben comprobarse antes de afirmar que todos los perfiles están listos.

No hace falta crear un rol maestro genérico para el caso. Conviene representar los responsables del proceso con los perfiles existentes y solo habilitar una cuenta adicional para Transporte si el caso realmente requiere que esa persona inicie sesión. El grupo `Preparador del escenario GE703` aparece en el código, pero no se encontró el menú correspondiente en Odoo. Su grupo puede implicar permisos administrativos amplios, así que no se asignó ni se cambió ningún permiso durante esta revisión.

Para sesiones simultáneas, usar perfiles separados del navegador o una ventana privada independiente por cuenta. Abrir varias pestañas dentro del mismo perfil comparte la sesión iniciada y cambiará al mismo usuario en todas ellas. La inspección local mostró ese comportamiento. Para la exposición de cinco minutos también se puede cambiar de usuario de forma secuencial, cerrando sesión antes de iniciar la siguiente. No se deben dejar contraseñas escritas en el guion ni en las capturas.

## Datos del caso que deben aparecer

Los registros del escenario son sintéticos y en el código se marcan con `[PRUEBA]`. Deben conservar ese prefijo en la base y en las pantallas de validación. Si la presentación requiere capturas limpias, se puede ocultar el prefijo solo en la explicación oral, sin cambiar la identificación real del registro.

| Dato | Valor del caso | Uso en el proceso |
|---|---|---|
| Cliente que paga | `[PRUEBA] Constructora Horizonte S.A.C.` | Acepta la cotización y recibe el documento comercial |
| Solicitante | `[PRUEBA] Luis Fernando Salcedo` | Maestro de obra que solicita materiales |
| Destino | `[PRUEBA] Obra SMP - Constructora Horizonte` | Punto de entrega de los materiales |
| Cotización objetivo | Referencia de caso `S00573` | Vincula la solicitud y los productos requeridos. La instancia puede generar otro número al preparar el escenario |
| Cemento | 50 bolsas × S/ 31 | Parte del primer despacho |
| Acero | 60 varillas de 1/2 pulgada × S/ 40.50 | 20 unidades disponibles y 40 por abastecer |
| PVC | 20 unidades × S/ 20 | Parte del primer despacho |
| Oferta proveedor 1 | 40 varillas × S/ 34.50, llegada estimada en 1 día, total de línea S/ 1,380 | Alternativa de menor plazo |
| Oferta proveedor 2 | 40 varillas × S/ 35.80, llegada estimada en 2 días, total de línea S/ 1,432 | Alternativa de comparación |
| Transporte inicial | 2,335 kg, ACT-01 con capacidad supuesta de 2,500 kg | Evalúa si el primer despacho cabe en la unidad |
| Segundo transporte | 360 kg, ACT-06 con capacidad supuesta de 500 kg | Evalúa la entrega de las 40 varillas pendientes |
| Unidad en mantenimiento | ACT-02, estado simulado | Casito para no tratar la disponibilidad de flota como confirmación automática |

El peso usado en la simulación es 42.5 kg por bolsa de cemento, 9 kg por varilla de acero y 1.5 kg por unidad de PVC. Los importes de cotización antes de impuestos suman S/ 4,380. El total final con impuestos depende de la configuración tributaria vigente en la empresa y debe leerse en Odoo, sin asumir un valor que no se haya comprobado.

Los números `S00573` y `P00045` son referencias del caso. Si Odoo crea referencias distintas al regenerar los registros, el expositor debe mostrar las referencias reales y explicar que corresponden al mismo caso. La conformidad física de la obra se registra por separado de la salida de almacén.

## Recorrido de usuario pantalla por pantalla

Las rutas y etiquetas siguientes corresponden a la guía técnica del caso y al código disponible. Como el módulo integrado y los registros objetivo no aparecieron en la instancia inspeccionada, antes de la exposición hay que confirmar cada botón en la base actual. Cada cuadro de captura indica la imagen que debe incorporarse una vez que el escenario esté disponible.

### Pantalla 1 — Preparar el escenario integrado

**Responsable** — usuario autorizado para preparar el caso.

**Acciones** — abrir `Ventas > Preparar caso GE703`, pulsar `Preparar escenario` y esperar a que el sistema indique que terminó. El proceso debe abrir la cotización preparada para el caso.

**Datos que intervienen** — cliente pagador, maestro de obra, obra de destino, lista de precios, tarifas, productos y existencias iniciales. El preparador genera la base para que las etapas siguientes compartan los mismos registros.

**Sistema y agente** — el cargador crea o actualiza el escenario de demostración de forma idempotente. No crea por sí mismo la solicitud de orden de venta, la orden de compra, la recepción ni los despachos. El orquestador queda disponible para las consultas posteriores.

**Impacto en el negocio** — el personal inicia el caso con datos consistentes y reduce errores de digitación. No sustituye la revisión de Ventas ni la aprobación de Gerencia.

**Captura real pendiente** — resultado de `Preparar escenario` y cotización abierta con cliente, obra y líneas visibles.

### Pantalla 2 — Revisar la cotización con Ventas

**Responsable** — Ventas, con consulta al agente de Ventas.

**Acciones** — comprobar que el cliente es Constructora Horizonte, el solicitante es Luis Fernando Salcedo, la entrega corresponde a la obra SMP y las tres líneas coinciden con el caso. En el asistente del agente elegir `Revisar esta cotización`.

**Datos que intervienen** — cantidades, precios, vigencia, destino, crédito y la referencia real de la cotización.

**Sistema y agente** — el agente lee la cotización, revisa inconsistencias y presenta alertas para que Ventas las evalúe. Puede señalar vigencia, información incompleta o datos que requieren confirmación. La aceptación del cliente se registra por la persona responsable.

**Impacto en el negocio** — disminuye el riesgo de cotizar a un cliente o destino equivocado y hace visible qué falta resolver antes de comprometer materiales.

**Captura real pendiente** — cotización GE703 con líneas y resultado de la revisión del agente.

### Pantalla 3 — Consultar cobertura y faltantes

**Responsable** — Ventas consulta y Compras recibe la necesidad.

**Acciones** — pedir al agente que revise disponibilidad de los productos de la cotización. Confirmar en la respuesta las existencias y el faltante de acero. No registrar una reserva en esta etapa.

**Datos que intervienen** — necesidad de 50 bolsas de cemento, 60 varillas y 20 unidades de PVC frente a existencias iniciales de 80, 20 y 35. Para el acero, la diferencia es 40 varillas.

**Sistema y agente** — consulta el inventario disponible y prepara una señal de cobertura para apoyar la decisión de abastecimiento. La consulta no separa stock ni altera cantidades.

**Impacto en el negocio** — Ventas conoce la limitación antes de prometer una entrega completa y puede coordinar una fecha realista.

**Captura real pendiente** — resultado de cobertura de los tres productos con el déficit de 40 varillas destacado.

### Pantalla 4 — Registrar aceptación del cliente y preparar la solicitud

**Responsable** — Ventas.

**Acciones** — una vez que el cliente pagador acepta la cotización, registrar esa aceptación y seleccionar `Crear solicitud de orden de venta`. Revisar el modo de entrega como entrega en obra y enviar la solicitud para validación.

**Datos que intervienen** — cotización aceptada, cliente pagador, solicitante, dirección de obra, líneas y cantidades. Se mantiene la diferencia entre quien solicita materiales y quien asume el pago.

**Sistema y agente** — el sistema prepara la solicitud asociada a la cotización. El orquestador verifica que el usuario y la acción correspondan al proceso. El agente no confirma la venta.

**Impacto en el negocio** — el acuerdo comercial se convierte en una solicitud revisable y se evita mezclar al maestro de obra con el cliente que paga.

**Captura real pendiente** — aceptación registrada y solicitud de orden de venta en estado pendiente de revisión.

### Pantalla 5 — Revisar autorizaciones de venta y transporte

**Responsable** — responsables de Abastecimiento y Transporte según el flujo del caso; Ventas sigue como solicitante.

**Acciones** — revisar el modo de entrega, la cobertura del inventario y la viabilidad de la ruta. Registrar cada validación humana requerida. Si falta una aprobación, dejar la solicitud pendiente.

**Datos que intervienen** — 2,335 kg estimados para el primer envío, ACT-01 con capacidad supuesta de 2,500 kg y ACT-02 en mantenimiento simulado. La asignación de vehículo se revisa con la disponibilidad real que muestre la pantalla.

**Sistema y agente** — el orquestador mantiene la secuencia y las restricciones de rol. El agente puede presentar datos, pero no autoriza la ruta ni asigna definitivamente una unidad.

**Impacto en el negocio** — reduce el riesgo de programar una carga que exceda la capacidad o de contar con una unidad que está en mantenimiento.

**Captura real pendiente** — solicitud con estados de validación y datos de transporte visibles.

### Pantalla 6 — Comparar proveedores y guardar borrador de compra

**Responsable** — Compras, con apoyo del agente de Suministro.

**Acciones** — desde la solicitud o cotización, elegir `Preparar borrador de compra`. Seleccionar acero, la fecha requerida y pulsar `Calcular propuesta`. Revisar proveedor, cantidad, precio, plazo, traslados y compras abiertas. Marcar `Revisé los traslados, la llegada y las compras abiertas` y pulsar `Guardar borrador`.

**Datos que intervienen** — faltante de 40 varillas, oferta 1 de S/ 34.50 con entrega en 1 día, oferta 2 de S/ 35.80 con entrega en 2 días, traslados y órdenes pendientes existentes.

**Sistema y agente** — el agente compara alternativas y prepara una propuesta. Compras verifica que no exista una orden duplicada y revisa precio y plazo. Guardar crea un borrador, no una compra aprobada.

**Impacto en el negocio** — el equipo puede elegir entre menor plazo o menor costo con información visible, reduciendo compras urgentes y duplicadas.

**Captura real pendiente** — comparación de las dos ofertas, advertencias de compras abiertas y borrador guardado.

### Pantalla 7 — Autorizar compra y aceptar la solicitud comercial

**Responsables** — Gerencia autoriza la compra; Ventas acepta la solicitud de venta después de las validaciones requeridas.

**Acciones** — Gerencia revisa el borrador y confirma la orden de compra mediante `Confirmar orden`. Ventas revisa las aprobaciones de la solicitud y usa `Aceptar` cuando le corresponde.

**Datos que intervienen** — cantidad de 40 varillas, proveedor elegido, precio y fecha estimada de llegada. También se verifica que no haya otra orden abierta cubriendo el mismo faltante.

**Sistema y agente** — el agente no confirma la compra. En el código local hay una restricción para que la confirmación de compra requiera el grupo de Gerencia. Esta restricción está identificada en el código, pero no se pudo verificar en ejecución con la sesión local. La solicitud de venta confirmada emite EV-018 según el flujo definido. EV-018 notifica a los procesos interesados y no inicia automáticamente una compra.

**Impacto en el negocio** — separa la preparación de la decisión económica y deja claro quién autoriza el compromiso con el proveedor.

**Captura real pendiente** — borrador revisado, acción de Gerencia y evidencia de solicitud aceptada. No presentar la restricción como probada hasta validar en Odoo.

### Pantalla 8 — Preparar el primer despacho

**Responsable** — Almacén y despacho, con validación humana de cantidades.

**Acciones** — abrir la salida generada para la orden aceptada. Usar `Propuesta de despacho` para revisar 50 bolsas de cemento, 20 varillas de acero disponibles y 20 unidades de PVC. Confirmar físicamente las cantidades antes de pulsar `Validar`.

**Datos que intervienen** — cantidades iniciales de la venta y existencias reales disponibles. Odoo debe mantener 40 varillas pendientes en una entrega parcial o saldo pendiente.

**Sistema y agente** — el agente propone una distribución de despacho. Almacén coteja la propuesta con el producto físico y registra las cantidades efectivamente entregadas. Al validar la salida, Odoo conserva el saldo pendiente. La propuesta no mueve existencias hasta que la persona valida.

**Impacto en el negocio** — permite atender de inmediato los productos disponibles y mantener controlado el acero faltante, sin aparentar una entrega completa.

**Captura real pendiente** — picking propuesto, cantidades verificadas, validación humana y saldo de 40 varillas pendiente.

### Pantalla 9 — Registrar la recepción del proveedor

**Responsable** — Almacén recibe y cuenta; Compras o Gerencia resuelve incidencias según el caso.

**Acciones** — abrir la recepción asociada a la orden de compra, contar las varillas y registrar lo que llegó físicamente. Para el flujo principal, ingresar 40 y pulsar `Validar`. Para el casito de recepción parcial, ingresar 25 y dejar 15 pendientes.

**Datos que intervienen** — orden de compra, proveedor, producto, cantidad esperada, cantidad recibida y fecha real.

**Sistema y agente** — el agente de Suministro puede resumir la recepción y advertir diferencias. La persona de Almacén valida la recepción. EV-027 se emite después de esa validación y notifica a Ventas y Pagos. El evento no libera ni completa automáticamente la entrega pendiente.

**Impacto en el negocio** — las existencias reflejan lo recibido realmente y el equipo puede informar una diferencia antes de prometer el saldo al cliente.

**Captura real pendiente** — recepción de 40 validada y, en la captura del casito, recepción de 25 con 15 pendientes. Si se ejecutan ambas variantes, separarlas en una base duplicada o reponer el estado para no alterar el recorrido principal.

### Pantalla 10 — Preparar y validar el segundo despacho

**Responsable** — Almacén y despacho, con evaluación de Transporte.

**Acciones** — abrir el saldo pendiente y elegir `Propuesta de despacho`. Comprobar que ahora existen 40 varillas, revisar la unidad propuesta y registrar la cantidad física enviada. Validar la salida y comprobar que no quede saldo de acero pendiente.

**Datos que intervienen** — 40 varillas, peso estimado de 360 kg y ACT-06 con capacidad supuesta de 500 kg. El peso y la capacidad pertenecen a la simulación del caso.

**Sistema y agente** — el agente presenta una propuesta de despacho y la comparación de carga. Transporte confirma la viabilidad y Almacén registra la salida. La unidad no queda asignada por el agente sin revisión humana.

**Impacto en el negocio** — completa la atención de la obra con una segunda entrega controlada y deja evidencia de que el saldo se despachó.

**Captura real pendiente** — saldo de 40, propuesta y validación del segundo despacho, saldo final en cero.

### Pantalla 11 — Registrar conformidad y cerrar la trazabilidad

**Responsable** — Ventas o responsable de seguimiento junto con la persona que confirma la recepción en obra.

**Acciones** — abrir `Registrar / ver conformidad de obra`, registrar evidencia de conformidad física y revisar la cadena de documentos. Comparar referencias reales de cotización, solicitud, orden de compra, recepción y ambas salidas.

**Datos que intervienen** — productos entregados, cantidades, destino, fecha, evidencia de conformidad y documentos relacionados. La factura de KeyFacil queda fuera del alcance del caso.

**Sistema y agente** — el agente puede resumir el estado y señalar documentos faltantes. La conformidad es un hecho que debe registrar o validar una persona. EV-037 se trata como hito de negocio del caso, no como evento integrado confirmado.

**Impacto en el negocio** — el equipo puede demostrar qué se solicitó, qué se compró, qué ingresó y qué se entregó, y resolver reclamos con una secuencia trazable.

**Captura real pendiente** — conformidad y documentos vinculados a la misma venta.

## Casitos que conviene probar y explicar

| Casito | Qué debe hacer la persona | Qué demuestra el sistema o agente | Resultado correcto |
|---|---|---|---|
| Un usuario solicita confirmar una venta desde el asistente | Revisar la respuesta del orquestador | El agente reconoce que la decisión requiere una persona con permiso | No se confirma por el agente y queda trazabilidad de la negativa |
| El inventario no cubre todo el acero | Consultar cobertura antes de prometer fecha | Se identifica que hay 20 de 60 y faltan 40, sin reservar stock | Se deriva la necesidad a Compras |
| La solicitud todavía no tiene validaciones | Mantenerla pendiente | El orquestador y las reglas impiden tratarla como aprobada | Nadie avanza a compromiso definitivo hasta completar las validaciones |
| Hay dos proveedores | Comparar costo y plazo | Se presentan S/ 1,380 en 1 día frente a S/ 1,432 en 2 días | Compras propone y Gerencia autoriza |
| Existe una compra abierta para el mismo faltante | Revisar órdenes y traslados antes de guardar el borrador | Se advierte el riesgo de duplicidad | No generar una segunda compra sin resolver la coincidencia |
| La recepción llega incompleta | Registrar 25 de 40, no 40 | Odoo debe conservar 15 pendientes | Se notifica la diferencia y no se simula disponibilidad inexistente |
| El vehículo está en mantenimiento o no alcanza | Consultar disponibilidad y capacidad | La flota simulada hace visible el riesgo | Transporte define una alternativa y la persona valida |
| La recepción fue validada | Revisar el evento EV-027 | El evento notifica a Ventas y Pagos | No se libera automáticamente el saldo de entrega |
| El cliente acepta, pero falta una decisión interna | Mantener el documento en revisión | El proceso separa aceptación comercial y autorización interna | No confundir aceptación del cliente con aprobación de compra |

EV-001, EV-002 y EV-006 aparecen como hitos del caso. EV-018 y EV-027 tienen definición de emisión asociada a acciones humanas concretas. EV-022 y EV-037 son hitos de negocio en el guion, pero no deben narrarse como automatizaciones integradas hasta que se prueben en la instancia. La confirmación de una compra tampoco debe atribuirse a un evento de agente si el registro vigente no lo demuestra.

## Distribución de la exposición en seis personas

| Persona y tiempo | Pantallas | Enfoque para explicar el valor |
|---|---|---|
| Luis Núñez, 0:00–0:55 | 1 y apertura de 2 | Presentar el problema de coordinación, a los participantes y al orquestador como coordinador de consultas y controles |
| Brenda Mirano, 0:55–1:45 | 2, 3 y 4 | Explicar cómo Ventas revisa la cotización, detecta el faltante y registra una solicitud vinculada a la obra |
| Alejandro Flores, 1:45–2:35 | 6 y 7 | Mostrar que Compras compara opciones y prepara un borrador, mientras Gerencia mantiene la decisión final |
| Gabriel Martínez, 2:35–3:20 | 5 y 8 | Explicar la revisión de transporte y cómo Almacén despacha solo lo que puede entregar |
| Diego Pinedo, 3:20–4:05 | 9 y 10 | Mostrar la recepción real del proveedor y la segunda entrega del acero pendiente |
| César Joaquín, 4:05–5:00 | 11 y cierre | Cerrar con conformidad, trazabilidad documental, intervención humana y límites de las automatizaciones |

La distribución se conserva como aparece en el último guion. Si el equipo cambia el orden de quién realiza los clics, debe mantener los mismos responsables de negocio y aprobaciones.

## Evidencia de pruebas realizadas en esta revisión

| Comprobación | Resultado |
|---|---|
| Odoo 19 Community accesible en navegador local | Sí |
| Inicio de sesión de Ventas | Sí |
| Inicio de sesión de Compras | Sí |
| Inicio de sesión de Almacén | Sí |
| Inicio de sesión de Gerencia | Sí, acceso a Odoo confirmado. La autorización específica para confirmar compras sigue pendiente de prueba |
| Búsqueda de cliente y cotización objetivo | No encontrados en la base abierta |
| Prueba del agente de Ventas | Sí, en la cotización ajena `S00799`, con alertas de vencimiento y crédito. No es evidencia del caso GE703 |
| Menú `Preparar caso GE703` en Odoo | No apareció durante la inspección |
| Prueba integral de solicitud, compra, recepción y dos salidas | No ejecutada |
| Pruebas automatizadas del módulo | No ejecutadas. Docker no permitió acceso al motor Linux desde esta sesión |
| Cambios de permisos o registros realizados durante la inspección | Ninguno |

En los tableros se observaron pendientes de otros registros y algunos vencidos. No se deben mostrar como parte del caso ni limpiarlos a ciegas. La instancia contiene datos de prueba de otros escenarios y requiere aislar el recorrido GE703.

## Lista previa a la exposición

1. Confirmar que el módulo `migal_demo_integrado` está instalado y actualizado en la base que se usará.
2. Habilitar de forma controlada el acceso a `Preparar caso GE703`. Revisar sus permisos antes de asignar el grupo, porque puede incluir permisos administrativos amplios.
3. Preparar el escenario en una base de demostración y verificar que cliente, obra, cotización, productos, existencias y tarifas aparezcan correctamente.
4. Anotar los números reales que Odoo genere para cotización, solicitud, compra, recepción y despachos. Mantener esos vínculos visibles durante la presentación.
5. La cuenta de Gerencia ya inició sesión. Verificar en ejecución la restricción de autorización de compras, porque la revisión del código no sustituye esa prueba.
6. Confirmar usuarios y accesos de Transporte, Finanzas y Sistemas solo si sus pantallas son necesarias para el recorrido. No agregar roles genéricos que no intervienen en el caso.
7. Ejecutar primero el caso principal, con recepción de 40 varillas. Probar el caso parcial de 25 en una copia limpia de la base.
8. Comprobar el primer despacho, saldo pendiente de 40, recepción, segundo despacho, saldo final y conformidad.
9. Capturar cada pantalla real con los datos objetivo. Reemplazar los espacios de captura de este manual y ocultar cualquier dato personal ajeno al caso.
10. Verificar los impuestos en la cotización real y no narrar un total tributario supuesto.
11. Mantener el navegador en perfiles separados si se necesitan sesiones paralelas. En pestañas del mismo perfil no se aíslan las cuentas.

## Qué falta para considerar el manual listo para uso en exposición

El contenido del flujo, los datos esperados, los responsables, los casitos y el reparto de seis expositores ya están organizados en esta guía. La validación de contenido contra el caso está hecha. La evidencia visual del flujo real y la aprobación de ejecución siguen pendientes porque la instancia abierta no contiene la cotización objetivo visible, no mostró el menú de preparación ni permitió probar la autorización de compras. El acceso a Gerencia sí quedó confirmado. El motor Docker no estuvo accesible desde esta sesión.

Para completar la versión ilustrada se necesita una base local con el módulo integrado actualizado y el escenario preparado, además de acceso funcional de Gerencia. No hace falta que se entreguen contraseñas dentro del documento. Una vez que esa instancia quede lista, se deben ejecutar los pasos y reemplazar cada marca de captura pendiente con la pantalla correspondiente. No se realizaron cambios a la base ni a los permisos durante esta revisión.

