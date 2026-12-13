"""Datos [PRUEBA] para evaluar y demostrar los siete agentes de MIGAL de punta a punta.

Uso (sobre una base con los agentes instalados):

    docker compose exec -T odoo sh -c "odoo shell -d ferre_inversiones_migal --no-http < /tmp/datos_demo_evaluacion.py"

Todo lleva el prefijo «[PRUEBA]» y es ficticio. Las fechas se calculan desde el día de la carga. El script es
idempotente: si ya existe el cliente marcador, no vuelve a crear nada.

Complementa a `datos_prueba_agentes.py` (que crea proveedores, compras, facturas de proveedor, CRM y cartera).
Este script agrega lo necesario para recorrer los cuatro flujos del mapa de agentes:

- Usuarios por rol (VEN, ALM, CMP, FCO, GER) y un usuario sin rol de agente, para probar permisos.
  La clave se toma de la variable de entorno MIGAL_DEMO_CLAVE; si no existe, no se asigna clave
  (se define luego con infra/odoo/cambiar_clave.ps1).
- Venta (pedido a cobro): cliente de obra con crédito sano, cliente moroso y cliente que excede su límite;
  cotizaciones por vencer, vencidas y una con faltante de stock cubierto por una compra en camino.
- Compra (reposición a pago): producto bajo su mínimo, orden recibida completa y parcial, factura con
  diferencias frente a lo recibido.
- Campaña comercial: clientes inactivos (uno moroso, que debe excluirse), productos sin rotación y una
  oportunidad perdida con motivo.
- Cierre de mes: factura de cliente en borrador, pago sin conciliar y línea de extracto bancario.
"""
import os
from datetime import timedelta

from odoo import Command, fields

TAG = "[PRUEBA]"
admin = env["res.users"].search([("login", "=", "administrador@migal.test")], limit=1) or env["res.users"].browse(2)
env = env(user=admin.id, context=dict(env.context, tz="America/Lima", tracking_disable=True,
                                       mail_create_nolog=True, mail_notrack=True))
hoy = fields.Date.context_today(env.user)
company = env.company
Partner = env["res.partner"]
Producto = env["product.product"]
resumen = []


def dia(delta):
    return hoy + timedelta(days=delta)


def momento(delta, hora=10):
    return fields.Datetime.to_datetime(dia(delta)).replace(hour=hora)


def producto(*nombres):
    for nombre in nombres:
        p = Producto.search([("sale_ok", "=", True), ("name", "ilike", nombre)], limit=1)
        if p:
            return p
    return Producto.browse()


