# Agente de cuentas por pagar

- **Responsable:** Diego Pinedo · **Revisa el PR:** Gabriel · **Aprobación final:** Luis
- **Módulo:** `custom_addons/migal_agente_pagos` · **Modelo:** `migal.agente.pagos` · **Rama:** `feat/agente-pagos`
- **Roles que atiende:** FCO (Facturación, contabilidad y cobros), GER (Gerencia)
- **Herramienta de código sugerida:** Claude Code
- **Estado:** TO-BE en construcción. Lo marcado «ya funciona» está implementado y probado en la base.

Lee primero [AGENTS.md](../../AGENTS.md) y la [guía del equipo](README.md). Los contratos completos están en [INT-02](../../arquitectura/integraciones/INT-02-contratos-agentes.md).

## 1. Ya funciona (punto de partida)

| Herramienta | Qué hace | Roles |
|---|---|---|
| `facturas_por_vencer` | Documentos pendientes de pago que vencen pronto, ya vencieron o no tienen fecha acordada. | FCO, GER |
| `resumen_obligaciones` | Por pagar, vencido y próximos 7 días (la consume contabilidad). | FCO, GER |
| `cruzar_factura` | Compara la factura del proveedor con la orden de compra, la recepción y los precios, y avisa de pagos o notas de crédito sin aplicar. | FCO, GER |
| `facturas_por_revisar` | Lista las facturas abiertas (también en borrador) con diferencias o pagos sin aplicar, y las compras recibidas sin factura registrada. | FCO, GER |
| `proponer_programa_pagos` | Sugiere el orden de pago por vencimiento: excluye las facturas observadas y los borradores, y muestra aparte los gastos sin orden de compra. | FCO, GER |
| `preparar_factura_compra` | Crea en borrador la factura de un comprobante sin XML, con lo recibido y aún no facturado de la orden. Registra el total del comprobante si se indica. No la publica. | FCO |

Nota: el módulo `migal_finanzas` redefine `facturas_por_vencer` y `resumen_obligaciones` para incluir las órdenes de compra confirmadas sin factura publicada. La conducta vigente de ambas herramientas se modifica en ese módulo.

MIGAL registra en Odoo las facturas de sus proveedores; la factura es el documento de control de este agente. Los comprobantes llegan principalmente en PDF.

Registro de un comprobante en PDF o en papel:

1. Pedir en el chat el borrador con el número, la orden de compra y el total, por ejemplo «preparar la factura F001-00000123 de la orden P00006 por 481.44».
2. Abrir el borrador, completar la fecha de emisión y adjuntar el PDF.
3. Revisar las diferencias antes de publicar.

El campo «Total del comprobante» de la factura de proveedor también se puede completar a mano. Cuando tiene valor, `cruzar_factura` agrega el control del mismo nombre (admite 0.05 de redondeo); si no coincide, la factura queda observada y fuera del programa de pagos. Los cambios del campo quedan en el historial de la factura.

Cuando la factura tiene un XML electrónico (importado o adjunto), `cruzar_factura` agrega el control «Factura electrónica», que compara moneda, total, cantidades y precios netos. `facturas_por_revisar` y `proponer_programa_pagos` aplican el mismo control.

Importación de la factura electrónica (UBL 2.1 con el formato de SUNAT), al subir el XML en las facturas de proveedor:

- Reconoce al proveedor registrado por su RUC, aunque el XML lo declare solo como identificación, y no modifica su ficha. No crea proveedores a partir de ese dato.
- Completa el número del comprobante cuando tiene el formato de serie y correlativo. La factura queda en borrador.
- Con el número de la orden de compra en el XML, Odoo vincula la factura si el total coincide o si los precios coinciden. Sin ese número, solo cuando hay una única orden del proveedor con el mismo total.

Límites conocidos:

- Probado con XML ficticios; falta comprobar un archivo real de un proveedor.
- Si el total coincide con el de la orden, Odoo sustituye las líneas del XML por las de la orden. El control «Factura electrónica» advierte la diferencia, pero no corrige la factura.
- Con descuentos o cargos generales en el XML, solo se compara el total.
- Una unidad de medida distinta en la orden se informa como diferencia.

Eventos que escucha (dejan una nota interna, sin modificar el documento):

