# Control financiero MIGAL

Las órdenes confirmadas originan compromisos comerciales. No se crean facturas internas ni asientos de ingresos desde las órdenes. KeyFacil conserva la emisión externa; su referencia no duplica deuda ni cobros.

El resumen de la venta está integrado en la hoja para mantener todo el ancho de los productos. En órdenes confirmadas prioriza total, cobrado y saldo pendiente, junto a la fecha acordada y las acciones de cobro autorizadas. Entrega y comprobante externo tienen bloques propios; los despachos y la solicitud se despliegan al consultarlos. En borradores solo muestra el total de cotización; una venta cancelada remite a los cobros del cliente sin presentar deuda activa. La disposición del resumen no cambia las validaciones ni los permisos de cada acción.

- Cobros: la orden conserva el pago nativo, con validación de importe, fecha y compañía. El formulario selecciona diario y método desde un medio configurado.
- Compras: las órdenes confirmadas muestran compromiso, pagos vinculados y saldo. La fecha acordada de pago determina vencimiento; no se deduce del plazo del proveedor ni de la recepción.
- Cliente: la pestaña Cuenta comercial y el agente de cobranzas utilizan la misma fuente de órdenes, cobros y residuales de apuntes contables anteriores. Un anticipo sin aplicar reduce el saldo neto, pero la orden conserva su saldo hasta su aplicación.
- Aplicar anticipo: permite asignar un cobro completo a una sola orden del mismo cliente, compañía y moneda, sin crear otro pago. No permite repartir un pago entre varias órdenes.
- Cancelación con dinero recibido: el estado de cuenta informa saldo a favor para revisión de devolución; no ejecuta devoluciones automáticas.
- Conciliación de caja/banco y reconocimiento contable de ingresos siguen siendo procesos separados. No se presume una conexión con bancos ni con KeyFacil.

Las lecturas agregadas elevadas se limitan al rol autorizado y a la compañía activa. No elevan permisos para escribir operaciones. Marketing recibe únicamente la bandera de exclusión de crédito, incluso en la bitácora.

Pruebas: `odoo -d BASE -u migal_finanzas --test-enable --test-tags /migal_finanzas --stop-after-init`.

Configuración: Medios de cobro y pago en Finanzas → Configuración, solo para Sistemas. Cada medio define diario, método de entrada/salida y necesidad de referencia. En el entorno local solo está configurada la caja sintética. Transferencias, Yape y tarjeta requieren seleccionar la cuenta real o de pruebas de destino antes de habilitarse.

Las órdenes que ya tienen facturas internas publicadas conservan el tratamiento contable anterior y se excluyen del cargo comercial por orden. Los pagos ya conciliados no se reutilizan como anticipos; los créditos parcialmente aplicados aportan solo el residual. Los movimientos y reversiones de pagos vinculados a órdenes se excluyen de la segunda fuente para evitar duplicaciones. El mismo criterio se aplica a proveedores.

Ver la [guía de despliegue](../../infra/odoo/EXPERIENCIA_MIGAL.md) para requisitos, roles, pruebas y reversión. Las lecturas de compatibilidad no generan nuevas facturas ni reconocen ingresos desde las órdenes.

## Cobranza desde órdenes

La lista priorizada y el borrador individual de recordatorio incluyen órdenes con saldo y residuales históricos sin duplicarlos. Las órdenes sin fecha acordada se muestran como pendientes, nunca como vencidas. Los anticipos sin aplicar se informan para revisión; no se reparten entre documentos automáticamente. No se envían mensajes.

## Continuar desde la operación

Ventas y compras muestran el siguiente paso. Las entregas y recepciones se abren desde el pedido; los movimientos permiten volver a su origen. ¿Qué falta?, Explicar saldo, Preparar mensaje y Resumen para Key Fácil preparan información para revisar y copiar, sin confirmar, enviar, cobrar ni emitir. Las cancelaciones explican que los movimientos existentes requieren revisión.

## Cobros y pagos sencillos

El formulario identifica la operación, muestra saldo actual, importe recibido/pagado y saldo que quedaría. El medio habitual del usuario se propone visible y se conserva solo tras guardar un movimiento válido; se descarta como propuesta si pertenece a otra compañía. La referencia requerida y las validaciones originales se mantienen. Guardar regresa al pedido, y el reintento no duplica el pago.

### Acciones por estado
Se retiraron los paneles de ayuda permanente de ventas, compras y movimientos. La cotización muestra su total nativo sin resumen duplicado. Las acciones de solicitud, WhatsApp e impresión requieren cliente y productos; las solicitudes existentes conservan su acceso y las validaciones del servidor. Cobro, recepción y entrega siguen disponibles en su etapa, con permisos originales.

Los botones Escanear lista y Abrir en WhatsApp se ocultan en el formulario de ventas: sus funciones siguen disponibles desde el agente, con los permisos y controles existentes.

La ficha de Contactos conserva sus saldos comerciales, pero concentra la consulta y el envío del estado de cuenta en el agente. Registrar cobros, pagar compras y aplicar anticipos siguen siendo acciones de la persona autorizada, con las restricciones originales.
