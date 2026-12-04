from django.core.management.base import BaseCommand
from cms.seed_data import ensure_default_cms_content
from cms.context_processors import invalidate_cms_cache


class Command(BaseCommand):
    help = 'Seed default editable page content and image blocks for public templates.'

    def handle(self, *args, **options):
        created = ensure_default_cms_content()
        invalidate_cms_cache()
        self.stdout.write(self.style.SUCCESS(f'CMS seed complete. Created {created} new content blocks.'))
