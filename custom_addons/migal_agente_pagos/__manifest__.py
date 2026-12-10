{
    "name": "Agente MIGAL · Cuentas por pagar",
    "version": "19.0.1.8.0",
    "category": "Accounting",
    "summary": "Agente de cuentas por pagar: facturas de proveedor, cruce con la recepción y programación de pagos",
    "description": """
Agente de cuentas por pagar (responsable: Diego Pinedo)
=======================================================

* Herramientas iniciales: facturas_por_vencer y resumen_obligaciones (la usa contabilidad).
* cruzar_factura: compara la factura con la orden de compra y la recepción (consulta consultar_recepcion
  a suministro) y avisa de pagos o notas de crédito sin aplicar.
* facturas_por_revisar: lista las facturas abiertas con diferencias o pagos sin aplicar y las compras
  recibidas sin factura registrada.
* proponer_programa_pagos: sugiere el orden de pago por vencimiento, sin las facturas observadas y con los
  gastos sin orden de compra aparte.
* Botones del asistente en la factura de proveedor y en la orden de compra.
* Importación de la factura electrónica del proveedor: reconoce el RUC, completa el número del comprobante
  y el cruce compara la factura registrada con el XML.
* preparar_factura_compra: crea en borrador la factura de un comprobante sin XML desde su orden de compra.
* Total del comprobante: si se anota en la factura, el cruce avisa cuando no coincide.
* No aprueba ni ejecuta pagos (RN-014).
* Emite EV-040 (comprobante de compra recibido) y EV-055 (pago a proveedor aplicado). Escucha EV-027 y EV-058 y anota
  el resultado en la factura o el pago.

Ficha: producto/agentes/pagos.md · Contratos: arquitectura/integraciones/INT-02-contratos-agentes.md
""",
    "author": "Grupo 1 GE703 - ERP MIGAL",
    "website": "https://github.com/brendaf08/ERP-Migal",
    "license": "LGPL-3",
    "depends": ["migal_agente", "purchase", "account", "account_edi_ubl_cii"],
    "data": ["views/account_move_views.xml"],
    "assets": {"web.assets_backend": ["migal_agente_pagos/static/src/total_comprobante.scss"]},
    "installable": True,
    "application": False,
}
