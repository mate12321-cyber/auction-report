from django.contrib import admin
from .models import AlertRule


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'max_price_ratio',
        'allow_senior_tenant',
        'allow_violated',
        'min_location_grade',
        'is_active',
    )
    list_filter = ('is_active', 'min_location_grade')
    list_editable = ('is_active',)
