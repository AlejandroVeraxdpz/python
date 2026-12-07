"""Generación de documentos PDF para Homero Pet Shop.

Reportes de ventas, inventario y clientes + facturas, con la identidad
visual de la marca (naranja #FF6B1A) y formato monetario colombiano.
"""

from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# Identidad visual -----------------------------------------------------------

NARANJA = colors.HexColor('#FF6B1A')
NARANJA_OSCURO = colors.HexColor('#E55A0A')
NARANJA_SUAVE = colors.HexColor('#FFF0E6')
TINTA = colors.HexColor('#141821')
GRIS = colors.HexColor('#626B7C')
GRIS_CLARO = colors.HexColor('#98A1B0')
BORDE = colors.HexColor('#E9EBF0')
FILA_PAR = colors.HexColor('#FAFBFC')
VERDE = colors.HexColor('#10B981')
ROJO = colors.HexColor('#EF4444')
AMBAR = colors.HexColor('#F59E0B')

MARGEN = 16 * mm

# Datos de la empresa (factura comercial) -------------------------------------

EMPRESA = {
    'nombre': 'Homero Pet Shop',
    'direccion': 'Cra 73D #35B-31 Sur',
    'ciudad': 'Bogotá D.C., Colombia',
    'telefono': '310 2326494',
    'email': 'facturacion@homeropetshop.com.co',
}


# Utilidades -----------------------------------------------------------------

def pesos(valor, decimales=0):
    """$17.290.100 o $17.290.100,50 (formato colombiano)."""
    try:
        numero = Decimal(str(valor if valor is not None else 0))
    except Exception:
        numero = Decimal('0')

    negativo = numero < 0
    absoluto = abs(numero)

    if decimales:
        texto = f'{absoluto:,.{decimales}f}'
    else:
        texto = f'{absoluto:,.0f}'

    miles, _, dec = texto.partition('.')
    miles = miles.replace(',', '.')
    salida = f'{miles},{dec}' if decimales else miles
    return f'{"-" if negativo else ""}${salida}'


def _estilos():
    base = getSampleStyleSheet()
    return {
        'titulo': ParagraphStyle(
            'Titulo', parent=base['Title'],
            fontName='Helvetica-Bold', fontSize=19, leading=23,
            textColor=TINTA, alignment=0, spaceAfter=2,
        ),
        'subtitulo': ParagraphStyle(
            'Subtitulo', parent=base['Normal'],
            fontName='Helvetica', fontSize=9.5, leading=13,
            textColor=GRIS, spaceAfter=4,
        ),
        'seccion': ParagraphStyle(
            'Seccion', parent=base['Heading2'],
            fontName='Helvetica-Bold', fontSize=11.5, leading=14,
            textColor=TINTA, spaceBefore=12, spaceAfter=6,
        ),
        'celda': ParagraphStyle(
            'Celda', parent=base['Normal'],
            fontName='Helvetica', fontSize=8.6, leading=11,
            textColor=TINTA,
        ),
        'celda_gris': ParagraphStyle(
            'CeldaGris', parent=base['Normal'],
            fontName='Helvetica', fontSize=8.6, leading=11,
            textColor=GRIS,
        ),
        'celda_der': ParagraphStyle(
            'CeldaDer', parent=base['Normal'],
            fontName='Helvetica', fontSize=8.6, leading=11,
            textColor=TINTA, alignment=TA_RIGHT,
        ),
        'cabecera': ParagraphStyle(
            'Cabecera', parent=base['Normal'],
            fontName='Helvetica-Bold', fontSize=8, leading=10,
            textColor=colors.white,
        ),
        'cabecera_der': ParagraphStyle(
            'CabeceraDer', parent=base['Normal'],
            fontName='Helvetica-Bold', fontSize=8, leading=10,
            textColor=colors.white, alignment=TA_RIGHT,
        ),
        'nota': ParagraphStyle(
            'Nota', parent=base['Normal'],
            fontName='Helvetica', fontSize=8, leading=11,
            textColor=GRIS_CLARO,
        ),
        'kpi_valor': ParagraphStyle(
            'KpiValor', parent=base['Normal'],
            fontName='Helvetica-Bold', fontSize=13, leading=15,
            textColor=TINTA, alignment=TA_CENTER,
        ),
        'kpi_etiqueta': ParagraphStyle(
            'KpiEtiqueta', parent=base['Normal'],
            fontName='Helvetica', fontSize=7.4, leading=9,
            textColor=GRIS, alignment=TA_CENTER,
        ),
    }


