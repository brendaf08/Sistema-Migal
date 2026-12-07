# Agente MIGAL · Cuentas por cobrar (`migal_agente_cobranzas`)

- **Módulo:** `custom_addons/migal_agente_cobranzas`
- **Modelo abstracto:** `migal.agente.cobranzas` (hereda de `migal.agente.especialista`)
- **Responsable:** Gabriel Martínez
- **Rama de trabajo:** `feat/agente-cobranzas`
- **Roles atendidos:** `FCO` (Facturación, contabilidad y cobros) y `GER` (Gerencia); `VEN` únicamente para consulta de situación de crédito (`consultar_situacion_credito`).

> **Principio de seguridad:** este agente es estrictamente de **solo lectura, análisis, alertas y preparación de borradores individuales**. Nunca confirma órdenes de venta, aprueba crédito, registra pagos, aplica descuentos ni realiza envíos masivos (`RN-004`, `RN-010`, `RN-014`, `RN-022`).

---

## 1. Herramientas disponibles

Todas las herramientas declaran `additionalProperties: false`, roles autorizados y reglas de negocio `RN`.

| Herramienta | Propósito | Parámetros principales | Roles | Reglas | Ejemplo de frase en el chat de Odoo |
|---|---|---|---|---|---|
| `consultar_situacion_credito` | Consulta deuda total, deuda vencida, días máximos de atraso y exceso frente al límite de crédito. | `cliente` *(obligatorio)* | `VEN`, `FCO`, `GER` | `RN-004` | `situación de crédito de [PRUEBA] Constructora Los Andes` |
| `resumen_cartera` | Resume el total por cobrar y vencido agrupado por tramos de antigüedad (`por_vencer`, `0-30`, `31-60`, `61-90`, `+90`). | Ninguno | `FCO`, `GER` | `RN-010`, `RN-014` | `cartera` |
| `lista_priorizada_cobranza` | Lista las cuentas vencidas ordenadas de mayor a menor prioridad según `monto vencido × días vencidos`, con resumen total. | `limite` *(opcional, 1..100, def. 20)*, `dias_minimos` *(opcional, 1..730, def. 1)* | `FCO`, `GER` | `RN-010`, `RN-014` | `Lista priorizada de cobranza del día` *(o `priorizar cobranza top 5 con más de 15 días`)* |
| `borrador_recordatorio_pago` | Redacta un borrador individual para WhatsApp de un **único cliente** (`requiere_revision_humana: true`, `envio_automatico: false`). | `cliente` *(obligatorio)*, `tono` *(opcional: `cordial`/`formal`/`firme`)*, `incluir_detalle` *(opcional)*, `incluir_por_vencer` *(opcional)* | `FCO`, `GER` | `RN-010`, `RN-014`, `RN-022` | `Borrador de recordatorio de pago para [PRUEBA] Constructora Los Andes` |

> Las herramientas de estado de cuenta (`generar_estado_cuenta` y `compartir_estado_cuenta`) pertenecen funcionalmente a cobranzas y continúan alojadas en el módulo núcleo `migal_agente`.

---

## 2. Eventos de negocio

### Eventos que emite (`migal.agente.cobranzas` → orquestador)

| Código | Nombre | Disparador en Odoo | Payload emitido | Consumidores |
|---|---|---|---|---|
| `EV-038` | Comprobante de venta emitido | Contabilización (`_post`) de `account.move` (`out_invoice` / `out_refund`) | `factura`, `cliente`, `monto`, `vencimiento` | `contabilidad` |
| `EV-043` | Pago aplicado a deuda | Validación (`action_post`) de `account.payment` entrante de cliente | `pago`, `cliente`, `monto` | `contabilidad` |

### Eventos que escucha (orquestador → `migal.agente.cobranzas`)

| Código | Nombre | Emisor | Método listener | Comportamiento |
|---|---|---|---|---|
| `EV-018` | Orden de venta confirmada | `ventas` | `_al_confirmarse_venta` | Evalúa `deuda_actual + monto_venta` frente a `limite_credito` (`RN-004`). Si hay exceso, registra una alerta escalada a `FCO` y `GER` en la bitácora del agente con el cálculo del exceso; si está dentro del límite, no genera falsa alerta. Nunca modifica ni cancela la orden. |
| `EV-058` | Inconsistencia contable detectada | `contabilidad` | `_al_detectarse_inconsistencia` | Extrae de forma tolerante a fallos `tipo`, `documento`, `detalle`, `cliente`, `monto`, `referencia`, `fecha` y `origen`; enriquece cliente/factura en solo lectura si existen y registra la observación escalada a `FCO` y `GER` (`RN-010`, `RN-014`, `CT-004`). Nunca ejecuta ajustes ni pagos automáticos. |

---

## 3. Pruebas automatizadas

- Toda la suite de pruebas se encuentra en [`tests/test_cobranzas.py`](tests/test_cobranzas.py).
- Todos los registros de prueba creados en los tests usan el prefijo `[PRUEBA]` y desactivan llamadas a Gemini (`migal_agente.llm_enabled = False`).

### Ejecutar pruebas (PowerShell / Docker)

```powershell
cd infra/odoo
docker compose run --rm --no-deps odoo odoo -d ferre_inversiones_migal -u migal_agente_cobranzas --test-enable --test-tags /migal_agente,/migal_agente_cobranzas --stop-after-init --http-port=8070
```

En Git Bash de Windows, antepón `MSYS_NO_PATHCONV=1` para evitar que `/migal_agente` se convierta en una ruta del sistema:

```bash
cd infra/odoo
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps odoo odoo -d ferre_inversiones_migal -u migal_agente_cobranzas \
  --test-enable --test-tags /migal_agente,/migal_agente_cobranzas --stop-after-init --http-port=8070
```
