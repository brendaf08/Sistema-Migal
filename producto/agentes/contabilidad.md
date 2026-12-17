# Agente de contabilidad

- **Responsable:** César Joaquín · **Revisa el PR:** Luis · **Aprobación final:** Luis
- **Módulo:** `custom_addons/migal_agente_contabilidad` · **Modelo:** `migal.agente.contabilidad` · **Rama del PR documental:** `feat/agente-contabilidad-doc-b4`
- **Roles que atiende:** FCO (Facturación, contabilidad y cobros), GER (Gerencia)
- **Herramienta de código sugerida:** Gratuitas: Gemini CLI con cuenta personal, GitHub Copilot (Student Pack) u OpenCode
- **Estado:** En construcción (WIP). Las 5 herramientas base están implementadas en código; la validación funcional se ejecuta en bases desechables y con auditorías de solo lectura.

Lee primero [AGENTS.md](../../AGENTS.md) y la [guía del equipo](README.md). Los contratos completos están en [INT-02](../../arquitectura/integraciones/INT-02-contratos-agentes.md).

## 1. Herramientas implementadas (estado funcional)

| Herramienta | Qué hace | Roles |
|---|---|---|
| `pendientes_cierre` | Revisión de cierre de la compañía activa: facturas y notas de crédito de cliente y proveedor en borrador, pagos sin conciliar cuando el indicador es calculable, facturas proveedor sin orden de compra, IGV referencial identificado del periodo y saldos por cobrar/vencido y por pagar/vencido obtenidos por consultas interagente a Cobranzas y Pagos. Clasifica la disponibilidad de cada fuente (`real`, `simulado`, `fallido`, `contrato`, `excepcional`); cuando la información no está disponible, no confiable o incompleta, no la presenta como saldo real ni la convierte en cero ficticio. | FCO, GER |
| `movimientos_mes` | Consulta los movimientos acumulados del periodo por eventos EV-038/EV-043 (Cobranzas) y EV-040/EV-055 (Pagos). Agrupa por origen, evento y moneda; no suma monedas distintas en un total. Devuelve el detalle en `datos.movimientos_evento` y la vista tabular en `datos.tabla`. Informa la cobertura (`disponible`, `parcial`, `no_disponible`) comparando con los documentos reales del periodo. | FCO, GER |
| `conciliacion_bancaria_asistida` | Identifica pagos sin conciliar y propone coincidencias con líneas de extractos bancarios por importe, fecha, referencia, tercero y diario. Clasifica en probable, potencial, sin candidato o información insuficiente. No concilia ni modifica registros. | FCO, GER |
| `igv_mensual` | Calcula el IGV referencial del mes por tipo de comprobante. Reconoce IGV solo por línea de impuesto (`l10n_pe_edi_tax_code = '1000'` o nombre/grupo con «IGV»); separa `otros_impuestos` y `impuestos_totales`, y marca `igv_identificado = False` cuando no puede verificarlo. KeyFacil conserva la emisión fiscal (RN-009). | FCO, GER |
| `detectar_inconsistencias` | Detecta facturas de proveedor sin recepción, pagos sin factura aplicada y montos que no cuadran contra la orden de compra. Emite EV-058 solo para hallazgos verificados; anticipos, aplicaciones parciales y casos no verificables se informan sin emitir. | FCO, GER |

### Componentes funcionales del agente

`pendientes_cierre` es la funcionalidad base de cierre (ya implementada) y se mantiene separada de los componentes siguientes.

| Componente | Herramienta(s) | Modelos / registros propios | Eventos |
|---|---|---|---|
| Eventos y movimientos | `movimientos_mes` | `migal.contabilidad.movimiento` (acumulación idempotente) | Escucha EV-038, EV-040, EV-043, EV-055 |
| Conciliación bancaria asistida | `conciliacion_bancaria_asistida` | Sin modelo propio (lectura/propuesta) | Sin emisión; no concilia |
| IGV mensual referencial | `igv_mensual` | Sin modelo propio (cálculo referencial) | Sin emisión; RN-009 |
| Detección de inconsistencias | `detectar_inconsistencias` | `migal.contabilidad.inconsistencia.emision` (registro inmutable de entrega) | Emite EV-058 solo cuando corresponde (hallazgo verificado y entrega confirmada) |

