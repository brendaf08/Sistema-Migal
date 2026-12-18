# Guía rápida para grabar el caso GE703

## Punto de partida

En la base local, comenzar por la cotización **S01289**. El caso de negocio usa S00573 como ejemplo de secuencia, pero se debe mostrar el número que Odoo genere.

La carga sintética contiene la cotización de Constructora Horizonte con 50 bolsas de cemento, 60 fierros de 1/2 pulgada y 20 tubos PVC. El stock inicial es 80, 20 y 35 unidades, respectivamente. Incluye las tarifas de fierro de S/ 34.50 a un día y S/ 35.80 a dos días. El faltante esperado es de 40 fierros.

Todos esos registros llevan la marca `[PRUEBA]`. El cargador deja abierta la cotización y no crea una SOV, compra, recepción ni despacho. Esas operaciones se generan durante el recorrido para que las personas revisen y decidan.

## Recorrido en seis turnos

| Tiempo y persona | Acciones en Odoo | Valor para el negocio |
|---|---|---|
| **0:00–0:55 · Luis Núñez** | Abre `S01289` y pulsa **Agente MIGAL**. Explica que el orquestador dirige consultas, aplica permisos y distribuye eventos. | Coordina Ventas y Suministro sin tomar decisiones comerciales. |
| **0:55–1:45 · Brenda Mirano** | Consulta la cobertura desde **Agente MIGAL**. Muestra el faltante de 40 fierros. Pulsa **Crear solicitud de orden de venta**, elige despacho y luego **Solicitar validación**. | Ventas conoce la cobertura y deriva la SOV para revisión de Abastecimiento y Transporte, sin reservar stock. |
| **1:45–2:35 · Alejandro Flores** | Consulta a Suministro el diagnóstico y las tarifas. En **Preparar borrador de compra**, pulsa **Calcular propuesta**, revisa compras, traslados y llegadas, selecciona la tarifa y marca que revisó los documentos abiertos. Pulsa **Guardar borrador**. Gerencia revisa y confirma la OC. | El agente compara y prepara. CMP guarda el borrador y GER decide si compromete la compra. |
| **2:35–3:20 · Gabriel Martínez** | Tras las revisiones y confirmaciones humanas, abre la salida de la venta. Consulta el riesgo con **Agente MIGAL**. Almacén revisa y valida la primera salida, prevista por 50 cementos, 20 fierros y 20 PVC. | Se entrega lo disponible y Odoo conserva el saldo de 40 fierros. ACT-01 es una referencia de flota simulada. |
| **3:20–4:05 · Diego Pinedo** | En la recepción de compra, Almacén verifica las 40 varillas recibidas y pulsa **Validar**. Luego revisa el backorder, prepara la segunda salida por 40 fierros y valida. Registra conformidad de obra si la acción está disponible. | EV-027 avisa de la recepción validada. El evento no libera el backorder por sí solo. ACT-06 es una referencia simulada. |
| **4:05–5:00 · César Joaquín** | Muestra la OC recibida, las dos salidas, el saldo cero y la bitácora de consultas y eventos si está disponible. | Cierra con trazabilidad y decisiones humanas. La factura fiscal se emite en KeyFacil, fuera de Odoo. |

## Coordinación entre agentes

Ventas consulta a Suministro mediante el orquestador y recibe el análisis de stock. Tras confirmar la venta, Ventas emite EV-018 para que el orquestador lo distribuya. Tras validar la recepción, Suministro emite EV-027. Ningún agente confirma compras, ventas o despachos por cuenta propia.

La flota ACT-01, ACT-02 y ACT-06 se presenta como **[SIM]**. Si la consulta logística no propone el reparto esperado, muestren las cantidades disponibles en el picking y expliquen el límite, sin atribuir al agente una asignación que no realizó.

## Reproducción para otra máquina

El código del cargador está en `custom_addons/migal_demo_integrado/`. En Odoo, un usuario del grupo **Preparador del escenario GE703** abre **Preparar caso GE703** y pulsa **Preparar escenario**. Al traer esta rama, cada equipo debe cargar sus propios datos `[PRUEBA]` en su Odoo. El cargador crea o reutiliza productos, contactos, tarifas, existencias y una cotización abierta.

La base activa de Docker no está incluida en Git. No subir `.env`, respaldos de base de datos, volúmenes ni contraseñas. Para el recorrido de esta máquina, empezar en `S01289` e ignorar borradores viejos que no correspondan al caso, como `P00042`.

Odoo muestra actualmente la cotización con impuesto exonerado al 0 %. No presentar un desglose de impuestos como validado. La guía de negocio también pide verificar impuestos antes de rotular un importe como total final.
