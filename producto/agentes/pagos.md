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

Nota: el módulo `migal_finanzas` redefine `facturas_por_vencer` y `resumen_obligaciones` para incluir las órdenes de compra confirmadas sin factura publicada. La conducta vigente de ambas herramientas se modifica en ese módulo.

MIGAL registra en Odoo las facturas de sus proveedores; la factura es el documento de control de este agente.

Botones del asistente flotante:

| Pantalla | Botón | Herramienta |
|---|---|---|
| Factura de proveedor | Revisar antes de pagar | `cruzar_factura` |
| Orden de compra confirmada | Revisar su factura (si la orden tiene una sola) | `cruzar_factura` |
| Orden de compra confirmada | Pendientes del proveedor | `facturas_por_revisar` |
| Proveedor | Facturas por vencer | `facturas_por_vencer` |

Pendiente en el núcleo: el orquestador comprueba `if agente and record` en `widget_ejecutar` y, como el modelo abstracto del agente se evalúa como falso, no ejecuta los botones de ningún agente especialista. `models/puente_botones.py` atiende solo los botones de este agente mediante una solución temporal, que se puede eliminar cuando el núcleo quede corregido.

## 2. Por construir (en este orden)

1. Registro de facturas: probar la importación del XML electrónico del proveedor; usar OCR solo si no resulta suficiente.
2. Escuchar EV-027 (preparar el cruce cuando llegue la factura) y EV-058 (registrar la observación contable).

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
| Escucha (evento) | `EV-027` Recepción validada | suministro | Método creado, lógica por hacer |
| Escucha (evento) | `EV-058` Inconsistencia contable detectada | contabilidad | Método creado, lógica por hacer |

## 4. Datos de prueba

5 facturas de proveedor «[PRUEBA]» con plazo de 30 días (vencida, por vencer, parcial, pagada) y las órdenes de compra relacionadas. Se cargan con `infra/odoo/cargar_datos_demo.ps1` (script `herramientas/datos_prueba_agentes.py`). Todo lo que crees para probar lleva el prefijo «[PRUEBA]».

## 5. Frases de prueba en el chat

- «facturas por vencer»
- «¿qué debemos a proveedores?»
- «revisar factura F001-00003307» (facturado más de lo recibido)
- «cruce de la factura F001-00004410» (precio distinto al pedido)
- «facturas por revisar» o «compras recibidas sin factura»
- «programa de pagos», «qué facturas pagamos primero» o «programa de pagos para 15 días»

## 6. Terminado significa

- Cada herramienta nueva declarada en `_herramientas()` con descripción, `input_schema` cerrado, roles y reglas RN.
- Pruebas en `tests/` que pasan: herramienta, permiso por rol y frase de chat.
- Las consultas que ofreces devuelven las mismas claves que `ejemplo_salida` del catálogo.
- Toda la batería pasa (`-u migal_agente_pagos --test-tags /migal_agente,/migal_agente_pagos`).
- PR a `main` con las cuatro secciones de CONTRIBUTING, revisado por Gabriel y aprobado por Luis.
