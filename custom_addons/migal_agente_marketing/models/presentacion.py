from odoo import models


class ResultadosMarketing(models.AbstractModel):
    _inherit = 'migal.agente.marketing'

    def _resultado(self, *args, **kwargs):
        return dict(super()._resultado(*args, **kwargs), _migal_presentacion='marketing')

    def productos_para_promocion(self, dias=90):
        return dict(super().productos_para_promocion(dias=dias), _migal_presentacion='marketing')
