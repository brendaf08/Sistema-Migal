# Implementar la experiencia y el control comercial MIGAL

Componentes: `migal_ui` (19.0.1.9.0) y `migal_finanzas` (19.0.1.2.0), sobre Odoo 19 y el `main` que incluye el PR #34. Se instalan por dependencia los módulos nativos y especialistas necesarios. El núcleo de Odoo y los contratos del orquestador se conservan.

## Actualizar una base del equipo

1. Obtener la rama aprobada y respaldar **base de datos y filestore** por el procedimiento privado del equipo. Registrar el commit previo con `git rev-parse HEAD`. Mantener el respaldo y las credenciales fuera del repositorio.
2. Abrir `infra/odoo`, comprobar `.env` y Docker Desktop. Actualizar con `bash actualizar.sh` (macOS/Linux) o `powershell -ExecutionPolicy Bypass -File .\actualizar.ps1` (Windows).
3. Estos scripts instalan y actualizan también los dos módulos nuevos. No cargan datos de demostración, no eliminan usuarios ni operaciones y no crean facturas. Si la actualización falla, conservar el log y corregir la causa antes de reabrir Odoo.
4. Recargar el cliente con Ctrl+F5 o Cmd+Shift+R. Las preferencias personales de menú del navegador se conservan.
5. Desde la raíz del repositorio ejecutar la verificación de solo lectura:

```bash
cd infra/odoo
docker compose exec -T odoo odoo shell -d ferre_inversiones_migal --no-http < ../../herramientas/verificar_experiencia_migal.py
```

En PowerShell, usar `Get-Content -Raw -Encoding UTF8 ..\..\herramientas\verificar_experiencia_migal.py | docker compose exec -T odoo odoo shell -d ferre_inversiones_migal --no-http` con `$OutputEncoding = [System.Text.UTF8Encoding]::new()`. Resolver los avisos `PENDIENTE` antes de registrar dinero real.

La instalación no obliga a activar `es_PE`: las etiquetas utilizan el mecanismo de traducciones de Odoo. Una instalación peruana debe cargar su idioma y localización fiscal mediante sus ajustes normales.

## Configuración operativa

- Configurar la compañía, su moneda y el plan contable. Conservar las cuentas por cobrar/pagar de los clientes y proveedores. No generar cuentas, bancos ni saldos iniciales ficticios en una base operativa.
- En **Finanzas → Configuración → Medios de cobro y pago**, Sistemas crea los medios autorizados: efectivo, transferencia, tarjeta, Yape, etc. Cada uno apunta al diario de caja/banco de su compañía, a sus métodos de entrada/salida y a la cuenta de cobros/pagos pendientes correspondiente. Activar referencia obligatoria cuando proceda. El método de salida es necesario para pagar proveedores.
- Registrar dinero efectivamente recibido o pagado. La orden propone el saldo y el medio resuelve diario/método. El registro conserva el asiento nativo del pago; no acredita por sí solo conciliación bancaria.
- La factura o boleta se emite en **Key Fácil**. En la orden solo se guarda su estado, código y fecha disponible. Registrar ese código no modifica la deuda ni crea otra factura.
- La fecha acordada de pago es explícita. Una fecha antigua de venta no convierte automáticamente la deuda en vencida.

## Usuarios y permisos

Crear o reutilizar usuarios desde Ajustes → Usuarios, asignar su compañía y enviar/configurar sus credenciales por un canal privado. No hay contraseñas predeterminadas ni creación automática de cuentas privilegiadas. Una cuenta personal por integrante conserva la trazabilidad; una cuenta de equipo de pruebas puede reunir los permisos operativos necesarios.

| Perfil | Grupos que se configuran según su responsabilidad |
|---|---|
| Ventas / Marketing | Ventas: usuario; Vendedor de solicitudes de orden de venta; CRM según su función |
| Almacén | Inventario: usuario; Transporte si valida esa aprobación |
| Compras / Abastecimiento | Compras: usuario; Responsable de Abastecimiento; Inventario si opera recepciones |
| Finanzas | Facturación/contabilidad: usuario (`account.group_account_invoice`); registra cobros/pagos y consulta cartera |
| Gerencia | Ventas: administrador; permisos contables para consultar finanzas; coordinación de solicitudes cuando corresponda |
| Sistemas | Administración de ajustes y medios de pago; añadir permisos operativos solo si también cumple esa función |