def _fecha_larga(fecha):
    if not fecha:
        return '—'
    meses = [
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
        'julio', 'agosto', 'septiembre', 'octubre', 'noviembre',
        'diciembre',
    ]
    return f'{fecha.day} de {meses[fecha.month - 1]} de {fecha.year}'


# Encabezado / pie de página -------------------------------------------------

def _pintar_pagina(canvas, doc):
    ancho, alto = letter
    canvas.saveState()

    # Banda superior de marca
    canvas.setFillColor(NARANJA)
    canvas.rect(0, alto - 15 * mm, ancho, 15 * mm, fill=1, stroke=0)

    canvas.setFillColor(colors.white)
    canvas.setFont('Helvetica-Bold', 12)
    canvas.drawString(MARGEN, alto - 10.2 * mm, 'HOMERO PET SHOP')

    canvas.setFont('Helvetica', 7.6)
    canvas.drawRightString(
        ancho - MARGEN, alto - 10.2 * mm,
        getattr(doc, 'rotulo', 'Reporte') + '  ·  ' + getattr(doc, 'periodo', ''),
    )

    # Pie
    canvas.setStrokeColor(BORDE)
    canvas.setLineWidth(0.7)
    canvas.line(MARGEN, 13 * mm, ancho - MARGEN, 13 * mm)

    canvas.setFillColor(GRIS_CLARO)
    canvas.setFont('Helvetica', 7.4)
    canvas.drawString(
        MARGEN, 9 * mm,
        'Generado el ' + getattr(doc, 'generado', '') + ' · Homero Pet Shop',
    )
    canvas.drawRightString(ancho - MARGEN, 9 * mm, f'Página {doc.page}')

    canvas.restoreState()


def _documento(bytes_io, titulo, periodo, ancho_marca=None):
    doc = SimpleDocTemplate(
        bytes_io,
        pagesize=letter,
        leftMargin=MARGEN,
        rightMargin=MARGEN,
        topMargin=22 * mm,
        bottomMargin=18 * mm,
        title=titulo,
        author='Homero Pet Shop',
        subject=titulo,
    )
    from django.utils import timezone
    doc.rotulo = ancho_marca or titulo
    doc.periodo = periodo or ''
    doc.generado = timezone.localtime().strftime('%d/%m/%Y %H:%M')
    return doc


def _cabecera(titulo, subtitulo, estilos):
    return [
        Paragraph(titulo, estilos['titulo']),
        Paragraph(subtitulo, estilos['subtitulo']),
        Spacer(1, 6),
    ]


def _tabla_kpis(items, estilos, ancho_total):
    """Fila horizontal de indicadores (valor encima de su etiqueta)."""
    celda = ParagraphStyle(
        'KpiCelda', parent=estilos['kpi_valor'],
        alignment=TA_CENTER, spaceAfter=3,
    )

    # Una sola fila: cada columna apila valor + etiqueta en el mismo bloque.
    fila = []
    for valor, texto in items:
        fila.append(Paragraph(
            f'<font size="13"><b>{valor}</b></font><br/>'
            f'<font size="7.4" color="#626B7C">{texto}</font>',
            celda,
        ))

    tabla = Table([fila], colWidths=[ancho_total / len(items)] * len(items))
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), NARANJA_SUAVE),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#FFD8BC')),
        ('INNERGRID', (0, 0), (-1, -1), 0.8, colors.HexColor('#FFD8BC')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 9),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    return tabla


def _tabla_datos(encabezados, filas, estilos, alineaciones=None,
                 col_widths=None, ancho_total=None):
    """Tabla genérica con cabecera naranja y filas alternas."""
    alineaciones = alineaciones or ['LEFT'] * len(encabezados)

    cabecera = []
    for texto, alin in zip(encabezados, alineaciones):
        estilo = estilos['cabecera_der'] if alin == 'RIGHT' else estilos['cabecera']
        cabecera.append(Paragraph(texto.upper(), estilo))

    datos = [cabecera]
    for fila in filas:
        fila_celdas = []
        for valor, alin in zip(fila, alineaciones):
            if isinstance(valor, Paragraph):
                fila_celdas.append(valor)
                continue
            estilo = estilos['celda_der'] if alin == 'RIGHT' else estilos['celda']
            fila_celdas.append(Paragraph(str(valor), estilo))
        datos.append(fila_celdas)

    n = len(encabezados)
    if col_widths is None:
        col_widths = [ancho_total / n] * n

    tabla = Table(datos, colWidths=col_widths, repeatRows=1)
    estilo = [
        ('BACKGROUND', (0, 0), (-1, 0), NARANJA),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.6, BORDE),
        ('LINEBELOW', (0, 0), (-1, 0), 1.2, NARANJA_OSCURO),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]
    for indice in range(1, len(datos)):
        if indice % 2 == 0:
            estilo.append(('BACKGROUND', (0, indice), (-1, indice), FILA_PAR))

    tabla.setStyle(TableStyle(estilo))
    return tabla


