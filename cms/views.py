from collections import OrderedDict
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import redirect, render
from django.urls import reverse

from .context_processors import invalidate_cms_cache
from .models import PageContent
from .seed_data import ensure_default_cms_content

PAGE_URL_MAP = {
    'home': 'home',
    'about': 'about',
    'treatments': 'treatments',
    'contact': 'contact',
}


@login_required
def page_editor(request):
    """Admin/Coordinator UI for editing public template text and images."""
    if not (request.user.role in ['ADMIN', 'COORDINATOR'] or request.user.is_superuser):
        messages.error(request, 'Access denied. Admin or Coordinator permissions required.')
        return redirect('home')

    # Self-heal if database hasn't been seeded yet
    if not PageContent.objects.exists():
        ensure_default_cms_content()
        invalidate_cms_cache()

    valid_pages = [choice[0] for choice in PageContent.PAGE_CHOICES]
    active_page = request.GET.get('page', 'home')
    if active_page not in valid_pages:
        active_page = 'home'

    items = PageContent.objects.filter(page=active_page).order_by('order', 'id')

    if request.method == 'POST':
        action = request.POST.get('action', 'save_page')
        post_page = request.POST.get('page', active_page)
        if post_page in valid_pages:
            active_page = post_page
            items = PageContent.objects.filter(page=active_page).order_by('order', 'id')

        if action == 'reset_page':
            for item in items:
                if item.content_type == 'IMAGE':
                    item.image = None
                    item.image_url = item.default_value
                else:
                    item.text_value = item.default_value
                item.updated_by = request.user
                item.save()
            invalidate_cms_cache()
            messages.success(request, f"Reset '{dict(PageContent.PAGE_CHOICES).get(active_page)}' content to defaults.")
            return redirect(f"{reverse('cms_page_editor')}?page={active_page}")

        # Save all blocks for the active page
        updated_count = 0
        for item in items:
            changed = False
            if item.content_type == 'IMAGE':
                if request.POST.get(f'reset_image_{item.id}') == '1':
                    item.image = None
                    item.image_url = ''
                    changed = True
                else:
                    if request.POST.get(f'clear_upload_{item.id}') == '1' and item.image:
                        item.image = None
                        changed = True

                    uploaded = request.FILES.get(f'image_file_{item.id}')
                    if uploaded:
                        item.image = uploaded
                        changed = True

                    new_url = request.POST.get(f'image_url_{item.id}', '').strip()
                    if new_url != item.image_url:
                        item.image_url = new_url
                        changed = True
            else:
                new_text = request.POST.get(f'text_{item.id}', '')
                if new_text != item.text_value:
                    item.text_value = new_text
                    changed = True

            if changed:
                item.updated_by = request.user
                item.save()
                updated_count += 1

        invalidate_cms_cache()
        if updated_count > 0:
            messages.success(
                request,
                f"Saved {updated_count} updated block(s) for '{dict(PageContent.PAGE_CHOICES).get(active_page)}'.",
            )
        else:
            messages.info(request, 'No changes detected.')
        return redirect(f"{reverse('cms_page_editor')}?page={active_page}")

    # Group items by section preserving order
    sections = OrderedDict()
    for item in items:
        sections.setdefault(item.section, []).append(item)

    counts_qs = PageContent.objects.values('page').annotate(total=Count('id'))
    page_counts = {row['page']: row['total'] for row in counts_qs}

    page_tabs = [
        {
            'slug': slug,
            'label': label,
            'count': page_counts.get(slug, 0),
            'active': slug == active_page,
        }
        for slug, label in PageContent.PAGE_CHOICES
    ]

    preview_url_name = PAGE_URL_MAP.get(active_page, 'home')

    context = {
        'active_page': active_page,
        'active_page_label': dict(PageContent.PAGE_CHOICES).get(active_page),
        'page_tabs': page_tabs,
        'sections': sections,
        'preview_url': reverse(preview_url_name),
    }
    return render(request, 'cms/page_editor.html', context)