Las herramientas no modifican registros contables, facturas, pagos, asientos ni conciliaciones. La herramienta `detectar_inconsistencias` puede crear registros propios de emisión y emitir EV-058 cuando se cumplen las condiciones establecidas.

## 2. Detalle funcional por herramienta

> **Nota sobre `ok` y `estado`:** cada herramienta devuelve la bandera `ok` (resultado de la ejecución/consulta) y un `estado` funcional. Son ejes distintos: por ejemplo, `movimientos_mes` puede devolver `ok=True` con `estado="sin_resultados"` cuando no hay acumulados; `conciliacion_bancaria_asistida` y `detectar_inconsistencias` pueden devolver `ok=True` con `estado="alerta"` cuando hay pendientes/hallazgos o revisión requerida; `sin_permiso`/`error` se devuelven con `ok=False` cuando corresponde. La interpretación operativa debe usar ambos campos.

### `pendientes_cierre`
- **Parámetros:** ninguno.
- **Comportamiento:** calcula indicadores de la compañía activa (`env.company`): borradores de cliente/proveedor (`out_invoice`, `out_refund`, `in_invoice`, `in_refund` en borrador), pagos sin conciliar, facturas de proveedor sin OC, IGV referencial del periodo actual y saldos por cobrar/pagar consultados a otros agentes.
- **Fuentes interagente:** consume `resumen_cartera` (Cobranzas) y `resumen_obligaciones` (Pagos) solo por `self._consultar(...)`. Clasifica cada fuente como `real`, `simulado`, `fallido`, `contrato` o `excepcional`. Si la fuente no es confiable/disponible/completa, no la presenta como saldo real ni la convierte en cero ficticio; la reporta en `datos.fuentes`, avisos y controles.
- **Pagos sin conciliar (F2):** usa `is_reconciled` en `account.payment` cuando existe. Si el campo no está disponible, `datos.pagos_sin_conciliar` es `None`, `datos.pagos_sin_conciliar_calculable` es `False`, la tabla muestra “No calculable” y el resultado pasa a `alerta`.
- **Facturas proveedor sin OC (F3, comportamiento actual):** cuenta facturas proveedor posteadas (`in_invoice`, estado `posted`) sin ninguna línea vinculada a OC (`purchase_line_id`). Si el campo `purchase_line_id` no existe en `account.move.line` (por ejemplo, entorno sin `purchase`), el código no puede detectar vínculos a OC y cuenta las facturas proveedor posteadas sin vínculo detectable. **Limitación:** en ese escenario el indicador no debe interpretarse como comprobación fiable de ausencia de OC; requiere validación funcional con Luis antes de usarlo como criterio de cierre.
- **IGV:** usa cálculo referencial del periodo; si no es calculable o no se identifica IGV, reporta alerta/controles y no muestra un IGV en cero como si fuera real.
- **Salida/estado:** `ok` o `alerta` (cuando hay puntos por revisar, fuente no disponible/no calculable o IGV no calculable). Mantiene claves originales y agrega claves diagnósticas aditivas compatibles (`company_id`, `pagos_sin_conciliar_calculable`, `fuentes`, campos IGV/impuestos).

### `movimientos_mes`
- **Parámetros:** `periodo` (opcional, `AAAA-MM`, default mes actual) y `origen` (opcional, `cobranzas` o `pagos`).
- **Comportamiento:** consulta movimientos acumulados en `migal.contabilidad.movimiento` de la compañía activa para el periodo. Agrupa por evento/origen y por moneda; no suma monedas distintas en un mismo total.
- **Cobertura:** compara acumulados con documentos reales del periodo (`disponible`, `parcial`, `no_disponible`) de forma informativa. La cobertura parcial/no disponible no convierte el acumulado en contabilidad completa.
- **Estados:** `ok` con movimientos; `sin_resultados` cuando no hay acumulados; `error` si periodo/origen son inválidos.
- **Salida:** `datos.movimientos_evento` (detalle), `datos.resumen_origen`, `datos.resumen_eventos`, `datos.cobertura`, `datos.tabla`.

