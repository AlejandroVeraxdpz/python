"""Generación de archivos Excel (.xlsx) con la identidad de Homero Pet Shop.

Diseño: encabezado naranja de la marca, subtítulo, tabla con filtros, filas
alternas, formato de moneda colombiana, fila de totales y nota al pie. Soporta
libros de una hoja y reportes de varias hojas.
"""

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# Identidad visual -----------------------------------------------------------
NARANJA = 'FF6B1A'
NARANJA_OSCURO = 'E55A0A'
NARANJA_SUAVE = 'FFF0E6'
TINTA = '141821'
GRIS = '626B7C'
BORDE = 'E9EBF0'
FILA_PAR = 'FAFBFC'
BLANCO = 'FFFFFF'

FORMATO_MONEDA = '"$"#,##0'
MIME_XLSX = (
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
)


def _lado():
    return Side(style='thin', color=BORDE)


def _borde():
    lado = _lado()
    return Border(left=lado, right=lado, top=lado, bottom=lado)


def _n_cols(encabezados, totales=None):
    columnas = len(encabezados)
    if totales:
        columnas = max(columnas, max(totales.keys()))
    return columnas


def _escribir_encabezado(ws, titulo, subtitulo, n_cols):
    ultima = get_column_letter(n_cols)

    ws.merge_cells(f'A1:{ultima}1')
    celda = ws['A1']
    celda.value = titulo
    celda.font = Font(name='Calibri', size=16, bold=True, color=BLANCO)
    celda.fill = PatternFill('solid', fgColor=NARANJA)
    celda.alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[1].height = 32

    ws.merge_cells(f'A2:{ultima}2')
    celda = ws['A2']
    celda.value = subtitulo
    celda.font = Font(name='Calibri', size=10, italic=True, color=GRIS)
    celda.fill = PatternFill('solid', fgColor=NARANJA_SUAVE)
    celda.alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[2].height = 20


def _escribir_tabla(
    ws, encabezados, filas, columnas_moneda=(), columnas_centro=(),
    totales=None,
):
    fila_encabezado = 4
    for col, encabezado in enumerate(encabezados, start=1):
        celda = ws.cell(row=fila_encabezado, column=col, value=encabezado)
        celda.font = Font(bold=True, color=BLANCO, size=11)
        celda.fill = PatternFill('solid', fgColor=NARANJA_OSCURO)
        celda.alignment = Alignment(
            horizontal='center', vertical='center', wrap_text=True,
        )
        celda.border = _borde()
    ws.row_dimensions[fila_encabezado].height = 28

    fila = fila_encabezado
    for indice, valores in enumerate(filas):
        fila += 1
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=fila, column=col, value=valor)
            celda.border = _borde()
            if col in columnas_moneda:
                celda.number_format = FORMATO_MONEDA
                celda.alignment = Alignment(
                    horizontal='right', vertical='center',
                )
            elif col in columnas_centro:
                celda.alignment = Alignment(
                    horizontal='center', vertical='center',
                )
            else:
                celda.alignment = Alignment(
                    horizontal='left', vertical='center', wrap_text=False,
                )
            if indice % 2 == 1:
                celda.fill = PatternFill('solid', fgColor=FILA_PAR)
        ws.row_dimensions[fila].height = 18

    fila_ultima = fila

    if totales:
        fila += 1
        for col, valor in totales.items():
            celda = ws.cell(row=fila, column=col, value=valor)
            celda.font = Font(bold=True, color=TINTA, size=11)
            celda.fill = PatternFill('solid', fgColor=NARANJA_SUAVE)
            celda.border = _borde()
            if col in columnas_moneda:
                celda.number_format = FORMATO_MONEDA
                celda.alignment = Alignment(
                    horizontal='right', vertical='center',
                )
            else:
                celda.alignment = Alignment(
                    horizontal='right' if col > 1 else 'left',
                    vertical='center',
                )
        fila_ultima = fila

    # Anchos de columna según el contenido.
    for col in range(1, len(encabezados) + 1):
        letra = get_column_letter(col)
        largo = len(str(encabezados[col - 1]))
        for fila_dato in ws.iter_rows(
            min_row=fila_encabezado + 1, max_row=fila_ultima,
            min_col=col, max_col=col,
        ):
            for celda in fila_dato:
                if celda.value is not None:
                    largo = max(largo, len(str(celda.value)))
        ws.column_dimensions[letra].width = min(max(12, largo + 3), 42)

    # Filtros, panel congelado e impresión.
    ws.auto_filter.ref = (
        f'A{fila_encabezado}:{get_column_letter(len(encabezados))}'
        f'{fila_ultima}'
    )
    ws.freeze_panes = f'A{fila_encabezado + 1}'
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    return fila_ultima


