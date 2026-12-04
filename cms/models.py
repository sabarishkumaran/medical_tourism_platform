from django.conf import settings
from django.db import models


class PageContent(models.Model):
    """Stores editable text and image blocks for public-facing templates."""

    PAGE_CHOICES = [
        ('home', 'Home Page'),
        ('about', 'About Us'),
        ('treatments', 'Treatments'),
        ('contact', 'Contact Us'),
    ]

    CONTENT_TYPE_CHOICES = [
        ('TEXT', 'Short Text'),
        ('TEXTAREA', 'Long Text'),
        ('IMAGE', 'Image'),
    ]

    page = models.CharField(max_length=50, choices=PAGE_CHOICES, db_index=True)
    section = models.CharField(max_length=100, default='General')
    key = models.SlugField(max_length=100, unique=True)
    label = models.CharField(max_length=150)
    content_type = models.CharField(max_length=20, choices=CONTENT_TYPE_CHOICES, default='TEXT')
    text_value = models.TextField(blank=True, default='')
    image = models.ImageField(upload_to='cms/', blank=True, null=True)
    image_url = models.URLField(max_length=500, blank=True, default='')
    default_value = models.TextField(blank=True, default='')
    order = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cms_updates',
    )

    class Meta:
        ordering = ['page', 'order', 'id']
        verbose_name = 'Page Content Block'
        verbose_name_plural = 'Page Content Blocks'

    def __str__(self):
        return f"[{self.get_page_display()}] {self.label} ({self.key})"

    def get_value(self):
        """Return the resolved text or image URL for template rendering."""
        if self.content_type == 'IMAGE':
            if self.image:
                try:
                    return self.image.url
                except ValueError:
                    pass
            return self.image_url
        return self.text_value if self.text_value else self.default_value