### `conciliacion_bancaria_asistida`
- **Parámetros:** `dias` (opcional, entero 1-730) y `diario` (opcional, texto, nombre/código de diario).
- **Comportamiento:** busca pagos sin conciliar y líneas de extracto bancario pendientes de la compañía activa; propone coincidencias por importe, fecha, referencia, tercero y diario. Clasifica cada propuesta como `probable`, `potencial`, `sin_candidato` o `info_insuficiente`.
- **Limitaciones:** solo propuesta asistida; no concilia ni modifica asientos/pagos/extractos. Si faltan permisos/modelos/campos necesarios (`is_reconciled`, extractos bancarios), responde `alerta` o `sin_permiso` según el caso, sin inventar coincidencias.
- **Estados:** `ok` (sin pagos pendientes), `alerta` (hay pendientes/propuestas o no calculable), `sin_permiso` o `error` por validación.

### `igv_mensual`
- **Parámetros:** `periodo` (opcional, `AAAA-MM`, default mes actual).
- **Comportamiento:** calcula IGV referencial del periodo para comprobantes posteados de la compañía activa (`out_invoice`, `out_refund`, `in_invoice`, `in_refund`), desglosado por tipo de comprobante/operación.
- **Regla IGV (RN-009):** KeyFacil conserva la emisión fiscal. El cálculo es referencial. Reconoce IGV por línea de impuesto con `l10n_pe_edi_tax_code == '1000'` o por nombre/grupo/descripción que contenga «IGV»/«impuesto general a las ventas». No usa el total de impuestos como IGV; separa `otros_impuestos` e `impuestos_totales`.
- **Limitaciones:** si faltan campos fiscales o permisos, responde `alerta`/`sin_permiso` y no presenta IGV falso en cero. Excluye borradores y cancelados del cálculo (los reporta). Si no hay tipo LATAM, agrupa por tipo contable.
- **Estados:** `ok`, `sin_resultados`, `alerta` o `sin_permiso`/`error` según validación/disponibilidad.

### `detectar_inconsistencias`
- **Parámetros:** `dias` (opcional, entero 1-365, default 30) y `emitir` (opcional, booleano, default `True`).
- **Comportamiento:** revisa la ventana de días en la compañía activa y detecta: factura de proveedor sin recepción, pago sin factura aplicada y montos que no cuadran contra OC (precio unitario de línea de factura vs línea OC, misma moneda).
- **Clasificación:** solo hallazgos verificados pueden emitir EV-058. Anticipos, aplicaciones parciales, moneda distinta u observaciones no verificables se reportan sin emitir.
- **EV-058:** cuando `emitir=True`, el hallazgo es verificado y hay al menos un receptor que confirma entrega, se emite EV-058 y se crea un registro propio en `migal.contabilidad.inconsistencia.emision`. Si `emitir=False`, no emite. Si no hay receptor o falla la emisión, no se crea el registro propio de emisión; el hallazgo queda disponible para un nuevo intento en una detección posterior y no se altera la información contable original.
- **Estados:** `ok`/`alerta` según hallazgos y chequeos calculables; `error` por validación de parámetros.
- **Efecto:** lectura contable + posible creación de registro propio de emisión EV-058 + posible emisión de evento. No modifica asientos, pagos, facturas ni conciliaciones.

## 3. Eventos y acumulación

El agente escucha EV-038, EV-040, EV-043 y EV-055 y acumula movimientos en `migal.contabilidad.movimiento`:

- La compañía, la moneda y la fecha se resuelven desde el documento real (`account.move` o `account.payment`) dentro de `env.companies`. Si el documento no existe o es ambiguo, el evento se descarta y se registra en el log; no se atribuye a la compañía activa ni a la fecha de hoy.
- El movimiento se identifica por `compañía + evento + modelo + ID` del documento de origen. Un reintento del mismo evento no duplica.
- Las notas de crédito se acumulan con signo negativo para que el total de ventas/compras sea neto.
- Los registros se crean con el usuario que publica el documento, sin `sudo()`. La creación directa por RPC está bloqueada por un centinela de contexto que solo coloca el receptor de eventos.
- El periodo contable se determina por la fecha del documento: `invoice_date` (o `date` contable si falta) para facturas/notas EV-038/040, y `date` del pago para EV-043/055. La cobertura compara con esos mismos criterios.
- EV-055 usa compatibilidad por payload para resolver el tipo real de evento cuando aplica.
- No se crean asientos contables.

### EV-058 (inconsistencia contable detectada)