Los grupos técnicos de las solicitudes son `sale_order_request.group_sale_order_request_salesperson`, `group_sale_order_request_supply`, `group_sale_order_request_transport` y `group_sale_order_request_coordinator`. Personalizar el menú no concede permisos. Las credenciales y usuarios de una base local no se transfieren mediante Git.

## Continuidad de datos anteriores

- Las órdenes sin facturas internas publicadas originan deuda comercial desde su confirmación. Sus cobros vinculados se cuentan una sola vez.
- Las órdenes de venta/compra que ya tienen una factura interna publicada conservan **el tratamiento contable anterior**, incluidos sus plazos y conciliaciones; se excluyen del segundo cargo por orden. Sus documentos internos se mantienen para consulta, no se borran ni se vuelven a emitir.
- Los apuntes contables anteriores se incorporan por su residual. Una factura de 1,000 con 400 pagados conserva 600 pendientes; ese pago no se interpreta como otro anticipo.
- Un pago parcialmente aplicado a otra deuda solo aporta el crédito residual disponible al estado de cuenta. El asistente de aplicación de anticipos admite únicamente un pago completo sin aplicaciones anteriores, en la misma compañía/moneda y para el mismo cliente.
- Las órdenes históricas parcialmente facturadas siguen el criterio contable anterior. Antes del cambio operativo, Finanzas debe revisar su porción no facturada y decidir su migración; el despliegue no inventa un segundo cargo ni cambia documentos publicados.
- Los saldos a favor por cancelación o anticipos requieren revisión de Finanzas; no se hacen devoluciones automáticas. No se compensan créditos entre clientes ni entre proveedores.
- Los enlaces de estados de cuenta anteriores sin compañía asignada siguen las restricciones de seguridad de `main`: revisar/revocar y regenerar desde la compañía correcta cuando sea necesario.

## Demostración opcional

`herramientas/datos_demo_experiencia.py` crea datos `[PRUEBA]` solo si la base se llama `migal_demo*` o `migal_preparacion*`. Requiere módulos y plan contable ya instalados. Ejecutarlo con el shell de Odoo igual que el verificador, indicando esa base y su filtro si procede. **No ejecutarlo en la base operativa**.

Crea cuatro productos de ferretería con precios/costos coherentes, dos clientes ficticios, dos proveedores, una cotización, una venta entregada y cobrada, otra sin stock con 90% de abono y referencia externa ficticia, una venta a crédito y dos compras. Usa un diario y un medio de efectivo exclusivamente sintéticos. No crea usuarios ni envía comprobantes. La segunda ejecución no duplica datos. No borra el conjunto anterior ni sustituye a los clientes conservados en la base local de Brenda.

## Validación y reversión

En una base aislada, ejecutar los tests del núcleo, los especialistas, solicitudes, reportes, OCR y los dos módulos nuevos. Ejemplo de actualización seleccionada:

```bash
docker compose run --rm --no-deps odoo odoo -d BASE_DE_PRUEBAS \
  -u migal_agente,migal_agente_suministro,sale_order_request,migal_ui,migal_finanzas \
  --test-enable --test-tags /migal_agente,/migal_agente_suministro,/sale_order_request,/migal_ui,/migal_finanzas \
  --stop-after-init --http-port=8070 --max-cron-threads=0
```

Comprobar el resumen de pruebas, no solo el código de salida. Ensayo operativo: confirmar venta, comprobar deuda, registrar un abono, registrar referencia externa sin cambiar el saldo, completar el cobro y validar entrega; repetir con falta de stock y una compra pendiente. Verificar accesos con cada rol.

Si se requiere reversión, detener Odoo, volver al commit anterior y restaurar el respaldo de base y filestore correspondiente siguiendo el procedimiento del equipo. Volver solo al código anterior no revierte una actualización de esquema. No usar `down -v`, desinstalar módulos financieros ni borrar operaciones como mecanismo de reversión.
