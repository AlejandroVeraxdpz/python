from django.contrib import admin

from .models import AIConfig, ConversacionIA, MensajeIA


@admin.register(ConversacionIA)
class ConversacionIAAdmin(admin.ModelAdmin):
    list_display = ('id', 'titulo', 'usuario', 'created_at', 'updated_at')
    search_fields = ('titulo', 'usuario__email')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(MensajeIA)
class MensajeIAAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'rol', 'intencion', 'usuario', 'feedback',
        'confianza', 'latencia_ms', 'created_at',
    )
    list_filter = ('rol', 'intencion', 'feedback')
    search_fields = ('mensaje', 'usuario__email')
    readonly_fields = ('created_at',)


@admin.register(AIConfig)
class AIConfigAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'habilitado', 'usar_clasificador', 'pulir_respuestas',
        'modelo', 'timeout_segundos', 'actualizado_en',
    )
    readonly_fields = ('creado_en', 'actualizado_en')