- Emisor: Contabilidad (`detectar_inconsistencias`). Receptores declarados en catálogo: Cobranzas y Pagos.
- Se emite solo para hallazgos verificados y cuando `emitir=True` (default).
- Registro propio: `migal.contabilidad.inconsistencia.emision` (create-only, inmutable).
- Se crea registro solo cuando al menos un receptor acepta la entrega. Si no hay receptor o falla la emisión, no se crea el registro propio de emisión; el hallazgo queda disponible para un nuevo intento en una detección posterior y no se altera la información contable original.
- Idempotencia best-effort por clave única (`compañía + tipo + documento + modelo/ID de origen`). Evita duplicados normales.
- **Limitación at-least-once:** si la entrega ocurre pero el proceso cae antes de confirmar el registro local, un reintento posterior puede reemitir. No se garantiza exactly-once. Bajo REPEATABLE READ, un conflicto de unicidad no visible en la misma transacción no se reemite en esa transacción.

## 4. Contratos con otros agentes

| Tipo | Contrato | Con | Estado |
|---|---|---|---|
| Consume (consulta) | `resumen_cartera` | cobranzas | Implementado con `self._consultar(...)` |
| Consume (consulta) | `resumen_obligaciones` | pagos | Implementado con `self._consultar(...)` |
| Emite (evento) | `EV-058` Inconsistencia contable detectada | cobranzas, pagos | Implementado para hallazgos verificados |
| Escucha (evento) | `EV-038` Comprobante de venta emitido | cobranzas | Implementado |
| Escucha (evento) | `EV-040` Comprobante de compra recibido | pagos | Implementado |
| Escucha (evento) | `EV-043` Pago aplicado a deuda | cobranzas | Implementado |
| Escucha (evento) | `EV-055` Pago a proveedor aplicado a obligación | pagos | Implementado |

Nota: `resumen_cartera` y `resumen_obligaciones` se consumen solo por `self._consultar(...)`. Si la respuesta es simulada, fallida, excepcional, de contrato no disponible/no autorizado, o real pero incompleta, `pendientes_cierre` no la usa como saldo real; la reporta en `datos.fuentes`, avisos y controles. No se modifican firmas, propietarios ni consumidores de contratos en INT-02.

## 5. Seguridad y modelos locales

- **Modelos propios:**
  - `migal.contabilidad.movimiento`: acumulado idempotente de eventos (EV-038/040/043/055).
  - `migal.contabilidad.inconsistencia.emision`: registro inmutable de emisiones EV-058 entregadas.
- **ACL (`security/ir.model.access.csv`):** ambos modelos (`migal.contabilidad.movimiento` y `migal.contabilidad.inconsistencia.emision`) otorgan `read=1`, `create=1` y `write=0` a `account.group_account_invoice`, `sales_team.group_sale_manager`, `account.group_account_user`, `account.group_account_manager` y `base.group_system`. Solo `base.group_system` tiene `unlink=1`; el resto tiene `unlink=0`. No hay permiso ACL de escritura.
- **Reglas de compañía (`security/ir_rule.xml`):** reglas globales por `company_id in company_ids` para ambos modelos. El aislamiento es intencional y no depende del rol MIGAL; cualquier cambio de alcance/grupos debe ser validado con Luis.
- **Restricción de código (adicional a ACL):** aunque la ACL permite creación a esos grupos, `create()` y los métodos internos de registro exigen centinelas de contexto Python no serializables (`_INTERNAL_EVENT_SENTINEL` / `_INTERNAL_EMISION_SENTINEL`), por lo que la creación directa por RPC queda bloqueada; solo los flujos internos autorizados del módulo pueden crear registros. `write` está bloqueado por código. `unlink` solo está permitido para superusuario o `base.group_system`. Las operaciones se ejecutan con el usuario actual, sin `sudo()`, y quedan sujetas a ACL y reglas de compañía.

## 6. Datos de prueba

Todas las facturas y pagos «[PRUEBA]» de clientes y proveedores; los saldos de cobranzas y pagos llegan por consulta. Crea los registros manualmente desde las aplicaciones correspondientes en una base de demostración. Todo lo que se cree para probar lleva el prefijo «[PRUEBA]».

## 7. Pruebas

Pruebas del módulo (`custom_addons/migal_agente_contabilidad/tests/`):
- `tests/test_contabilidad.py`
- `tests/test_bloque1_eventos.py`
- `tests/test_bloque2_conciliacion.py`
- `tests/test_bloque3_igv.py`
- `tests/test_bloque4_inconsistencias.py`

Cobertura implementada (a nivel de código): registro/permisos/chat/reconocimiento, pendientes de cierre (aislamiento por compañía, fuentes interagente, F2/F3, IGV), acumulación idempotente de eventos, conciliación asistida, IGV mensual referencial e inconsistencias/EV-058.

