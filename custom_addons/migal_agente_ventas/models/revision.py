"""Resumen de la revisión comercial, a partir de las consultas autorizadas."""
from collections import Counter
from datetime import date


def _fecha(valor):
    if not valor:
        return ''
    try:
        return date.fromisoformat(str(valor)[:10]).strftime('%d/%m/%Y')
    except ValueError:
        return ''


def _lista(nombres):
    nombres = list(dict.fromkeys(nombres))
    return ', '.join(nombres[:3]) + (' y %s más' % (len(nombres) - 3) if len(nombres) > 3 else '')


def resumir_revision(*, referencia, version_vigente, abierta, vigencia, hoy, total, lineas, cobertura, credito):
    """Devuelve pasos breves y un estado sin revelar identificadores internos."""
    pasos = []

    def agregar(titulo, detalle, tipo='ok'):
        pasos.append({'titulo': titulo, 'detalle': detalle, 'tipo': tipo})

    fecha = _fecha(vigencia)
    vencida = bool(vigencia and str(vigencia)[:10] < str(hoy)[:10])
    datos_documento = ['Versión vigente' if version_vigente else 'Existe una versión posterior',
                       'Abierta' if abierta else 'Cerrada o archivada',
                       ('Venció el %s' if vencida else 'Vence el %s') % fecha if fecha else 'Sin fecha de vencimiento',
                       'Total %s' % total]
    agregar('Cotización %s' % referencia, ' · '.join(datos_documento),
            'aviso' if not version_vigente or not abierta or vencida or not fecha else 'ok')

    cantidades_invalidas = [l['producto'] for l in lineas if l['cantidad'] <= 0]
    precios_invalidos = [l['producto'] for l in lineas if l['precio'] <= 0]
    repetidos = {producto for producto, cantidad in Counter(l['producto_id'] for l in lineas).items() if cantidad > 1}
    detalle = ['%s línea(s), %s producto(s)' % (len(lineas), len({l['producto_id'] for l in lineas}))]
    if cantidades_invalidas:
        detalle.append('Revisar cantidades: %s' % _lista(cantidades_invalidas))
    if precios_invalidos:
        detalle.append('Revisar precios unitarios: %s' % _lista(precios_invalidos))
    if repetidos:
        detalle.append('Productos en varias líneas: %s. Comprueba si es intencional' % _lista(
            l['producto'] for l in lineas if l['producto_id'] in repetidos))
    if lineas and not cantidades_invalidas and not precios_invalidos:
        detalle.append('Cantidades y precios unitarios positivos')
    if not lineas:
        detalle.append('No hay productos para revisar')
    agregar('Productos y precios', ' · '.join(detalle),
            'aviso' if not lineas or cantidades_invalidas or precios_invalidos or repetidos else 'ok')

    if not cobertura.get('ok') or cobertura.get('simulado'):
        agregar('Disponibilidad sin verificar', 'Consulta Suministro cuando la cotización esté abierta y vigente, '
                'o revisa los permisos de acceso.', 'aviso')
    else:
        datos = cobertura.get('datos') or {}
        productos = datos.get('lineas') or []
        conteo = Counter(l.get('estado') for l in productos)
        estado = cobertura.get('estado')
        detalle = []
        if datos.get('fecha_requerida'):
            detalle.append('Fecha evaluada %s' % _fecha(datos['fecha_requerida']))
        if datos.get('almacen'):
            detalle.append('Almacén %s' % datos['almacen'])
        for clave, texto in (('stock', 'con stock'), ('reposicion', 'con reposición prevista'),
                             ('regla', 'según regla habitual'), ('faltante', 'con faltantes'),
                             ('no_inventariable', 'no inventariable(s)')):
            if conteo[clave]:
                detalle.append('%s %s' % (conteo[clave], texto))
        faltantes, condicionados = [], []
        for l in productos:
            if l.get('estado') == 'faltante':
                texto = l.get('producto', 'Producto')
                if l.get('faltante') is not None:
                    texto += ' (faltan %g %s)' % (l['faltante'], l.get('uom') or 'unidades')
                if l.get('fecha_posible'):
                    texto += ', posible %s' % _fecha(l['fecha_posible'])
                faltantes.append(texto)
            elif l.get('estado') in ('reposicion', 'regla'):
                texto = l.get('producto', 'Producto')
                if l.get('fecha_posible'):
                    texto += ' (hacia %s)' % _fecha(l['fecha_posible'])
                condicionados.append(texto)
        if faltantes:
            detalle.append('Faltantes: %s' % _lista(faltantes))
        if condicionados:
            detalle.append('Dependen de abastecimiento: %s' % _lista(condicionados))
        if datos.get('fecha_atencion') and estado != 'cubierta':
            detalle.append('Atención estimada %s' % _fecha(datos['fecha_atencion']))
        if conteo['reposicion'] or conteo['regla']:
            detalle.append('Reposiciones y plazos sujetos a confirmación')
        if not productos:
            detalle.append('Sin cobertura evaluable. Revisa Suministro')
        correcto = estado == 'cubierta' and bool(productos) and set(conteo) <= {'stock', 'no_inventariable'}
        agregar('Disponibilidad', ' · '.join(detalle) or 'Sin cobertura evaluable. Revisa Suministro.',
                'ok' if correcto else 'aviso')

    if not credito.get('ok') or credito.get('simulado'):
        agregar('Crédito sin verificar', 'Solicita la revisión de Cobranzas o comprueba los permisos de acceso.', 'aviso')
    else:
        datos = credito.get('datos') or {}
        detalle = []
        for clave, texto in (('deuda_total', 'Deuda total'), ('deuda_vencida', 'Deuda vencida')):
            if datos.get(clave) is not None:
                detalle.append('%s S/ {:,.2f}'.format(datos[clave]) % texto)
        if datos.get('dias_max_vencido'):
            detalle.append('Hasta %s día(s) de atraso' % datos['dias_max_vencido'])
        if datos.get('limite_credito'):
            detalle.append('Límite S/ {:,.2f}'.format(datos['limite_credito']))
        else:
            detalle.append('Límite no informado')
        alerta = bool(credito.get('estado') != 'ok' or datos.get('excede_limite') or datos.get('excluir')
                      or datos.get('deuda_vencida') or not datos.get('limite_credito'))
        if datos.get('excede_limite'):
            detalle.append('Límite excedido')
        if alerta:
            detalle.append('Revisar con Finanzas o Gerencia')
        agregar('Situación de crédito', ' · '.join(detalle), 'aviso' if alerta else 'ok')

    return pasos, 'alerta' if any(p['tipo'] != 'ok' for p in pasos) else 'ok'
