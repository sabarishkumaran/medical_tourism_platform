from django.urls import path
from . import views

urlpatterns = [
    path('page-editor/', views.page_editor, name='cms_page_editor'),
]