Evidencia verificable:
- **2026-12-03 (DB desechable `test_prc1_contabilidad_complemento`):** `--test-tags /migal_agente,/migal_agente_contabilidad` reportó **56 post-tests ejecutados, 0 failed, 0 errors** (logs en evidencia local). El runner también mostró `migal_agente_contabilidad: 66 tests 31.38s 22810 queries`; esa cifra **no está reconciliada** con los 56 post-tests y **no debe interpretarse como 66 pruebas ejecutadas y aprobadas**. La discrepancia 56/66 permanece no reconciliada.
- **2026-12-04 (regresión WIP, DB desechable `test_prc1_contabilidad`, log `15_regresion_wip_20261204_104754.log`):** 167 post-tests, 154.13s, 32800 queries. `migal_agente_contabilidad`: 70 tests, 31.59s, 21424 queries, **sin fallos/errores propios observados**. `migal_agente`: 129 tests, 82.82s, 10835 queries. Resultado global: **5 failed, 3 error(s)**, todos en `migal_agente` (core). Esta regresión global **no se presenta como aprobada**.
- **2026-12-04 (auditoría manual read-only, DB `ferre_inversiones_migal`, autorizada):** se localizaron 5 ejecuciones de chat (logs 56-60) para las 5 herramientas, todas con herramienta correcta y `ok=true` en la traza. Se encontraron 0 emisiones EV-058 en esa auditoría. La ejecución de `conciliacion_bancaria_asistida` (log 58) mostró dos invocaciones reales en el mismo turno por fallback del núcleo LLM tras `LLMUnavailable`, con una sola respuesta visible; es incidencia del núcleo, no del módulo Contabilidad.

## 8. Frases de prueba

- «pendientes de cierre»
- «¿cómo va la contabilidad?»
- «movimientos del mes»
- «pagos pendientes de conciliación»
- «IGV del mes»
- «detectar inconsistencias»

## 9. Terminado significa

- Cada herramienta declarada en `_herramientas()` con descripción, `input_schema` cerrado, roles y reglas RN.
- Herramientas base implementadas o justificadas como pendientes (sin presentar como pendientes las ya implementadas).
- Pruebas propias y del núcleo ejecutadas según evidencia disponible; no declarar pruebas no ejecutadas.
- `pendientes_cierre` mantiene las claves de salida ya consumidas y puede incluir claves diagnósticas aditivas compatibles, sin cambiar la firma del contrato/herramienta.
- La consulta que ofrece devuelve las claves de `ejemplo_salida`; ya no aparece «simulada».
- Ficha actualizada con lo que quedó y lo que falta.
- PR a `main` con las cuatro secciones de CONTRIBUTING, revisado por Luis y aprobado por Luis.

### Limitaciones conocidas

