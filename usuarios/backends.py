import bcrypt

from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.hashers import check_password as django_check_password

from .models import Usuario


class UsuarioBackend(BaseBackend):

    def authenticate(self, request, username=None, password=None, **kwargs):
        email = kwargs.get('email', username)

        if not email or not password:
            return None

        try:
            usuario = Usuario.objects.select_related('rol').get(
                email=email.strip().lower()
            )
        except Usuario.DoesNotExist:
            return None

        contraseña_guardada = usuario.password

        if contraseña_guardada.startswith(('$2a$', '$2b$', '$2y$')):
            try:
                contraseña_valida = bcrypt.checkpw(
                    password.encode('utf-8'),
                    contraseña_guardada.encode('utf-8')
                )
            except ValueError:
                return None
        else:
            contraseña_valida = django_check_password(
                password,
                contraseña_guardada
            )

        if contraseña_valida:
            return usuario

        return None

    def get_user(self, user_id):
        try:
            return Usuario.objects.select_related('rol').get(pk=user_id)
        except Usuario.DoesNotExist:
            return None
