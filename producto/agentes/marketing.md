# Agente de marketing

- **Responsable:** Brenda Mirano · **Revisión:** Alejandro · **Aprobación final:** Luis
- **Módulo:** `custom_addons/migal_agente_marketing` · **Modelo:** `migal.agente.marketing`
- **Roles:** VEN y GER. Fuentes accesibles del usuario y compañía activa; sin privilegios elevados para leer datos comerciales.

## Enfoque para la ferretería

Priorizar relaciones con maestros de obra y recuperar oportunidades con fundamento. No se instala una aplicación adicional de campañas ni se añaden paneles permanentes a Ventas. El agente prepara análisis y contactos individuales; cada contacto, aprobación y entrega se registra por acción humana.

| Herramienta | Para qué sirve |
|---|---|
| `aporte_maestros` | Clientes únicos, nuevos en el periodo, operaciones e importe comercial atribuido explícitamente al maestro. |
| `seguimiento_maestros` | Maestros asociados a casos sin cierre y próxima actividad registrada. |
| `preparar_seguimiento_maestro` | Mensaje individual sobre sus obras y coordinaciones, sin revelar compras o deudas de otros clientes. |
| `proponer_beneficio_maestro` | Evalúa criterios de una política vigente de Gerencia y prepara una propuesta elegible. |
| `analizar_no_cierre` | Agrupa motivos reales de Ventas y distingue vencimiento, rechazo y motivos desconocidos. |
| `clientes_inactivos` | Última compra identificada accesible; consulta solo la bandera de exclusión a Cobranzas. Un fallo no se interpreta como autorización. |
| `productos_para_promocion` | Consulta real de baja rotación a Suministro. |
| `preparar_promocion_dirigida` | Contacto individual sobre un producto de baja rotación con afinidad de categoría demostrable; requiere Gerencia y no ofrece descuento automático. |

## Cómo empezar

1. Clasificar maestros con el marcador existente **Maestro de obra**.
2. Atribuir cada operación con **Maestro / referido por** en la cotización. POS permite registrar la referencia en la ficha administrativa de un ticket con cliente identificado; no se añadió un selector al terminal de caja.
3. Abrir el agente en la ficha del maestro: consultar su aporte o preparar contacto. Los análisis generales también se consultan por chat.
4. Para beneficios, Gerencia abre **Definir beneficios para maestros** desde el agente. Define el beneficio concreto, vigencia, periodo de evaluación y mínimo de clientes y/o importe. Cero en un mínimo significa que ese criterio no exige un mínimo; al menos uno debe ser positivo. Se deben cumplir ambos mínimos definidos.
5. Activar la política revisada. El agente no crea políticas ni inventa porcentajes, comisiones o regalos.
6. Preparar propuesta → revisar mensaje → solicitar revisión → Gerencia aprueba → contacto/actividad → Gerencia registra la entrega con constancia. Aprobar no equivale a entregar ni cambia precios, pagos o existencias.

Una política activada conserva sus condiciones: se retira y crea otra para cambiarlas. **Días mínimos para repetir = 0** significa una entrega por maestro bajo esa política. Las entregas anteriores se comprueban antes de aprobar y antes de registrar otra entrega.

## Definiciones y límites de los datos

- Cliente único: contacto comercial con importe neto atribuido positivo en el periodo.
- Nuevo en el periodo: su primera compra positiva accesible en la compañía cae dentro del periodo. No significa necesariamente «captado por este maestro».
- Importe comercial: órdenes confirmadas más POS neto identificado, descontando devoluciones POS y evitando contar dos veces una orden cobrada desde POS. Se convierte a moneda de la compañía con la fecha de la operación.
- No equivale a cobrado, utilidad o balance contable. Las devoluciones fuera de POS requieren revisar la operación de origen.
- El maestro de una devolución POS se toma del origen, para evitar perder su atribución.
- Las ventas anónimas, contactos relacionados sin referencia y revisiones sustituidas no se atribuyen arbitrariamente.
- Si el usuario no puede leer POS, el análisis se identifica como parcial. No se aprueban beneficios con una comprobación incompleta. Se requiere Gerencia con acceso a todas las fuentes pertinentes.
- Las promociones usan stock físico de baja rotación; no prometen disponibilidad libre ni fechas de entrega. La propuesta no cambia tarifas ni descuentos.

## Odoo + IA y contratos

Las herramientas se registran automáticamente para el modelo ya configurado en el orquestador. La IA interpreta instrucciones y explica los resultados; los criterios y cifras se calculan con datos de Odoo. Los textos iniciales son editables y funcionan también sin IA. Las pruebas desactivan llamadas al proveedor.

Consume mediante `_consultar`: `consultar_cotizaciones_perdidas` (Ventas), `consultar_baja_rotacion` (Suministro) y `consultar_situacion_credito` (Cobranzas: solo cliente/bandera de exclusión). No se agregaron contratos ni se modificó otro agente.

EV-057 se emite únicamente después de que Gerencia aprueba manualmente una propuesta de beneficio o promoción; nunca al generarse el borrador. No hay envíos automáticos o masivos.

Frases sin IA:

- «aporte de maestros»
- «aporte del maestro Emilio»
- «seguimiento de maestros»
- «prepara seguimiento al maestro Emilio»
- «beneficio para maestro Emilio»
- «analiza motivos de no cierre»
- «clientes inactivos»
- «promoción dirigida a Brenda con producto CODIGO-EXACTO»

## Validación

`tests/test_marketing.py` y `tests/test_comercial.py` cubren registro, consultas reales, permisos, aporte explícito, devolución POS, seguimiento, política obligatoria, aprobación/entrega humana, repetición de beneficios, promociones y reconocimiento de chat. Ejecutar junto con el núcleo en una base aislada, sin IA.

No se cargan beneficios inventados ni se atribuyen retroactivamente las ventas antiguas. La calidad del seguimiento depende del registro de maestro, motivo y resultado del contacto. La publicación y revisión del PR quedan para el flujo del equipo.

Validación local del 10/12/2026: núcleo + ambos módulos, **157 pruebas, 0 fallos y 0 errores**, en `migal_usabilidad_20261207`, con el proveedor de IA desactivado durante las pruebas.

Corrección del 11/12/2026: el módulo atiende directamente su prefijo de botones porque el despachador del núcleo evalúa un agente abstracto como un conjunto vacío. Conserva los contratos, roles, lectura del registro y bitácora. Las pruebas llaman al punto público `widget_ejecutar`, incluidos permisos y contexto desactualizado. Núcleo y ambos agentes: **159 pruebas, 0 fallos y 0 errores**, con IA desactivada en base aislada. Este puente local puede retirarse cuando el núcleo corrija su comprobación.

Presentación compartida con Ventas: una respuesta por resultado, tablas compactas con cinco filas y resto desplegable, fechas legibles y propuestas con mensaje editable mediante su enlace de revisión. Las cifras y advertencias originales se conservan; no se repite la enumeración de la IA sobre los mismos datos.

Validación de presentación comercial y vigencia del 11/12/2026: **176 pruebas, 0 fallos y 0 errores** (núcleo + Ventas + Marketing), sin llamadas externas de IA. Se verifican enrutamiento con IA habilitada, permisos, límites temporales, ausencia de duplicados, detalles desplegables sanitizados y revisión humana de propuestas.