- **Compatibilidad de salida:** `pendientes_cierre` mantiene las claves originales. Puede incluir claves diagnósticas aditivas (por ejemplo, `company_id`, `pagos_sin_conciliar_calculable`, `fuentes`, `igv_identificado`, `impuestos_totales_*`, `otros_impuestos_*`). `datos.pagos_sin_conciliar` puede ser `None` cuando el indicador no es calculable; para interpretarlo, consultar `datos.pagos_sin_conciliar_calculable`.
- **Facturas proveedor sin OC (F3):** la semántica cuenta facturas proveedor publicadas (`in_invoice`, posted) sin ninguna línea vinculada a OC; una factura con líneas mixtas no se considera sin OC. Si falta `purchase_line_id` (por ejemplo, `purchase` no instalado), el código no puede verificar el vínculo a OC y cuenta facturas proveedor posteadas sin vínculo detectable. Este comportamiento actual **no** equivale a marcar el indicador como “no calculable” y no debe interpretarse como comprobación fiable de ausencia de OC; requiere validación funcional con Luis.
- **`movimientos_mes`:** el detalle se entrega en `datos.movimientos_evento` (no en `datos.movimientos`) para evitar colisión con el renderer genérico del núcleo; la vista tabular sigue en `datos.tabla`.
- **IGV identificado:** el cálculo no usa el total de impuestos como IGV. Reconoce IGV por línea de impuesto con `l10n_pe_edi_tax_code == '1000'` o por nombre/grupo/descripción que contenga «IGV»/«impuesto general a las ventas». Si el entorno no permite identificar el IGV, el comprobante se marca como no identificado y los importes se reportan en `impuestos_totales_*` y `otros_impuestos_*`. La configuración fiscal real de MIGAL/KeyFacil no se declara validada por esta implementación.
- **Eventos:** el contrato INT-02 no incluye compañía ni ID de evento. La compañía se resuelve contra el documento y, si hay más de un documento coincidente en las compañías accesibles, el evento se rechaza. Un mismo registro re-publicado se considera el mismo evento y no se acumula dos veces.
- **Cobertura de `movimientos_mes`:** los eventos se acumulan solo desde que el módulo está instalado; la cobertura compara con los documentos reales del periodo, pero el acumulado no sustituye a la contabilidad.
- **Inconsistencias/EV-058:** se emite EV-058 solo si el hallazgo es verificable y al menos un agente receptor confirma la entrega. El registro de emisión es create-only e inmutable (`estado=entregado`); no hay estados mutables ni write. Si no hay receptor o falla la emisión, no se crea el registro propio de emisión; el hallazgo queda disponible para un nuevo intento en una detección posterior y no se altera la información contable original. Ante caída después de entrega y antes de confirmar el registro puede haber reintento at-least-once. Los anticipos y aplicaciones parciales quedan como observaciones. La detección de recepción requiere `purchase` y `purchase_stock`; la de montos compara precio unitario de la línea de factura contra la línea de la orden, en la misma moneda.
- **Reglas de compañía (validación pendiente de Luis):** `ir_rule.xml` define reglas globales por `company_id in company_ids` para los modelos propios del módulo. El aislamiento es intencional y no depende del rol MIGAL; cualquier cambio de alcance/grupos debe ser validado con Luis.
- **Validación de `dias`:** `dias` está declarado como `integer` con rango 1 a 365 en contratos donde aplica. El validador actual del núcleo aplica `int(value)` y, por tanto, `2.5` se normaliza a `2`. Este es el comportamiento efectivo actual del contrato; no implica una decisión de endurecer la validación de decimales. Cualquier cambio corresponde a revisión del contrato del núcleo por Luis, fuera del alcance de este BUILD.
- **Fallback LLM del núcleo (incidencia externa):** en la auditoría manual 2026-12-04, el log 58 (`conciliacion_bancaria_asistida`) registró dos invocaciones reales por fallback del núcleo LLM (`LLMUnavailable` tras ejecución de herramienta), con una sola respuesta visible. No corresponde al módulo Contabilidad; requiere corrección en núcleo.
- **Cobertura complementaria (DB desechable `test_prc1_contabilidad_complemento`, 2026-12-03):** con `purchase`/`purchase_stock` y `l10n_pe` instalados se ejecutaron y aprobaron los casos previamente omitidos por entorno: `test_factura_sin_recepcion_emite_una_vez`, `test_monto_distinto_de_la_orden_se_detecta_y_no_se_modifica` y `test_emitir_desactivado_y_sin_receptores_no_registra` (este último ajustado en fixture para usar un hallazgo `pago_sin_factura`, independiente de `purchase`). Se aprobó `test_igv_identificado_por_codigo_fiscal_1000_si_existe` con `l10n_pe_edi_tax_code` disponible. `test_separacion_periodos_entre_companias` pasó en la DB complementaria; posteriormente se corrigió la calidad del fixture para evitar que errores inesperados de `_load` quedaran ocultos como skip (prerrequisito verificable: plan contable ausente; con prerrequisito presente, un fallo de `_load` debe fallar el test).
- **Validación suite completa (complemento):** en esa DB desechable, `--test-tags /migal_agente,/migal_agente_contabilidad` reportó **56 post-tests ejecutados, 0 failed, 0 errors** (logs en evidencia local). El runner también mostró la estadística de módulo `migal_agente_contabilidad: 66 tests 31.38s 22810 queries`; esa cifra **no está reconciliada** con los 56 post-tests y **no debe interpretarse como 66 pruebas ejecutadas y aprobadas**. La discrepancia 56/66 permanece documentada como no reconciliada.
- **Cobertura pendiente/omitida (original):** en entornos sin `purchase`/`purchase_stock`/`l10n_pe_edi_tax_code` pueden seguir apareciendo skips; los resultados del párrafo anterior corresponden únicamente a la DB desechable indicada.
