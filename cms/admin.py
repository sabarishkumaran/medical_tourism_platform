from django.contrib import admin
from .models import PageContent


@admin.register(PageContent)
class PageContentAdmin(admin.ModelAdmin):
    list_display = ('label', 'key', 'page', 'section', 'content_type', 'order', 'updated_at')
    list_filter = ('page', 'content_type', 'section')
    search_fields = ('label', 'key', 'text_value', 'section')
    ordering = ('page', 'order', 'id')