def _seccion(texto, estilos):
    return Paragraph(texto, estilos['seccion'])


def _nota(texto, estilos):
    return Paragraph(texto, estilos['nota'])


def _ancho_util(ancho_total=None):
    ancho, _ = letter
    return (ancho - 2 * MARGEN) if ancho_total is None else ancho_total


# Reporte de ventas ----------------------------------------------------------

def reporte_ventas_pdf(contexto):
    """Construye el PDF del reporte de ventas."""
    buffer = BytesIO()
    estilos = _estilos()
    ancho = _ancho_util()

    periodo = contexto.get('etiqueta') or ''
    desde, hasta = contexto.get('desde'), contexto.get('hasta')
    if desde and hasta:
        periodo = f'{desde} al {hasta}'

    doc = _documento(buffer, 'Reporte de ventas', periodo, 'Reporte de ventas')
    story = _cabecera(
        'Reporte de ventas',
        f'Facturación, utilidad y tendencia · {periodo}.',
        estilos,
    )

    story.append(_tabla_kpis([
        (pesos(contexto.get('total_ventas', 0)), 'FACTURACIÓN'),
        (pesos(contexto.get('utilidad', 0)), 'UTILIDAD ESTIMADA'),
        (pesos(contexto.get('ticket_promedio', 0)), 'TICKET PROMEDIO'),
        (str(contexto.get('cantidad_ventas', 0)), 'VENTAS EN EL RANGO'),
    ], estilos, ancho))

    # Tendencia por día
    por_dia = contexto.get('por_dia') or []
    story.append(_seccion('Ventas por día', estilos))
    if por_dia:
        filas = []
        for fila in por_dia:
            dia = fila.get('dia')
            etiqueta = dia.strftime('%d/%m/%Y') if dia else '—'
            filas.append([
                etiqueta,
                str(fila.get('cantidad', 0)),
                pesos(fila.get('monto', 0)),
            ])
        story.append(_tabla_datos(
            ['Fecha', 'Ventas', 'Monto'],
            filas, estilos,
            alineaciones=['LEFT', 'RIGHT', 'RIGHT'],
            col_widths=[ancho * 0.4, ancho * 0.25, ancho * 0.35],
            ancho_total=ancho,
        ))
    else:
        story.append(_nota('Sin movimientos en el rango seleccionado.', estilos))

    # Productos y clientes
    top_productos = contexto.get('top_productos') or []
    top_clientes = contexto.get('top_clientes') or []

    story.append(_seccion('Productos más vendidos', estilos))
    if top_productos:
        filas = [[
            fila.get('producto__nombre', '—'),
            str(fila.get('unidades', 0)),
            pesos(fila.get('ingreso', 0)),
        ] for fila in top_productos]
        story.append(_tabla_datos(
            ['Producto', 'Unidades', 'Ingreso'],
            filas, estilos,
            alineaciones=['LEFT', 'RIGHT', 'RIGHT'],
            col_widths=[ancho * 0.5, ancho * 0.2, ancho * 0.3],
            ancho_total=ancho,
        ))
    else:
        story.append(_nota('Sin ventas en el rango.', estilos))

    story.append(_seccion('Clientes más importantes', estilos))
    if top_clientes:
        filas = [[
            fila.get('cliente__nombre', '—'),
            str(fila.get('compras', 0)),
            pesos(fila.get('total', 0)),
        ] for fila in top_clientes]
        story.append(_tabla_datos(
            ['Cliente', 'Compras', 'Total'],
            filas, estilos,
            alineaciones=['LEFT', 'RIGHT', 'RIGHT'],
            col_widths=[ancho * 0.5, ancho * 0.2, ancho * 0.3],
            ancho_total=ancho,
        ))
    else:
        story.append(_nota('Sin clientes con compras en el rango.', estilos))

    story.append(Spacer(1, 10))
    story.append(_nota(
        'La utilidad estimada descuenta el costo de compra de los productos '
        'vendidos en el rango.', estilos,
    ))

    doc.build(story, onFirstPage=_pintar_pagina, onLaterPages=_pintar_pagina)
    return buffer.getvalue()