def _escribir_nota(ws, nota, n_cols, fila_ultima):
    if not nota:
        return
    fila = fila_ultima + 2
    ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=n_cols)
    celda = ws.cell(row=fila, column=1, value=nota)
    celda.font = Font(size=9, italic=True, color=GRIS)
    celda.alignment = Alignment(horizontal='left', vertical='center', indent=1)


def _hoja(ws, hoja):
    encabezados = hoja.get('encabezados', [])
    filas = hoja.get('filas', [])
    totales = hoja.get('totales')
    n_cols = _n_cols(encabezados, totales)
    titulo = hoja.get('titulo') or hoja.get('nombre', 'Reporte')
    subtitulo = hoja.get('subtitulo') or (
        'Generado el %s · Homero Pet Shop' % datetime.now().strftime('%d/%m/%Y %H:%M')
    )

    _escribir_encabezado(ws, titulo, subtitulo, n_cols)

    if not filas:
        fila = 4
        ws.merge_cells(
            start_row=fila, start_column=1, end_row=fila, end_column=n_cols,
        )
        celda = ws.cell(
            row=fila, column=1, value='Sin registros para mostrar.',
        )
        celda.font = Font(italic=True, color=GRIS)
        celda.alignment = Alignment(horizontal='center', vertical='center')
        return

    fila_ultima = _escribir_tabla(
        ws,
        encabezados,
        filas,
        columnas_moneda=hoja.get('moneda', ()),
        columnas_centro=hoja.get('centro', ()),
        totales=totales,
    )
    _escribir_nota(ws, hoja.get('nota'), n_cols, fila_ultima)


def _guardar(wb):
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def construir_libro(
    titulo, subtitulo, encabezados, filas, columnas_moneda=(),
    columnas_centro=(), totales=None, nota=None, nombre_hoja='Reporte',
):
    """Libro de una sola hoja."""
    wb = Workbook()
    ws = wb.active
    ws.title = str(nombre_hoja)[:31]
    _hoja(ws, {
        'nombre': nombre_hoja,
        'titulo': titulo,
        'subtitulo': subtitulo,
        'encabezados': encabezados,
        'filas': filas,
        'moneda': columnas_moneda,
        'centro': columnas_centro,
        'totales': totales,
        'nota': nota,
    })
    return _guardar(wb)


def construir_reporte(hojas):
    """Libro con varias hojas a partir de una lista de diccionarios."""
    wb = Workbook()
    for indice, hoja in enumerate(hojas):
        ws = wb.active if indice == 0 else wb.create_sheet()
        ws.title = str(hoja.get('nombre', 'Hoja%d' % (indice + 1)))[:31]
        _hoja(ws, hoja)
    return _guardar(wb)


# ===========================================================================
# Libros por módulo
# ===========================================================================

