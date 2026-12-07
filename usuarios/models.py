
from django.db import models


class Categoria(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'categorias'

    def __str__(self):
        return self.nombre


class Cliente(models.Model):
    nombre = models.CharField(max_length=150)
    email = models.EmailField(max_length=255, unique=True)
    telefono = models.CharField(max_length=20, null=True, blank=True)
    direccion = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'clientes'

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    nombre = models.CharField(max_length=150)
    descripcion = models.CharField(max_length=500, null=True, blank=True)
    precio = models.DecimalField(max_digits=10, decimal_places=2)
    costo = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Costo de compra. Se usa para calcular la utilidad.'
    )
    stock = models.IntegerField()
    stock_minimo = models.PositiveIntegerField(
        default=5,
        help_text='Cantidad mínima antes de generar alerta de reposición.'
    )
    lead_time_dias = models.PositiveIntegerField(
        default=7,
        help_text='Días que tarda el proveedor en entregar el producto.'
    )
    imagen_url = models.CharField(max_length=500, null=True, blank=True)
    categoria = models.ForeignKey(
        Categoria,
        on_delete=models.PROTECT,
        related_name='productos'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'productos'

    def __str__(self):
        return self.nombre


class Venta(models.Model):
    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name='ventas'
    )
    total = models.DecimalField(max_digits=10, decimal_places=2)
    descuento = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    metodo_pago = models.CharField(max_length=30, default='efectivo')
    estado = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ventas'

    def __str__(self):
        return f'Venta {self.id}'


class DetalleVenta(models.Model):
    venta = models.ForeignKey(
        Venta,
        on_delete=models.CASCADE,
        related_name='detalles'
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        related_name='detalles_venta'
    )
    cantidad = models.IntegerField()
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = 'detalle_ventas'

    def __str__(self):
        return f'Detalle de venta {self.venta_id}'


class Rol(models.Model):
    name = models.CharField(max_length=50, unique=True)

    class Meta:
        db_table = 'roles'

    def __str__(self):
        return self.name.capitalize()

    def nombre_capitalizado(self):
        if not self.name:
            return ''
        return self.name[0].upper() + self.name[1:]



class Usuario(models.Model):
    name = models.CharField(max_length=255)
    email = models.EmailField(max_length=255, unique=True)
    password = models.CharField(max_length=255)

    rol = models.ForeignKey(
        Rol,
        on_delete=models.PROTECT,
        db_column='role_id',
        related_name='usuarios'
    )

    email_verified_at = models.DateTimeField(null=True, blank=True)
    remember_token = models.CharField(max_length=100, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'users'

    def __str__(self):
        return self.name

    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    @property
    def is_active(self):
        return True

    def get_session_auth_hash(self):
        from django.conf import settings
        from django.utils.crypto import salted_hmac

        return salted_hmac(
            'django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash',
            self.password,
            secret=settings.SECRET_KEY,
            algorithm='sha256'
        ).hexdigest()

    def es_administrador(self):
        return self.rol is not None and self.rol.name.lower() == 'admin'



class PasswordResetToken(models.Model):
    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.CASCADE,
        db_column='user_id',
        related_name='password_reset_tokens'
    )

    token = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'password_reset_tokens'

    def __str__(self):
        return self.token

class Compra(models.Model):
    proveedor = models.CharField(max_length=150, null=True, blank=True)
    numero_factura = models.CharField(max_length=100, null=True, blank=True)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'compras'

    def __str__(self):
        return f'Compra {self.id}'


class DetalleCompra(models.Model):
    compra = models.ForeignKey(
        Compra,
        on_delete=models.CASCADE,
        related_name='detalles'
    )

    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        related_name='detalles_compra'
    )

    cantidad = models.PositiveIntegerField()
    precio_compra = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        db_table = 'detalle_compras'

    def __str__(self):
        return f'Detalle de compra {self.compra_id}'


class AccionIA(models.Model):
    """Registro de auditoria de las acciones ejecutadas por Homero IA."""

    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column='user_id',
        related_name='acciones_ia'
    )

    tipo = models.CharField(max_length=50)
    resumen = models.CharField(max_length=255)
    entidad = models.CharField(max_length=50, blank=True, default='')
    entidad_id = models.IntegerField(null=True, blank=True)

    datos_antes = models.JSONField(null=True, blank=True)
    datos_despues = models.JSONField(null=True, blank=True)

    reversible = models.BooleanField(default=False)
    deshecha = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'acciones_ia'
        ordering = ['-id']

    def __str__(self):
        return f'{self.tipo}: {self.resumen}'


class ConversacionIA(models.Model):
    """Conversación persistente del asistente Homero IA."""

    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column='user_id',
        related_name='conversaciones_ia'
    )
    titulo = models.CharField(max_length=200, default='Nueva conversación')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'conversaciones_ia'
        ordering = ['-updated_at']

    def __str__(self):
        return self.titulo


class MensajeIA(models.Model):
    """Mensajes del asistente, útiles para auditoría, métricas y mejora."""

    ROL_CHOICES = [
        ('usuario', 'Usuario'),
        ('ia', 'Homero IA'),
    ]

    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column='user_id',
        related_name='mensajes_ia'
    )
    conversacion = models.ForeignKey(
        ConversacionIA,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='mensajes'
    )

    mensaje = models.TextField()
    intencion = models.CharField(max_length=50, blank=True, default='')
    entendido = models.BooleanField(default=True)

    rol = models.CharField(max_length=10, choices=ROL_CHOICES, default='usuario')
    respuesta = models.TextField(null=True, blank=True)
    confianza = models.FloatField(null=True, blank=True)
    latencia_ms = models.PositiveIntegerField(null=True, blank=True)
    modelo = models.CharField(max_length=100, blank=True, default='')
    feedback = models.SmallIntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mensajes_ia'
        ordering = ['-id']

    def __str__(self):
        return self.mensaje[:60]


class AIConfig(models.Model):
    """Configuración editable del asistente (singleton)."""

    habilitado = models.BooleanField(default=True)
    usar_clasificador = models.BooleanField(default=True)
    pulir_respuestas = models.BooleanField(default=False)

    modelo = models.CharField(max_length=100, default='qwen2.5:3b')
    temperatura = models.FloatField(default=0.1)
    max_tokens = models.PositiveIntegerField(default=250)
    timeout_segundos = models.PositiveIntegerField(default=60)

    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ai_config'
        verbose_name = 'Configuración Homero IA'
        verbose_name_plural = 'Configuración Homero IA'

    def __str__(self):
        return 'Configuración Homero IA'

    @classmethod
    def cargar(cls):
        """Devuelve la única fila de configuración, creándola si hace falta."""
        config, _ = cls.objects.get_or_create(pk=1)
        return config