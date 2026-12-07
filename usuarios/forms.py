
import re

from django import forms
from django.contrib.auth.hashers import make_password
from .models import (
    Categoria,
    Cliente,
    Producto,
    Venta,
    DetalleVenta,
    Rol,
    Usuario,
    Compra,
    DetalleCompra
)


def validar_password(password):
    """Contraseña segura: mínimo 8 caracteres."""
    if password is not None and len(password) < 8:
        raise forms.ValidationError(
            'La contraseña debe tener al menos 8 caracteres.'
        )
    return password


def limpiar_telefono_co(telefono):
    """Normaliza y valida un teléfono colombiano de 10 dígitos."""
    if not telefono:
        return telefono

    limpio = re.sub(r'[\s().-]', '', str(telefono).strip())

    if limpio.startswith('+'):
        limpio = limpio[1:]

    if limpio.startswith('57') and len(limpio) == 12:
        limpio = limpio[2:]

    if not limpio.isdigit() or len(limpio) != 10:
        raise forms.ValidationError(
            'El teléfono debe tener 10 dígitos (formato colombiano). '
            'Ejemplo: 310 2326494.'
        )

    return limpio


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre', 'descripcion']
        labels = {
            'nombre': 'Nombre',
            'descripcion': 'Descripción',
        }


class ProductoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = [
            'nombre',
            'descripcion',
            'precio',
            'costo',
            'stock',
            'stock_minimo',
            'lead_time_dias',
            'imagen_url',
            'categoria'
        ]
        labels = {
            'nombre': 'Nombre',
            'descripcion': 'Descripción',
            'precio': 'Precio',
            'costo': 'Costo',
            'stock': 'Existencias',
            'stock_minimo': 'Existencias mínimas',
            'lead_time_dias': 'Días de entrega del proveedor',
            'imagen_url': 'Imagen (URL)',
            'categoria': 'Categoría',
        }
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 3}),
            'precio': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
            'costo': forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
            'stock': forms.NumberInput(attrs={'min': '0'}),
            'stock_minimo': forms.NumberInput(attrs={'min': '0'}),
            'lead_time_dias': forms.NumberInput(attrs={'min': '0'}),
        }

    def clean_precio(self):
        precio = self.cleaned_data['precio']
        if precio <= 0:
            raise forms.ValidationError('El precio debe ser mayor que cero.')
        return precio

    def clean_stock(self):
        stock = self.cleaned_data['stock']
        if stock < 0:
            raise forms.ValidationError('Las existencias no pueden ser negativas.')
        return stock


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ['nombre', 'email', 'telefono', 'direccion']
        labels = {
            'nombre': 'Nombre',
            'email': 'Correo electrónico',
            'telefono': 'Teléfono',
            'direccion': 'Dirección',
        }

    def clean_telefono(self):
        return limpiar_telefono_co(self.cleaned_data.get('telefono'))


class RolForm(forms.ModelForm):
    class Meta:
        model = Rol
        fields = ['name']
        labels = {
            'name': 'Nombre del rol',
        }


class UsuarioForm(forms.ModelForm):
    password = forms.CharField(
        label='Contraseña',
        widget=forms.PasswordInput(),
        required=True
    )

    class Meta:
        model = Usuario
        fields = ['name', 'email', 'password', 'rol']
        labels = {
            'name': 'Nombre',
            'email': 'Correo electrónico',
            'rol': 'Rol',
        }

    def clean_password(self):
        return validar_password(self.cleaned_data.get('password'))

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.password = make_password(
            self.cleaned_data['password']
        )

        if commit:
            usuario.save()

        return usuario


class UsuarioEditarForm(forms.ModelForm):
    password = forms.CharField(
        label='Nueva contraseña',
        widget=forms.PasswordInput(),
        required=False
    )

    class Meta:
        model = Usuario
        fields = ['name', 'email', 'rol']
        labels = {
            'name': 'Nombre',
            'email': 'Correo electrónico',
            'rol': 'Rol',
        }

    def clean_password(self):
        return validar_password(self.cleaned_data.get('password'))

    def save(self, commit=True):
        usuario = super().save(commit=False)
        password = self.cleaned_data.get('password')

        if password:
            usuario.password = make_password(password)

        if commit:
            usuario.save()

        return usuario


class VentaForm(forms.ModelForm):
    class Meta:
        model = Venta
        fields = ['cliente', 'estado', 'metodo_pago', 'descuento']
        labels = {
            'cliente': 'Cliente',
            'estado': 'Estado',
            'metodo_pago': 'Método de pago',
            'descuento': 'Descuento',
        }
        widgets = {
            'descuento': forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
        }

    def clean_descuento(self):
        descuento = self.cleaned_data.get('descuento') or 0
        if descuento < 0:
            raise forms.ValidationError('El descuento no puede ser negativo.')
        return descuento


class DetalleVentaForm(forms.ModelForm):
    class Meta:
        model = DetalleVenta
        fields = ['producto', 'cantidad']
        labels = {
            'producto': 'Producto',
            'cantidad': 'Cantidad',
        }

    def clean_cantidad(self):
        cantidad = self.cleaned_data['cantidad']

        if cantidad <= 0:
            raise forms.ValidationError(
                'La cantidad debe ser mayor que cero.'
            )

        return cantidad

class CompraForm(forms.ModelForm):
    class Meta:
        model = Compra
        fields = ['proveedor', 'numero_factura']
        labels = {
            'proveedor': 'Proveedor',
            'numero_factura': 'Número de factura',
        }



class DetalleCompraForm(forms.ModelForm):
    categoria = forms.ModelChoiceField(
        queryset=Categoria.objects.all().order_by('nombre'),
        label='Categoría',
        required=True
    )

    class Meta:
        model = DetalleCompra
        fields = ['producto', 'cantidad', 'precio_compra']
        labels = {
            'producto': 'Producto',
            'cantidad': 'Cantidad',
            'precio_compra': 'Precio de compra',
        }
        widgets = {
            'cantidad': forms.NumberInput(attrs={'min': '1'}),
            'precio_compra': forms.NumberInput(attrs={
                'step': '0.01',
                'min': '0.01'
            }),
        }

    def __init__(self, *args, **kwargs):
        categoria_id = kwargs.pop('categoria_id', None)
        super().__init__(*args, **kwargs)

        self.fields['producto'].queryset = Producto.objects.none()

        if self.is_bound:
            categoria_id = self.data.get('categoria') or categoria_id

        if categoria_id:
            self.fields['categoria'].initial = categoria_id
            self.fields['producto'].queryset = Producto.objects.filter(
        categoria_id=categoria_id
        ).order_by('nombre')

    def clean_cantidad(self):
        cantidad = self.cleaned_data['cantidad']
        if cantidad <= 0:
            raise forms.ValidationError(
                'La cantidad debe ser mayor que cero.'
            )
        return cantidad

    def clean_precio_compra(self):
        precio = self.cleaned_data['precio_compra']
        if precio <= 0:
            raise forms.ValidationError(
                'El precio de compra debe ser mayor que cero.'
            )
        return precio