# Reporte de inventario ------------------------------------------------------

def reporte_inventario_pdf(contexto):
    buffer = BytesIO()
    estilos = _estilos()
    ancho = _ancho_util()

    doc = _documento(buffer, 'Reporte de inventario', 'Inventario',
                     'Reporte de inventario')
    story = _cabecera(
        'Reporte de inventario',
        'Valorización, niveles de stock y alertas de reposición.',
        estilos,
    )

    filas = contexto.get('filas') or []
    story.append(_tabla_kpis([
        (pesos(contexto.get('valor_total', 0)), 'VALOR A VENTA'),
        (pesos(contexto.get('costo_total', 0)), 'COSTO DE REPOSICIÓN'),
        (pesos(contexto.get('margen_total', 0)), 'MARGEN POTENCIAL'),
        (str(len(filas)), 'PRODUCTOS EN LA SELECCIÓN'),
    ], estilos, ancho))

    story.append(_seccion('Detalle de existencias', estilos))
    if filas:
        datos = []
        for fila in filas:
            producto = fila['producto']
            nivel = fila['nivel']
            color = {'Agotado': ROJO, 'Bajo': AMBAR}.get(nivel, VERDE)
            datos.append([
                Paragraph(
                    f'<b>{producto.nombre}</b>',
                    estilos['celda'],
                ),
                Paragraph(
                    producto.categoria.nombre if producto.categoria else '—',
                    estilos['celda_gris'],
                ),
                Paragraph(str(producto.stock), estilos['celda_der']),
                Paragraph(pesos(producto.precio), estilos['celda_der']),
                Paragraph(pesos(fila['valor']), estilos['celda_der']),
                Paragraph(
                    f'<font color="#{color.hexval()[2:]}"><b>{nivel}</b></font>',
                    estilos['celda'],
                ),
            ])

        tabla = Table(
            [[
                Paragraph('PRODUCTO', estilos['cabecera']),
                Paragraph('CATEGORÍA', estilos['cabecera']),
                Paragraph('STOCK', estilos['cabecera_der']),
                Paragraph('PRECIO', estilos['cabecera_der']),
                Paragraph('VALOR', estilos['cabecera_der']),
                Paragraph('NIVEL', estilos['cabecera']),
            ]] + datos,
            colWidths=[
                ancho * 0.30, ancho * 0.17, ancho * 0.10,
                ancho * 0.15, ancho * 0.16, ancho * 0.12,
            ],
            repeatRows=1,
        )
        estilo = [
            ('BACKGROUND', (0, 0), (-1, 0), NARANJA),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.6, BORDE),
            ('LINEBELOW', (0, 0), (-1, 0), 1.2, NARANJA_OSCURO),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]
        for indice in range(1, len(datos) + 1):
            if indice % 2 == 0:
                estilo.append(
                    ('BACKGROUND', (0, indice), (-1, indice), FILA_PAR)
                )
        tabla.setStyle(TableStyle(estilo))
        story.append(tabla)
    else:
        story.append(_nota('No hay productos que coincidan con los criterios.',
                           estilos))

    story.append(Spacer(1, 10))
    story.append(_nota(
        f"Agotados: {contexto.get('agotados', 0)} · "
        f"Existencias bajas: {contexto.get('bajos', 0)} · "
        f"Disponibles: {contexto.get('disponibles', 0)}",
        estilos,
    ))

    doc.build(story, onFirstPage=_pintar_pagina, onLaterPages=_pintar_pagina)
    return buffer.getvalue()


# Reporte de clientes --------------------------------------------------------

