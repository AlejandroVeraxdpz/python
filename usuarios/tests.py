"""Pruebas de regresión del asistente Homero IA.

Ejecutar con la configuración de desarrollo/pruebas, por ejemplo:
    python manage.py test usuarios --settings=homero_settings
"""

from django.contrib.auth.hashers import make_password
from django.test import TestCase
from django.urls import reverse

from . import ai_engine
from .models import Categoria, ConversacionIA, MensajeIA, Producto, Rol, Usuario


class BaseIATestCase(TestCase):
    def setUp(self):
        self.rol_admin = Rol.objects.create(name='admin')
        self.rol_vendedor = Rol.objects.create(name='vendedor')
        self.admin = Usuario.objects.create(
            name='Admin Pruebas',
            email='admin@example.com',
            password=make_password('123'),
            rol=self.rol_admin,
        )
        self.vendedor = Usuario.objects.create(
            name='Vendedor Pruebas',
            email='vendedor@example.com',
            password=make_password('123'),
            rol=self.rol_vendedor,
        )

    def iniciar_sesion(self, usuario):
        """Inicia sesión sin disparar user_logged_in (last_login inexistente)."""
        sesion = self.client.session
        sesion['_auth_user_id'] = str(usuario.pk)
        sesion['_auth_user_backend'] = 'usuarios.backends.UsuarioBackend'
        sesion['_auth_user_hash'] = usuario.get_session_auth_hash()
        sesion.save()


class EnrutamientoIATests(BaseIATestCase):
    def test_recomendacion_de_mascota_no_cae_en_inventario(self):
        resultado = ai_engine.responder(
            'dame una recomendacion para un perro con sobrepeso'
        )
        texto = resultado['respuesta'].lower()
        self.assertIn('control de peso', texto)
        self.assertNotIn('reposicion', texto)
        self.assertNotIn('reposición', texto)

    def test_producto_inexistente_no_llama_al_modelo(self):
        resultado = ai_engine.responder('cuanto cuesta el alimento para perro')
        self.assertIn('ese producto', resultado['respuesta'])

    def test_catalogo_vacio_responde_con_estado_claro(self):
        resultado = ai_engine.responder('que productos hay')
        self.assertIn('no hay productos registrados', resultado['respuesta'])

    def test_lista_de_productos_con_catalogo(self):
        categoria = Categoria.objects.create(nombre='Alimentos')
        Producto.objects.create(
            nombre='Alimento premium',
            precio=45000,
            stock=10,
            categoria=categoria,
        )
        resultado = ai_engine.responder('que productos hay')
        self.assertIn('Alimento premium', resultado['respuesta'])


class HistorialIATests(BaseIATestCase):
    def setUp(self):
        super().setUp()
        self.conversacion = ConversacionIA.objects.create(
            usuario=self.admin, titulo='Conversación de prueba'
        )
        MensajeIA.objects.create(
            usuario=self.admin,
            conversacion=self.conversacion,
            rol='usuario',
            mensaje='Hola',
        )

    def test_abrir_conversacion_activa_la_sesion(self):
        self.iniciar_sesion(self.admin)
        respuesta = self.client.post(
            reverse('ia_conversacion_abrir', args=[self.conversacion.pk])
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            self.client.session.get('ia_conversacion_id'),
            self.conversacion.pk,
        )

    def test_no_se_puede_abrir_conversacion_de_otro_usuario(self):
        self.iniciar_sesion(self.vendedor)
        respuesta = self.client.post(
            reverse('ia_conversacion_abrir', args=[self.conversacion.pk])
        )
        self.assertEqual(respuesta.status_code, 404)

    def test_limpiar_no_borra_la_conversacion_guardada(self):
        self.iniciar_sesion(self.admin)
        sesion = self.client.session
        sesion['ia_conversacion_id'] = self.conversacion.pk
        sesion.save()

        respuesta = self.client.post(reverse('ia_limpiar'))

        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(
            ConversacionIA.objects.filter(pk=self.conversacion.pk).exists()
        )
        self.assertNotIn('ia_conversacion_id', self.client.session)

    def test_detalle_filtra_por_usuario(self):
        self.iniciar_sesion(self.vendedor)
        respuesta = self.client.get(
            reverse('ia_conversacion_detalle', args=[self.conversacion.pk])
        )
        self.assertEqual(respuesta.status_code, 404)


class EndpointsIATests(BaseIATestCase):
    def test_chat_exige_autenticacion(self):
        respuesta = self.client.post(
            reverse('ia_chat'),
            data='{"mensaje": "hola"}',
            content_type='application/json',
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn(reverse('login'), respuesta['Location'])

    def test_estado_responde_sin_romper_si_ollama_no_esta(self):
        self.iniciar_sesion(self.admin)
        respuesta = self.client.get(reverse('ia_estado'))
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertTrue(datos['ok'])
        self.assertIn(datos['estado'], ('listo', 'sin_modelo', 'reglas'))

    def test_feedback_solo_afecta_mensajes_propios(self):
        mensaje = MensajeIA.objects.create(
            usuario=self.admin,
            rol='ia',
            mensaje='Respuesta',
        )
        self.iniciar_sesion(self.vendedor)
        respuesta = self.client.post(
            reverse('ia_feedback'),
            data='{"mensaje_id": %d, "feedback": 1}' % mensaje.pk,
            content_type='application/json',
        )
        self.assertEqual(respuesta.status_code, 404)

        mensaje.refresh_from_db()
        self.assertIsNone(mensaje.feedback)

    def test_facturar_rechaza_metodos_get(self):
        self.iniciar_sesion(self.admin)
        respuesta = self.client.get(reverse('ia_facturar'))
        self.assertEqual(respuesta.status_code, 405)

    def test_facturar_exige_administrador(self):
        self.iniciar_sesion(self.vendedor)
        respuesta = self.client.post(reverse('ia_facturar'))
        self.assertEqual(respuesta.status_code, 403)
