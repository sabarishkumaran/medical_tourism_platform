from django.core.cache import cache
from .models import PageContent

CMS_CACHE_KEY = 'cms_page_content_map'


def get_cms_map():
    """Return a cached mapping of CMS keys to their resolved text or image URL."""
    cached = cache.get(CMS_CACHE_KEY)
    if cached is not None:
        return cached

    content_map = {}
    try:
        for item in PageContent.objects.all():
            content_map[item.key] = item.get_value()
        cache.set(CMS_CACHE_KEY, content_map, 300)
    except Exception:
        # Table may not exist yet before migrations are run
        return {}
    return content_map


def invalidate_cms_cache():
    cache.delete(CMS_CACHE_KEY)


def cms_content(request):
    """Context processor exposing all CMS content blocks as `cms.<key>`."""
    return {'cms': get_cms_map()}
