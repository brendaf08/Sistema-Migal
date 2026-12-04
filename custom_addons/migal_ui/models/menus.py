from odoo import api, models


# Solo se retiran accesos del menú. Las acciones, modelos y permisos se conservan.
MENUS_DUPLICADOS = (
    'sale.product_menu_catalog',
    'sale.prod_config_main',
    'sale.sale_order_menu',
    'sale.payment_menu',
    'migal_ocr.menu_migal_ocr_documento',
    'purchase.menu_purchase_products',
    'purchase.menu_product_in_config_purchase',
    'point_of_sale.pos_config_menu_catalog',
    'point_of_sale.pos_menu_products_attribute_action',
    'point_of_sale.pos_menu_products_tag_action',
    'point_of_sale.menu_point_of_sale_customer',
    'crm.res_partner_menu_customer',
    'sale_crm.sale_order_menu_quotations_crm',
    'account.product_product_menu_sellable',
    'account.product_product_menu_purchasable',
    'account.menu_account_customer',
    'account.menu_account_supplier',
    'base_accounting_kit.menu_account_recurring_invoice',
)


class MenuPorArea(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _load_menus_blacklist(self):
        hidden = set(super()._load_menus_blacklist())
        roots = [menu.id for xmlid in MENUS_DUPLICADOS
                 if (menu := self.env.ref(xmlid, raise_if_not_found=False))]
        if roots:
            hidden.update(self.search([('id', 'child_of', roots)]).ids)
        return list(hidden)
