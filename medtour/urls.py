"""
URL configuration for medtour project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
"""
"""
URL configuration for medtour project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.shortcuts import render
from legal import views as legal_views

def handler403(request, exception=None):
    return render(request, '403.html', {'message': exception}, status=403)

def handler404(request, exception=None):
    return render(request, '404.html', status=404)

urlpatterns = [
    path('admin/', admin.site.urls),
    path("__reload__/", include("django_browser_reload.urls")),
    path('', include('treatments.urls')),
    path('hospitals/', include('hospitals.urls')),
    path('inquiries/', include('inquiries.urls')),
    path('payments/', include('payments.urls')),
    path('accounts/', include('accounts.urls')),
    path('blog/', include('blog.urls')),
    path('newsletter/', include('newsletter.urls')),
    path('legal/', include('legal.urls')),
    path('cms/', include('cms.urls')),

    # Hospital & Provider Terms and Policies + Platform Role Disclaimer
    path('providers/terms/', legal_views.provider_terms, name='provider_terms'),
    path('providers/credentialing/', legal_views.provider_credentialing, name='provider_credentialing'),
    path('providers/payments/', legal_views.provider_payments, name='provider_payments'),
    path('providers/cancellations/', legal_views.provider_cancellations, name='provider_cancellations'),
    path('providers/patient-safety/', legal_views.provider_patient_safety, name='provider_patient_safety'),
    path('providers/data-protection/', legal_views.provider_data_protection, name='provider_data_protection'),
    path('providers/listing-standards/', legal_views.provider_listing_standards, name='provider_listing_standards'),
    path('providers/ethics/', legal_views.provider_ethics, name='provider_ethics'),
    path('providers/liability/', legal_views.provider_liability, name='provider_liability'),
    path('providers/disputes/', legal_views.provider_disputes, name='provider_disputes'),
    path('disclaimer/', legal_views.platform_disclaimer, name='platform_disclaimer'),
    
    # Error Page Previews
    path('403/', handler403, name='preview_403'),
    path('404/', handler404, name='preview_404'),
]

# Note: Django looks for these specific variables in the ROOT_URLCONF
# and uses them to render error pages when DEBUG=False.
handler403 = handler403
handler404 = handler404

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