def reporte_clientes_pdf(contexto):
    buffer = BytesIO()
    estilos = _estilos()
    ancho = _ancho_util()

    doc = _documento(buffer, 'Reporte de clientes', 'Clientes',
                     'Reporte de clientes')
    story = _cabecera(
        'Reporte de clientes',
        'Frecuencia de compra, valor y último contacto.',
        estilos,
    )

    filas = contexto.get('filas') or []
    story.append(_tabla_kpis([
        (str(contexto.get('total_clientes', 0)), 'CLIENTES'),
        (str(contexto.get('con_compras', 0)), 'CON COMPRAS'),
        (pesos(contexto.get('total_global', 0)), 'MONTO TOTAL COMPRADO'),
        (pesos(contexto.get('ticket_promedio', 0)), 'TICKET PROMEDIO'),
    ], estilos, ancho))

    story.append(_seccion('Detalle por cliente', estilos))
    if filas:
        datos = []
        for fila in filas[:60]:
            cliente = fila['cliente']
            datos.append([
                Paragraph(f'<b>{cliente.nombre}</b>', estilos['celda']),
                Paragraph(cliente.email or '—', estilos['celda_gris']),
                Paragraph(str(fila['compras']), estilos['celda_der']),
                Paragraph(pesos(fila['total']), estilos['celda_der']),
                Paragraph(
                    fila['ultima'].strftime('%d/%m/%Y') if fila['ultima']
                    else 'Sin compras',
                    estilos['celda_gris'],
                ),
            ])

        tabla = Table(
            [[
                Paragraph('CLIENTE', estilos['cabecera']),
                Paragraph('CORREO', estilos['cabecera']),
                Paragraph('COMPRAS', estilos['cabecera_der']),
                Paragraph('TOTAL', estilos['cabecera_der']),
                Paragraph('ÚLTIMA', estilos['cabecera']),
            ]] + datos,
            colWidths=[
                ancho * 0.26, ancho * 0.30, ancho * 0.13,
                ancho * 0.17, ancho * 0.14,
            ],
            repeatRows=1,
        )
        estilo = [
            ('BACKGROUND', (0, 0), (-1, 0), NARANJA),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.6, BORDE),
            ('LINEBELOW', (0, 0), (-1, 0), 1.2, NARANJA_OSCURO),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]
        for indice in range(1, len(datos) + 1):
            if indice % 2 == 0:
                estilo.append(
                    ('BACKGROUND', (0, indice), (-1, indice), FILA_PAR)
                )
        tabla.setStyle(TableStyle(estilo))
        story.append(tabla)

        if len(filas) > 60:
            story.append(Spacer(1, 6))
            story.append(_nota(
                f'Mostrando los primeros 60 de {len(filas)} clientes.',
                estilos,
            ))
    else:
        story.append(_nota('No se encontraron clientes.', estilos))

    doc.build(story, onFirstPage=_pintar_pagina, onLaterPages=_pintar_pagina)
    return buffer.getvalue()


# Factura --------------------------------------------------------------------

