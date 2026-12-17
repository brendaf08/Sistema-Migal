"""Reconoce consultas de Suministro cuando el chat funciona sin un modelo de IA."""
from datetime import date, timedelta
from difflib import SequenceMatcher
import re


REFERENCIA = re.compile(r"\b[a-z]{1,4}\d{3,}(?:-\d+)?\b")
FECHA = (
    r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|"
    r"pasado manana|manana|hoy|dentro de \d{1,3} dias?"
)
CANTIDAD = r"(?P<cantidad>-?\d+(?:[.,]\d+)?)"
UNIDAD = r"(?P<unidad>unidades?|unid\.?|kg|kilos?|kilogramos?)"
PRODUCTO = r"(?:(?P<referencia>producto|codigo|referencia)\s+)?(?P<producto>.+)"


def _parecido(palabra, objetivo):
    # Los errores de tipeo se toleran en palabras de intención, nunca en códigos o cantidades.
    return palabra == objetivo or (
        len(palabra) >= 6 and abs(len(palabra) - len(objetivo)) <= 2
        and SequenceMatcher(None, objetivo, palabra, autojunk=False).ratio() >= 0.83
    )


def _separar_fecha(texto, hoy):
    coincidencia = re.search(rf"(?:\b(?:para(?: el)?|hasta el|el) |\s)({FECHA})$", texto)
    if not coincidencia:
        return texto, {}
    valor = coincidencia[1]
    if "/" in valor:
        dia, mes, anio = map(int, valor.split("/"))
        valor = f"{anio:04d}-{mes:02d}-{dia:02d}"
    elif valor.startswith("dentro de "):
        valor = (hoy + timedelta(days=int(valor.split()[2]))).isoformat()
    elif valor in ("hoy", "manana", "pasado manana"):
        valor = (hoy + timedelta(days=("hoy", "manana", "pasado manana").index(valor))).isoformat()
    try:
        date.fromisoformat(valor)
    except ValueError:
        # El validador del orquestador muestra un error de fecha en el chat.
        valor = "fecha inválida"
    return texto[:coincidencia.start()].rstrip(), {"fecha_requerida": valor}


def _producto(texto):
    return re.sub(r"^(?:(?:el )?(?:producto|codigo|referencia) |el |la )", "", texto).strip(" «»\"'")


def _comparacion(texto, hoy):
    texto, args = _separar_fecha(texto, hoy)
    # Cantidad primero (también admite «50 de 17») o producto primero.
    m = re.search(rf"(?<![\w.,-]){CANTIDAD}(?:\s*{UNIDAD})?\s+(?:del?|para) {PRODUCTO}$", texto)
    if not m:
        m = re.search(
            rf"\bproveedores (?:de|para) {PRODUCTO}\s+(?:por|para) {CANTIDAD}(?:\s*{UNIDAD})?$", texto,
        )
    if m:
        args.update(producto=_producto(m["producto"]), cantidad=m["cantidad"].replace(",", "."))
        if m["referencia"]:
            args["por_referencia"] = True
        if m["unidad"]:
            args["unidad"] = "unidades" if m["unidad"].startswith("uni") else "kg"
    else:
        referencia = re.search(r"\b(?:producto|codigo|referencia) (.+)$", texto)
        if referencia:
            args.update(producto=_producto(referencia[1]), por_referencia=True)
    return "comparar_proveedores", args


def reconocer_consulta(texto, hoy):
    """Devuelve una herramienta registrada y los datos explícitos de la consulta."""
    texto = re.sub(
        r"^(?:hola[, ]+|por favor[, ]+|(?:puedes|podrias) (?:decirme )?|dime |muestrame )+",
        "", texto.strip(" ?!."),
    )
    texto = re.sub(r"[, ]+(?:por favor|gracias)$", "", texto)
    palabras = set(re.findall(r"\b[a-z]+\b", texto))

    disponibilidad = re.fullmatch(
        r"([a-z]+)(?: por ubicacion(?:es)?)?(?: (?:de|del|para) (.+))?", texto,
    )
    if disponibilidad and _parecido(disponibilidad[1], "disponibilidad"):
        args = {"producto": _producto(disponibilidad[2])} if disponibilidad[2] else {}
        return "consultar_disponibilidad_producto", args
    stock = re.fullmatch(
        r"(?:cuanto stock (?:libre )?(?:hay|queda)(?: (?:libre|disponible))?|"
        r"cuantas unidades (?:libres )?(?:hay|quedan)|stock libre(?: por ubicacion)?|"
        r"en que (?:ubicacion(?:es)?|almacen(?:es)?) hay (?:stock|inventario)) (?:de|del) (.+)",
        texto,
    )
    if stock:
        return "consultar_disponibilidad_producto", {"producto": _producto(stock[1])}

    if (
        any(_parecido(palabra, "proveedores") for palabra in palabras)
        and (palabras & {"compara", "comparar", "comparame", "comparacion", "cotizan", "ofrecen", "venden"}
             or re.search(r"\b(?:que|cuales) proveedores\b", texto))
    ):
        return _comparacion(texto, hoy)

    referencias = set(REFERENCIA.findall(texto))
    if len(referencias) <= 1:
        referencia = next(iter(referencias), "").upper()
        borrador = "propuesta" in palabras or any(_parecido(palabra, "borrador") for palabra in palabras)
        diagnostico = any(_parecido(palabra, "diagnostico") for palabra in palabras)
        if borrador and ("compra" in palabras or "compras" in palabras):
            _, args = _separar_fecha(texto, hoy)
            if referencia:
                args["referencia"] = referencia
            return "proponer_borrador_compra", args
        if diagnostico or (
            (referencia or "cotizacion" in palabras)
            and re.search(r"\b(?:que (?:productos? |materiales? )?(?:me |nos )?falta[n]?|faltantes)\b", texto)
        ):
            _, args = _separar_fecha(texto, hoy)
            if referencia:
                args["cotizacion"] = referencia
            return "diagnosticar_faltantes", args

    reposicion = any(_parecido(palabra, "reposicion") for palabra in palabras)
    if reposicion or ("reponer" in palabras and palabras & {"minimo", "minimos"}):
        consulta = re.sub(r"\s+(?:segun|por) (?:el |los )?minimos?$", "", texto)
        m = re.search(r"\b([a-z]+)(?: por minimos)? (?:de|del|para) (.+)$", consulta)
        if m and (m[1] == "reponer" or _parecido(m[1], "reposicion")):
            return "sugerir_reposicion_minimos", {"producto": _producto(m[2])}
        return "sugerir_reposicion_minimos", {}

    ventana = re.search(r"\b(\d+) dias?\b", texto)
    args = {"dias": int(ventana[1])} if ventana else {}
    if (
        (palabras & {"pedido", "pedidos", "despacho", "despachos"}
         or any(_parecido(palabra, "entregas") for palabra in palabras))
        and palabras & {"riesgo", "atrasarse", "atraso", "atrasadas", "atrasados",
                       "retrasarse", "retraso", "retrasadas", "retrasados"}
    ):
        return "priorizar_entregas_en_riesgo", args
    if "baja" in palabras and any(_parecido(palabra, "rotacion") for palabra in palabras):
        return "consultar_baja_rotacion", args
    if palabras & {"inventario", "productos", "stock", "articulos", "items", "mercaderia"} and re.search(
        r"\b(?:sin ventas|sin vender(?:se)?|no se (?:han? )?vendi(?:do|eron)|no (?:se )?vende[n]?)\b", texto,
    ):
        return "consultar_baja_rotacion", args
    return None
