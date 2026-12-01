# Agente de contabilidad

- **Responsable:** César Joaquín · **Revisa el PR:** Luis · **Aprobación final:** Luis
- **Módulo:** `custom_addons/migal_agente_contabilidad` · **Modelo:** `migal.agente.contabilidad` · **Rama:** `feat/agente-contabilidad`
- **Roles que atiende:** FCO (Facturación, contabilidad y cobros), GER (Gerencia)
- **Herramienta de código sugerida:** Gratuitas: Gemini CLI con cuenta personal, GitHub Copilot (Student Pack) u OpenCode
- **Estado:** TO-BE en construcción. Lo marcado «ya funciona» está implementado y probado en la base.

Lee primero [AGENTS.md](../../AGENTS.md) y la [guía del equipo](README.md). Los contratos completos están en [INT-02](../../arquitectura/integraciones/INT-02-contratos-agentes.md).

## 1. Ya funciona (punto de partida)

| Herramienta | Qué hace | Roles |
|---|---|---|
| `pendientes_cierre` | Revisión de cierre de la compañía activa: facturas y notas de crédito de cliente y proveedor en borrador, pagos sin conciliar cuando el indicador es calculable, facturas proveedor sin orden de compra, IGV referencial del periodo y saldos por cobrar/vencido y por pagar/vencido obtenidos por consultas interagente a Cobranzas y Pagos. Clasifica la disponibilidad de cada fuente (`real`, `simulado`, `fallido`, `contrato`, `excepcional`); cuando la información no está disponible, no confiable o incompleta, no la presenta como saldo real ni la convierte en cero ficticio. Si el indicador de pagos sin conciliar no es calculable (por ejemplo, ausencia de `is_reconciled`), lo reporta como no calculable y marca el estado global en `alerta`. | FCO, GER |

## 2. Por construir (en este orden)

1. Conciliación bancaria asistida: pagos sin conciliar con su posible extracto.
2. Detectar inconsistencias (factura sin recepción, pago sin factura, montos que no cuadran) y emitir EV-058.
3. IGV del mes por tipo de comprobante (referencial; KeyFacil emite, RN-009).
4. Escuchar EV-038/040/043/055: acumular movimientos del mes.

Solo lectura, borradores o propuestas. El agente **no** confirma, aprueba, paga, descuenta ni envía en masa (ver [seguridad de agentes](../../arquitectura/seguridad/seguridad-agentes.md)).

## 3. Contratos con otros agentes

| Tipo | Contrato | Con | Estado |
|---|---|---|---|
| Consume (consulta) | `resumen_cartera` | cobranzas | Llamar con `self._consultar(...)` |
| Consume (consulta) | `resumen_obligaciones` | pagos | Llamar con `self._consultar(...)` |
| Emite (evento) | `EV-058` Inconsistencia contable detectada | cobranzas, pagos | Por implementar |
| Escucha (evento) | `EV-038` Comprobante de venta emitido | cobranzas | Método creado, lógica por hacer |
| Escucha (evento) | `EV-040` Comprobante de compra recibido | pagos | Método creado, lógica por hacer |
| Escucha (evento) | `EV-043` Pago aplicado a deuda | cobranzas | Método creado, lógica por hacer |
| Escucha (evento) | `EV-055` Pago a proveedor aplicado a obligación | pagos | Método creado, lógica por hacer |

Nota: `resumen_cartera` y `resumen_obligaciones` se consumen solo por `self._consultar(...)`. Si la respuesta es simulada, fallida, excepcional, de contrato no disponible/no autorizado, o real pero incompleta, `pendientes_cierre` no la usa como saldo real; la reporta en `datos.fuentes`, avisos y controles según corresponda. No se modifican firmas, propietarios ni consumidores de contratos en INT-02.

## 4. Datos de prueba

Todas las facturas y pagos «[PRUEBA]» de clientes y proveedores; los saldos de cobranzas y pagos llegan por consulta. Se cargan con `infra/odoo/cargar_datos_demo.ps1` (script `herramientas/datos_prueba_agentes.py`). Todo lo que crees para probar lleva el prefijo «[PRUEBA]».

## 5. Frases de prueba en el chat

- «pendientes de cierre»
- «¿cómo va la contabilidad?»

## 6. Terminado significa

- Cada herramienta nueva declarada en `_herramientas()` con descripción, `input_schema` cerrado, roles y reglas RN.
- Pruebas en `tests/test_contabilidad.py` que pasan: herramienta, permiso por rol y frase de chat. Para `pendientes_cierre`, cubrir también aislamiento por compañía, disponibilidad de fuentes interagente, indicadores no calculables, semántica de facturas sin OC e IGV referencial cuando aplique.
- La herramienta `pendientes_cierre` mantiene las claves de salida ya consumidas y puede incluir claves diagnósticas aditivas compatibles, sin cambiar la firma del contrato/herramienta.
- Toda la batería pasa (`-u migal_agente_contabilidad --test-tags /migal_agente,/migal_agente_contabilidad`).
- PR a `main` con las cuatro secciones de CONTRIBUTING, revisado por Luis y aprobado por Luis.

### Limitaciones conocidas

- **Compatibilidad de salida:** `pendientes_cierre` mantiene las claves originales. Puede incluir claves diagnósticas aditivas (por ejemplo, `company_id`, `pagos_sin_conciliar_calculable`, `fuentes`). `datos.pagos_sin_conciliar` puede ser `None` cuando el indicador no es calculable; para interpretarlo, consultar `datos.pagos_sin_conciliar_calculable`.
- **Facturas proveedor sin OC:** la semántica cuenta facturas proveedor publicadas sin ninguna línea vinculada a OC; una factura con líneas mixtas no se considera sin OC. Si el entorno no tiene `purchase` instalado o falta `purchase_line_id`, el indicador no debe interpretarse como detección fiable de ausencia de OC y puede incluir facturas proveedor publicadas por limitación del entorno.