| Evento | Qué hace |
|---|---|
| `EV-027` Recepción validada | Cruza las facturas pendientes de la orden recibida y anota el resultado en cada una. |
| `EV-058` Inconsistencia contable | Anota la observación en la factura o el pago al proveedor identificado. Una referencia repetida se ignora. |

Ambas se ejecutan con los permisos de quien origina el evento. Quien valida una recepción con permiso de almacén, sin acceso de lectura a las facturas, no genera la nota; el cruce y los pendientes consideran igualmente la recepción al consultarse.

Botones del asistente flotante:

| Pantalla | Botón | Herramienta |
|---|---|---|
| Factura de proveedor | Revisar antes de pagar | `cruzar_factura` |
| Orden de compra confirmada | Revisar su factura (si la orden tiene una sola) | `cruzar_factura` |
| Orden de compra confirmada | Pendientes del proveedor | `facturas_por_revisar` |
| Proveedor | Facturas por vencer | `facturas_por_vencer` |

Pendiente en el núcleo: el orquestador comprueba `if agente and record` en `widget_ejecutar` y, como el modelo abstracto del agente se evalúa como falso, no ejecuta los botones de ningún agente especialista. `models/puente_botones.py` atiende solo los botones de este agente mediante una solución temporal, que se puede eliminar cuando el núcleo quede corregido.

## 2. Pendiente

- Comprobar la importación con un XML real de un proveedor.
- Probar el chat con Gemini activado y con una copia de la base del negocio.
- Evaluar OCR para los comprobantes sin XML según su volumen. `preparar_factura_compra` toma cantidades y precios de la orden y la recepción; del comprobante solo se compara el total.

La detección de facturas duplicadas no requiere herramienta propia: la localización peruana de Odoo impide publicar dos facturas del mismo proveedor con el mismo número.

Pendiente en `migal_finanzas`: un pago registrado desde la orden de compra antes de publicar la factura no se aplica a esta de forma automática, y `facturas_por_vencer` muestra la deuda completa hasta la conciliación manual. `cruzar_factura` lo advierte como pago sin aplicar.

Solo lectura, borradores o propuestas. El agente **no** confirma, aprueba, paga, descuenta ni envía en masa (ver [seguridad de agentes](../../arquitectura/seguridad/seguridad-agentes.md)).

## 3. Contratos con otros agentes

| Tipo | Contrato | Con | Estado |
|---|---|---|---|
| Ofrece (consulta) | `resumen_obligaciones` | contabilidad | Implementada |
| Consume (consulta) | `consultar_recepcion` | suministro | Llamar con `self._consultar(...)` |
| Emite (evento) | `EV-040` Comprobante de compra recibido | contabilidad | Se emite |
| Emite (evento) | `EV-055` Pago a proveedor aplicado a obligación | contabilidad | Se emite |
| Escucha (evento) | `EV-027` Recepción validada | suministro | Implementada |
| Escucha (evento) | `EV-058` Inconsistencia contable detectada | contabilidad | Implementada |

## 4. Datos de prueba

5 facturas de proveedor «[PRUEBA]» con plazo de 30 días (vencida, por vencer, parcial, pagada) y las órdenes de compra relacionadas. Se cargan con `infra/odoo/cargar_datos_demo.ps1` (script `herramientas/datos_prueba_agentes.py`). Todo lo que crees para probar lleva el prefijo «[PRUEBA]».

## 5. Frases de prueba en el chat

- «facturas por vencer»
- «¿qué debemos a proveedores?»
- «revisar factura F001-00003307» (facturado más de lo recibido)
- «cruce de la factura F001-00004410» (precio distinto al pedido)
- «facturas por revisar» o «compras recibidas sin factura»
- «programa de pagos», «qué facturas pagamos primero» o «programa de pagos para 15 días»
- «preparar la factura F001-00000123 de la orden P00006 por 481.44» (el total es opcional)

## 6. Terminado significa

- Cada herramienta nueva declarada en `_herramientas()` con descripción, `input_schema` cerrado, roles y reglas RN.
- Pruebas en `tests/` que pasan: herramienta, permiso por rol y frase de chat.
- Las consultas que ofreces devuelven las mismas claves que `ejemplo_salida` del catálogo.
- Toda la batería pasa (`-u migal_agente_pagos --test-tags /migal_agente,/migal_agente_pagos`).
- PR a `main` con las cuatro secciones de CONTRIBUTING, revisado por Gabriel y aprobado por Luis.
