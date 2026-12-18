from django.urls import path
from . import views

app_name = 'analysis'

urlpatterns = [
    path('cases/<int:case_id>/dividend/', views.simulate_dividend_view, name='simulate_dividend'),
    path('cases/<int:case_id>/registry-upload/', views.upload_registry_pdf_view, name='upload_registry_pdf'),
    path('cases/<int:case_id>/roi/', views.simulate_roi_api_view, name='simulate_roi'),
    path('cases/<int:case_id>/documents/<str:doc_type>/pdf/', views.court_document_pdf_view, name='court_document_pdf'),
    path('cases/<int:case_id>/fetch-court-original/', views.fetch_court_original_view, name='fetch_court_original'),
]