def libro_productos(productos):
    filas = [
        (
            p.id, p.nombre, p.categoria.nombre if p.categoria else '',
            float(p.precio or 0), float(p.costo or 0),
            p.stock, p.stock_minimo,
            float((p.precio or 0) * p.stock),
        )
        for p in productos
    ]
    total_stock = sum((p.stock or 0) for p in productos)
    total_valor = sum(float((p.precio or 0) * p.stock) for p in productos)
    return construir_libro(
        'Productos · Homero Pet Shop',
        'Catálogo de productos exportado desde el sistema',
        ['N.º', 'Producto', 'Categoría', 'Precio', 'Costo',
         'Existencias', 'Existencias mínimas', 'Valor en inventario'],
        filas,
        columnas_moneda=(4, 5, 8),
        columnas_centro=(1, 6, 7),
        totales={1: 'TOTALES', 6: total_stock, 8: total_valor},
        nota='Precios en pesos colombianos (COP).',
        nombre_hoja='Productos',
    )


def libro_clientes(clientes):
    filas = [
        (c.id, c.nombre, c.email, c.telefono or '', c.direccion or '')
        for c in clientes
    ]
    return construir_libro(
        'Clientes · Homero Pet Shop',
        'Directorio de clientes exportado desde el sistema',
        ['N.º', 'Nombre', 'Correo', 'Teléfono', 'Dirección'],
        filas,
        columnas_centro=(1,),
        totales={1: 'TOTALES', 2: len(filas)},
        nota='Total de clientes en la exportación.',
        nombre_hoja='Clientes',
    )


def libro_ventas(ventas):
    filas = [
        (
            v.id, v.cliente.nombre if v.cliente else 'Cliente general',
            v.created_at.strftime('%d/%m/%Y %H:%M') if v.created_at else '',
            v.estado, float(v.total or 0), float(v.descuento or 0),
            v.metodo_pago or '',
        )
        for v in ventas
    ]
    total = sum(float(v.total or 0) for v in ventas)
    descuento = sum(float(v.descuento or 0) for v in ventas)
    return construir_libro(
        'Ventas · Homero Pet Shop',
        'Registro de ventas exportado desde el sistema',
        ['N.º', 'Cliente', 'Fecha', 'Estado', 'Total', 'Descuento',
         'Método de pago'],
        filas,
        columnas_moneda=(5, 6),
        columnas_centro=(1, 4),
        totales={1: 'TOTALES', 5: total, 6: descuento},
        nota='Totales en pesos colombianos (COP).',
        nombre_hoja='Ventas',
    )


def libro_compras(compras):
    filas = [
        (
            c.id, c.proveedor or '', c.numero_factura or '',
            c.created_at.strftime('%d/%m/%Y %H:%M') if c.created_at else '',
            float(c.total or 0),
        )
        for c in compras
    ]
    total = sum(float(c.total or 0) for c in compras)
    return construir_libro(
        'Compras · Homero Pet Shop',
        'Registro de compras a proveedores',
        ['N.º', 'Proveedor', 'Factura', 'Fecha', 'Total'],
        filas,
        columnas_moneda=(5,),
        columnas_centro=(1,),
        totales={1: 'TOTALES', 5: total},
        nota='Totales en pesos colombianos (COP).',
        nombre_hoja='Compras',
    )


def libro_inventario(contexto):
    filas = []
    for item in contexto['filas']:
        producto = item['producto']
        filas.append((
            producto.id, producto.nombre,
            producto.categoria.nombre if producto.categoria else '',
            producto.stock, producto.stock_minimo,
            float(producto.precio or 0), float(producto.costo or 0),
            float(item['valor']), item['nivel'],
        ))
    total_stock = sum(item['producto'].stock for item in contexto['filas'])
    return construir_libro(
        'Inventario · Homero Pet Shop',
        'Valorización de inventario · %s producto(s)'
        % len(contexto['filas']),
        ['N.º', 'Producto', 'Categoría', 'Existencias', 'Mínimo',
         'Precio', 'Costo', 'Valor', 'Nivel'],
        filas,
        columnas_moneda=(6, 7, 8),
        columnas_centro=(1, 4, 5, 9),
        totales={1: 'TOTALES', 4: total_stock,
                 8: float(contexto['valor_total'])},
        nota='Valor calculado a precio de venta actual. COP.',
        nombre_hoja='Inventario',
    )


