from django.urls import path
from . import views

app_name = 'dashboard'

urlpatterns = [
    path('', views.dashboard_index_view, name='index'),
    path('cases/<int:case_id>/report/', views.case_report_partial_view, name='case_report_partial'),
]
