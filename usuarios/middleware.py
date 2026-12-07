"""Middleware de cabeceras de caché para páginas autenticadas.

Evita que el navegador muestre páginas privadas desde su caché al usar
el botón «Atrás» después de cerrar sesión.
"""


class NoCacheHtmlMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        content_type = response.get('Content-Type', '')
        if content_type.startswith('text/html'):
            response['Cache-Control'] = (
                'no-store, no-cache, must-revalidate, max-age=0'
            )
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'

        return response