def libro_reporte_clientes(contexto):
    filas = []
    for item in contexto['filas']:
        cliente = item['cliente']
        filas.append((
            cliente.id, cliente.nombre, cliente.email,
            cliente.telefono or '', item['compras'],
            float(item['total'] or 0), round(float(item['ticket'] or 0), 2),
            item['ultima'].strftime('%d/%m/%Y') if item['ultima'] else '',
        ))
    return construir_libro(
        'Reporte de clientes · Homero Pet Shop',
        'Frecuencia y valor de compra por cliente',
        ['N.º', 'Cliente', 'Correo', 'Teléfono', 'Compras',
         'Total comprado', 'Compra promedio', 'Última compra'],
        filas,
        columnas_moneda=(6, 7),
        columnas_centro=(1, 5, 8),
        totales={1: 'TOTALES', 5: sum(f['compras'] for f in contexto['filas']),
                 6: float(contexto['total_global'])},
        nota='Reporte generado desde el módulo de reportes.',
        nombre_hoja='Clientes',
    )


def libro_reporte_ventas(contexto):
    resumen = [
        ('Periodo', contexto.get('etiqueta', '')),
        ('Desde', contexto.get('desde') or '—'),
        ('Hasta', contexto.get('hasta') or '—'),
        ('Cantidad de ventas', contexto.get('cantidad_ventas', 0)),
        ('Total vendido', float(contexto.get('total_ventas') or 0)),
        ('Total compras', float(contexto.get('total_compras') or 0)),
        ('Utilidad', float(contexto.get('utilidad') or 0)),
        ('Compra promedio', float(contexto.get('ticket_promedio') or 0)),
        ('Productos agotados', contexto.get('productos_agotados', 0)),
        ('Productos bajo stock', contexto.get('productos_bajo_stock', 0)),
    ]

    por_dia = [
        (
            fila['dia'].strftime('%d/%m/%Y') if fila.get('dia') else '',
            fila.get('cantidad', 0), float(fila.get('total') or 0),
        )
        for fila in contexto.get('por_dia', [])
    ]

    top_productos = [
        (
            fila.get('producto__nombre', ''), fila.get('unidades', 0),
            float(fila.get('ingreso') or 0),
        )
        for fila in contexto.get('top_productos', [])
    ]

    top_clientes = [
        (
            fila.get('cliente__nombre', ''), fila.get('compras', 0),
            float(fila.get('total') or 0),
        )
        for fila in contexto.get('top_clientes', [])
    ]

    return construir_reporte([
        {
            'nombre': 'Resumen',
            'titulo': 'Reporte de ventas · Resumen ejecutivo',
            'subtitulo': 'Indicadores del periodo %s' % contexto.get('etiqueta', ''),
            'encabezados': ['Métrica', 'Valor'],
            'filas': resumen,
            'moneda': (2,),
        },
        {
            'nombre': 'Ventas por día',
            'titulo': 'Ventas por día',
            'subtitulo': 'Evolución diaria del periodo',
            'encabezados': ['Fecha', 'Ventas', 'Ingresos'],
            'filas': por_dia,
            'moneda': (3,),
            'centro': (2,),
        },
        {
            'nombre': 'Más vendidos',
            'titulo': 'Productos más vendidos',
            'subtitulo': 'Cinco productos con mayor ingreso',
            'encabezados': ['Producto', 'Unidades', 'Ingreso'],
            'filas': top_productos,
            'moneda': (3,),
            'centro': (2,),
        },
        {
            'nombre': 'Mejores clientes',
            'titulo': 'Mejores clientes',
            'subtitulo': 'Cinco clientes con mayor valor comprado',
            'encabezados': ['Cliente', 'Compras', 'Total'],
            'filas': top_clientes,
            'moneda': (3,),
            'centro': (2,),
        },
    ])
