# Agente de cuentas por cobrar

- **Responsable:** Gabriel Martínez · **Revisa el PR:** Diego · **Aprobación final:** Luis
- **Módulo:** `custom_addons/migal_agente_cobranzas` · **Modelo:** `migal.agente.cobranzas` · **Rama:** `feat/agente-cobranzas`
- **Roles que atiende:** FCO (Facturación, contabilidad y cobros), GER (Gerencia)
- **Herramienta de código sugerida:** Google AI Pro (Gemini CLI / Jules)
- **Estado:** TO-BE en construcción. Lo marcado «ya funciona» está implementado y probado en la base.

Lee primero [AGENTS.md](../../AGENTS.md) y la [guía del equipo](README.md). Los contratos completos están en [INT-02](../../arquitectura/integraciones/INT-02-contratos-agentes.md).

## 1. Ya funciona (punto de partida)

| Herramienta | Qué hace | Roles |
|---|---|---|
| `consultar_situacion_credito` | Deuda total y vencida frente al límite de crédito (la consumen ventas y marketing). | VEN, FCO, GER |
| `resumen_cartera` | Por cobrar y vencido por tramos (la consume contabilidad). | FCO, GER |
| `lista_priorizada_cobranza` | Lista las cuentas por cobrar vencidas ordenadas por `monto vencido × días vencidos`, con filtros de límite y días mínimos. | FCO, GER |
| `borrador_recordatorio_pago` | Redacta un borrador individual de recordatorio de pago por WhatsApp para un único cliente (`requiere_revision_humana: true`, `envio_automatico: false`). | FCO, GER |
| (núcleo) estado de cuenta y compartirlo | Ya existían; pertenecen a cobranzas y siguen en `migal_agente`. | FCO, GER |

Nota: el módulo `migal_finanzas` extiende `consultar_situacion_credito` y `resumen_cartera` en `main` para incorporar órdenes de venta confirmadas sin factura interna publicada.

## 2. Por construir (en este orden)

Implementado en la rama `feat/agente-cobranzas` (pendiente de ejecución de pruebas en Odoo sobre la base actual, verificación en el chat y revisión de PR por Diego/Luis):

1. Lista priorizada de cobranza del día (`lista_priorizada_cobranza`, monto × días vencidos). — Implementada en la rama.
2. Borrador de recordatorio de pago por cliente (`borrador_recordatorio_pago`, WhatsApp con revisión humana; nunca envío masivo). — Implementada en la rama.
3. Escuchar `EV-018`: alertar si la venta supera el límite de crédito (`RN-004`). — Implementado en la rama (`_al_confirmarse_venta`).
4. Escuchar `EV-058`: registrar la observación contable (`RN-010`, `RN-014`, `CT-004`). — Implementado en la rama (`_al_detectarse_inconsistencia`).

Solo lectura, borradores o propuestas. El agente **no** confirma, aprueba, paga, descuenta ni envía en masa (ver [seguridad de agentes](../../arquitectura/seguridad/seguridad-agentes.md)).

## 3. Contratos con otros agentes

| Tipo | Contrato | Con | Estado |
|---|---|---|---|
| Ofrece (consulta) | `consultar_situacion_credito` | ventas, marketing | Implementada |
| Ofrece (consulta) | `resumen_cartera` | contabilidad | Implementada |
| Emite (evento) | `EV-038` Comprobante de venta emitido | contabilidad | Se emite |
| Emite (evento) | `EV-043` Pago aplicado a deuda | contabilidad | Se emite |
| Escucha (evento) | `EV-018` Orden de venta confirmada | ventas | Implementado (pendiente validación en Odoo) |
| Escucha (evento) | `EV-058` Inconsistencia contable detectada | contabilidad | Implementado (pendiente validación en Odoo) |

## 4. Datos de prueba

5 clientes «[PRUEBA]» con facturas en todos los tramos de antigüedad (por vencer, 0-30, 31-60, 61-90, +90). Crea los registros manualmente desde las aplicaciones correspondientes en una base de demostración. Todo lo que crees para probar lleva el prefijo «[PRUEBA]».

## 5. Frases de prueba en el chat

- «cartera»
- «situación de crédito de [PRUEBA] Constructora»
- «Lista priorizada de cobranza del día»
- «priorizar cobranza top 5 con más de 15 días»
- «Borrador de recordatorio de pago para [PRUEBA] Constructora»
- «enviar recordatorio de pago a todos los clientes» (debe bloquearse por `RN-022`)

## 6. Terminado significa

- Cada herramienta nueva declarada en `_herramientas()` con descripción, `input_schema` cerrado, roles y reglas RN.
- Pruebas en `tests/test_cobranzas.py` que pasan: herramienta, permiso por rol y frase de chat.
- Las consultas que ofreces devuelven las mismas claves que `ejemplo_salida` del catálogo.
- Toda la batería pasa (`-u migal_agente_cobranzas --test-tags /migal_agente,/migal_agente_cobranzas`).
- PR a `main` con las cuatro secciones de CONTRIBUTING, revisado por Diego y aprobado por Luis.
