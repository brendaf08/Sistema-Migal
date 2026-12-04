"""Verificación de despliegue; ejecutar con odoo shell. No modifica registros."""


def verificar(env):
    for nombre in ('migal_ui', 'migal_finanzas'):
        modulo = env['ir.module.module'].search([('name', '=', nombre)], limit=1)
        if modulo.state != 'installed':
            raise RuntimeError('Falta instalar %s.' % nombre)
        print('OK modulo %s: %s' % (nombre, modulo.installed_version))
    empresa = env.company
    pendientes = []
    if not empresa.chart_template:
        pendientes.append('Configurar el plan contable y las cuentas por cobrar/pagar de la empresa.')
    medios = env['migal.medio.pago'].search([('company_id', '=', empresa.id)])
    if not medios:
        pendientes.append('Configurar al menos un medio de cobro y uno de pago en Finanzas / Configuración.')
    for medio in medios:
        medio._validar()
        if not medio.salida_id:
            pendientes.append('El medio %s permite cobros; falta configurar su método de pago a proveedores.' % medio.name)
    print('OK medios activos: %s; solo se valida su configuración, no se registra dinero.' % len(medios))
    for xmlid in ('migal_ui.reportes_menu_root', 'migal_finanzas.cartera_menu',
                  'migal_finanzas.medios_menu', 'migal_finanzas.venta_resumen_claro'):
        if not env.ref(xmlid, raise_if_not_found=False):
            raise RuntimeError('Falta el acceso o vista %s.' % xmlid)
    print('OK menús y resumen de la venta.')
    for pendiente in pendientes:
        print('PENDIENTE: ' + pendiente)
    if not pendientes:
        print('OK configuración operativa básica. Verificar usuarios, stock y saldo inicial según la guía.')
    return pendientes


if 'env' in globals():
    verificar(env)
else:
    raise SystemExit('Ejecutar desde el shell de Odoo, no con Python independiente.')