def factura_pdf(venta, items, cliente=None, empresa='Homero Pet Shop'):
    """PDF de factura para una venta con sus detalles."""
    buffer = BytesIO()
    estilos = _estilos()
    ancho = _ancho_util()
    cliente = cliente or venta.cliente

    doc = _documento(buffer, f'Factura venta #{venta.id}',
                     f'Factura #{venta.id}', 'Factura')
    story = []

    # Encabezado comercial: datos de la empresa + identificación del documento.
    marca = Paragraph(
        f'<b><font size="14" color="#FF6B1A">{EMPRESA["nombre"]}</font></b><br/>'
        f'<font size="8" color="#626B7C">{EMPRESA["direccion"]} · '
        f'{EMPRESA["ciudad"]}</font><br/>'
        f'<font size="8" color="#626B7C">Tel: {EMPRESA["telefono"]} · '
        f'{EMPRESA["email"]}</font>',
        estilos['celda'],
    )
    datos_doc = Paragraph(
        '<b><font size="11" color="#141821">FACTURA</font></b><br/>'
        '<b><font size="11" color="#141821">DE VENTA</font></b><br/>'
        f'<font size="9" color="#626B7C">N.º #{venta.id:05d}</font><br/>'
        f'<font size="8.5" color="#626B7C">'
        f'{_fecha_larga(venta.created_at)}</font>',
        ParagraphStyle(
            'Der', parent=estilos['celda'], alignment=TA_RIGHT,
        ),
    )
    cabecera = Table(
        [[marca, datos_doc]],
        colWidths=[ancho * 0.6, ancho * 0.4],
    )
    cabecera.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LINEBELOW', (0, 0), (-1, -1), 2, NARANJA),
    ]))
    story.append(cabecera)
    story.append(Spacer(1, 12))

    # Datos del cliente
    nombre_cliente = cliente.nombre if cliente else 'Cliente general'
    correo = (cliente.email if cliente and cliente.email else '—')
    telefono = (cliente.telefono if cliente and cliente.telefono else '—')
    direccion = (cliente.direccion if cliente and cliente.direccion else '—')

    bloque_cliente = Table(
        [[
            Paragraph(
                '<font size="7.5" color="#98A1B0"><b>FACTURAR A</b></font><br/>'
                f'<b><font size="11" color="#141821">{nombre_cliente}</font>'
                '</b><br/>'
                f'<font size="8.5" color="#626B7C">{correo}<br/>'
                f'Tel: {telefono}<br/>{direccion}</font>',
                estilos['celda'],
            ),
            Paragraph(
                '<font size="7.5" color="#98A1B0"><b>ESTADO Y PAGO</b></font><br/>'
                f'<b><font size="10" color="#141821">'
                f'{(venta.estado or "—").capitalize()}</font></b><br/>'
                f'<font size="8.5" color="#626B7C">'
                f'Método: {venta.metodo_pago or "—"}<br/>'
                'Forma de pago: Contado<br/>'
                f'Venta #{venta.id:05d}</font>',
                ParagraphStyle(
                    'Der2', parent=estilos['celda'], alignment=TA_RIGHT,
                ),
            ),
        ]],
        colWidths=[ancho * 0.6, ancho * 0.4],
    )
    bloque_cliente.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), NARANJA_SUAVE),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#FFD8BC')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(bloque_cliente)
    story.append(Spacer(1, 14))

    # Detalle
    filas = []
    for item in items:
        producto = getattr(item, 'producto', None)
        nombre = producto.nombre if producto else 'Producto'
        filas.append([
            Paragraph(nombre, estilos['celda']),
            Paragraph(str(item.cantidad), estilos['celda_der']),
            Paragraph(pesos(item.precio_unitario, 2), estilos['celda_der']),
            Paragraph(pesos(item.subtotal, 2), estilos['celda_der']),
        ])

    detalle = Table(
        [[
            Paragraph('CONCEPTO', estilos['cabecera']),
            Paragraph('CANT.', estilos['cabecera_der']),
            Paragraph('P. UNITARIO', estilos['cabecera_der']),
            Paragraph('SUBTOTAL', estilos['cabecera_der']),
        ]] + filas,
        colWidths=[ancho * 0.46, ancho * 0.14, ancho * 0.20, ancho * 0.20],
        repeatRows=1,
    )
    estilo = [
        ('BACKGROUND', (0, 0), (-1, 0), NARANJA),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.6, BORDE),
        ('LINEBELOW', (0, 0), (-1, 0), 1.2, NARANJA_OSCURO),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]
    for indice in range(1, len(filas) + 1):
        if indice % 2 == 0:
            estilo.append(('BACKGROUND', (0, indice), (-1, indice), FILA_PAR))
    detalle.setStyle(TableStyle(estilo))
    story.append(detalle)
    story.append(Spacer(1, 10))

    # Totales
    descuento = Decimal(venta.descuento or 0)
    subtotal = Decimal(venta.total or 0) + descuento
    total = Decimal(venta.total or 0)

    filas_totales = [[
        Paragraph('Subtotal', estilos['celda_gris']),
        Paragraph(pesos(subtotal, 2), estilos['celda_der']),
    ]]
    if descuento:
        filas_totales.append([
            Paragraph('Descuento', estilos['celda_gris']),
            Paragraph(f'- {pesos(descuento, 2)}', estilos['celda_der']),
        ])
    filas_totales.append([
        Paragraph(
            '<b><font size="11" color="#141821">TOTAL A PAGAR</font></b>',
            estilos['celda'],
        ),
        Paragraph(
            f'<b><font size="13" color="#FF6B1A">{pesos(total, 2)}</font></b>',
            estilos['celda_der'],
        ),
    ])

    totales = Table(
        filas_totales,
        colWidths=[ancho * 0.46, ancho * 0.28],
        hAlign='RIGHT',
    )
    totales.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -2), colors.white),
        ('BACKGROUND', (0, -1), (-1, -1), NARANJA_SUAVE),
        ('BOX', (0, -1), (-1, -1), 1, NARANJA),
        ('LINEABOVE', (0, -1), (-1, -1), 1, NARANJA),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(totales)

    story.append(Spacer(1, 16))
    story.append(KeepTogether([
        Paragraph('Gracias por tu compra', estilos['seccion']),
        Paragraph(
            'Conserva este comprobante para garantías y reclamaciones. '
            'Los precios están expresados en pesos colombianos (COP).',
            estilos['nota'],
        ),
    ]))

    doc.build(story, onFirstPage=_pintar_pagina, onLaterPages=_pintar_pagina)
    return buffer.getvalue()