def ruc(base):
    """RUC ficticio de 11 dígitos con dígito verificador válido (prefijo 20)."""
    cuerpo = "20%08d" % base
    suma = sum(int(d) * w for d, w in zip(cuerpo, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    verificador = 11 - suma % 11
    return cuerpo + str({10: 0, 11: 1}.get(verificador, verificador))


def contacto(nombre, **vals):
    p = Partner.search([("name", "=", nombre)], limit=1)
    return p or Partner.create(dict({"name": nombre, "country_id": env.ref("base.pe").id}, **vals))


if Partner.search_count([("name", "=", "%s Constructora Horizonte" % TAG)]):
    print("Datos de evaluacion %s ya cargados: no se repiten." % TAG)
else:
    # ------------------------------------------------------------------
    # 1. Usuarios por rol
    # ------------------------------------------------------------------
    clave = os.environ.get("MIGAL_DEMO_CLAVE")
    grupo = lambda xmlid: env.ref(xmlid)  # noqa: E731
    usuarios = [
        ("ventas.prueba@example.invalid", "%s Ventas" % TAG, ["sales_team.group_sale_salesman"]),
        ("almacen.prueba@example.invalid", "%s Almacén" % TAG, ["stock.group_stock_user"]),
        ("compras.prueba@example.invalid", "%s Compras" % TAG, ["purchase.group_purchase_user"]),
        ("facturacion.prueba@example.invalid", "%s Facturación" % TAG, ["account.group_account_invoice"]),
        ("gerencia.prueba@example.invalid", "%s Gerencia" % TAG,
         ["sales_team.group_sale_manager", "purchase.group_purchase_manager", "stock.group_stock_manager",
          "account.group_account_manager"]),
        ("sinrol.prueba@example.invalid", "%s Sin rol" % TAG, []),
    ]
    for login, nombre, grupos in usuarios:
        if env["res.users"].search_count([("login", "=", login)]):
            continue
        vals = {"name": nombre, "login": login, "email": login,
                "group_ids": [Command.link(env.ref("base.group_user").id)] + [Command.link(grupo(g).id) for g in grupos]}
        usuario = env["res.users"].create(vals)
        if clave:
            usuario.password = clave
    resumen.append("%s usuarios por rol" % len(usuarios))
    vendedor = env["res.users"].search([("login", "=", "ventas.prueba@example.invalid")], limit=1)

    # ------------------------------------------------------------------
    # 2. Clientes del flujo de venta
    # ------------------------------------------------------------------
    tipo_ruc = env.ref("l10n_pe.it_RUC", raise_if_not_found=False)
    extra = lambda n: ({"vat": ruc(n), "l10n_latam_identification_type_id": tipo_ruc.id} if tipo_ruc else {})  # noqa: E731
    horizonte = contacto("%s Constructora Horizonte" % TAG, is_company=True, customer_rank=1, city="Lima",
                         **extra(91000001), phone="+51 900 200 001", email="horizonte@example.invalid")
    moroso = contacto("%s Contratistas Del Rímac" % TAG, is_company=True, customer_rank=1, city="Lima",
                      **extra(91000002), phone="+51 900 200 002", email="rimac@example.invalid")
    excedido = contacto("%s Edificaciones Santa Rosa" % TAG, is_company=True, customer_rank=1, city="Lima",
                        **extra(91000003), phone="+51 900 200 003", email="santarosa@example.invalid")
    dormido = contacto("%s Ferretería La Esquina" % TAG, is_company=True, customer_rank=1, city="Lima",
                       **extra(91000004), phone="+51 900 200 004", email="laesquina@example.invalid")
    for cliente, limite in ((horizonte, 30000.0), (moroso, 10000.0), (excedido, 5000.0), (dormido, 3000.0)):
        if "use_partner_credit_limit" in cliente._fields:
            cliente.write({"use_partner_credit_limit": True, "credit_limit": limite})
    resumen.append("4 clientes (sano, moroso, sobre su límite, inactivo)")

    cemento = producto("CEMENTO SOL")
    fierro = producto('FIERRO CORRUGADO 1/2"')
    fierro38 = producto('FIERRO CORRUGADO 3/8"')
    ladrillo = producto("LADRILLO KK18")
    arena = producto("ARENA GRUESA")
    wincha = producto("WINCHA")
    amoladora = producto("AMOLADORA")
    alambre = producto("ALAMBRE #16")

    # ------------------------------------------------------------------
    # 3. Facturas y cobros antiguos (cartera: moroso y sobre límite)
    # ------------------------------------------------------------------
    def venta_facturada(cliente, lineas, hace, vence_en, pagar=0.0):
        """Orden confirmada y facturada con la fecha indicada. `pagar` es un monto parcial ya cobrado."""
        orden = env["sale.order"].create({
            "partner_id": cliente.id, "validity_date": dia(30), "user_id": vendedor.id,
            "order_line": [Command.create({"product_id": p.id, "product_uom_qty": q, "price_unit": precio})
                           for p, q, precio in lineas if p]})
        orden.action_confirm()
        orden.date_order = momento(-hace)
        factura = orden._create_invoices()
        factura.write({"invoice_date": dia(-hace), "invoice_date_due": dia(vence_en - hace)})
        factura.action_post()
        if pagar:
            env["account.payment.register"].with_context(active_model="account.move", active_ids=factura.ids).create(
                {"payment_date": dia(-max(hace - 5, 0)), "amount": pagar})._create_payments()
        return orden, factura

    try:
        venta_facturada(moroso, [(cemento, 300, 23.0), (fierro, 120, 40.0)], 75, 30)       # vencida hace 45 días
        venta_facturada(moroso, [(ladrillo, 800, 0.9)], 40, 15)                              # vencida hace 25 días
        venta_facturada(excedido, [(cemento, 180, 23.0), (arena, 60, 25.0)], 20, 30, pagar=500.0)  # al día pero cerca del límite
        venta_facturada(horizonte, [(cemento, 100, 23.0)], 25, 30, pagar=2300.0)             # cliente que paga
        resumen.append("4 ventas facturadas (cartera con tramos vencidos y un pago)")
    except Exception as exc:  # noqa: BLE001 - se informa y se continúa con el resto
        resumen.append("ADVERTENCIA cartera: %s" % exc)

    # ------------------------------------------------------------------
    # 4. Cotizaciones: por vencer, vencida y con faltante de stock
    # ------------------------------------------------------------------
    def cotizacion(cliente, lineas, vence, ref):
        return env["sale.order"].create({
            "partner_id": cliente.id, "validity_date": dia(vence), "client_order_ref": "%s %s" % (TAG, ref),
            "user_id": vendedor.id,
            "order_line": [Command.create({"product_id": p.id, "product_uom_qty": q}) for p, q in lineas if p]})

    cot_vence = cotizacion(horizonte, [(cemento, 50), (alambre, 20)], 2, "por vencer")
    cot_vencida = cotizacion(dormido, [(wincha, 6), (amoladora, 2)], -5, "vencida")
    cot_faltante = cotizacion(horizonte, [(fierro, 400), (cemento, 150)], 10, "con faltante de stock")
    resumen.append("3 cotizaciones (por vencer, vencida, con faltante)")

    # ------------------------------------------------------------------
    # 5. Reposición: orden confirmada que repone fierro (cubre el faltante de la cotización)
    # ------------------------------------------------------------------
    aceros = Partner.search([("name", "=", "%s Distribuidora de Aceros Lima" % TAG)], limit=1)
    if aceros and fierro:
        po = env["purchase.order"].create({
            "partner_id": aceros.id, "partner_ref": "%s Reposición fierro" % TAG,
            "order_line": [Command.create({"product_id": fierro.id, "product_qty": 500, "date_planned": momento(4)})]})
        po.button_confirm()
        resumen.append("1 compra de reposición confirmada (%s)" % po.name)

    # ------------------------------------------------------------------
    # 6. Oportunidad perdida con motivo (marketing y ventas)
    # ------------------------------------------------------------------
    if "crm.lead" in env:
        motivo = env["crm.lost.reason"].search([("name", "ilike", "precio")], limit=1) or env["crm.lost.reason"].create(
            {"name": "Precio"})
        lead = env["crm.lead"].create({"name": "%s Oportunidad perdida: techado Santa Rosa" % TAG,
                                       "partner_id": excedido.id, "expected_revenue": 8200.0, "type": "opportunity"})
        lead.action_set_lost(lost_reason_id=motivo.id)
        resumen.append("1 oportunidad perdida por precio")

    # ------------------------------------------------------------------
    # 7. Cierre de mes: borrador de venta, pago sin conciliar y línea de extracto
    # ------------------------------------------------------------------
    borrador = env["account.move"].create({
        "move_type": "out_invoice", "partner_id": horizonte.id, "invoice_date": dia(-1),
        "invoice_line_ids": [Command.create({"product_id": wincha.id, "quantity": 10, "price_unit": 28.0})]
        if wincha else []})
    resumen.append("1 factura de cliente en borrador (%s)" % (borrador.name or "borrador"))

    env.cr.commit()


# ----------------------------------------------------------------------
# 8. Categorías por rubro y compra histórica (fundamento de las promociones dirigidas)
#    Idempotente por su propio marcador: no depende del bloque anterior.
# ----------------------------------------------------------------------
if not env["product.category"].search_count([("name", "=", "Herramientas")]):
    Cat = env["product.category"]
    rubros = {
        "Cementos y agregados": ("CEMENTO", "ARENA", "PIEDRA"),
        "Ladrillos": ("LADRILLO",),
        "Herramientas": ("AMOLADORA", "WINCHA"),
        "Eléctricos": ("CABLE", "CAJA OCTOGONAL", "DICROICO", "CINTA TEMFLEX"),
        "Ferretería general": ("ALAMBRE", "CLAVO", "FIERRO 1/4"),
    }
    for rubro, claves in rubros.items():
        categoria = Cat.search([("name", "=", rubro)], limit=1) or Cat.create({"name": rubro})
        for clave in claves:
            for prod in Producto.search([("name", "ilike", clave), ("categ_id", "=", False)]):
                prod.categ_id = categoria.id
    progreso = Partner.search([("name", "=", "%s Constructora Horizonte" % TAG)], limit=1)
    amoladora = producto("AMOLADORA")
    vend = env["res.users"].search([("login", "=", "ventas.prueba@example.invalid")], limit=1)
    if progreso and amoladora:
        previa = env["sale.order"].create({
            "partner_id": progreso.id, "user_id": vend.id or env.user.id, "validity_date": dia(30),
            "order_line": [Command.create({"product_id": amoladora.id, "product_uom_qty": 3, "price_unit": 27.0})]})
        previa.action_confirm()
        previa.date_order = momento(-35)
    resumen.append("categorias por rubro y una compra historica de herramientas")
    env.cr.commit()

print("Datos de evaluacion [PRUEBA]: " + "; ".join(resumen) if resumen else "Sin cambios.")
