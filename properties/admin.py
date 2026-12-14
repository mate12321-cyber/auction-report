from django.contrib import admin
from .models import Property, MarketPrice


class MarketPriceInline(admin.TabularInline):
    model = MarketPrice
    extra = 0


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = (
        'bldg_name',
        'road_addr',
        'lawd_cd',
        'building_type',
        'approval_year',
        'total_floors',
        'is_violated',
        'road_width_m',
        'road_ownership',
        'nearby_aging_rate',
        'location_grade',
    )
    list_filter = ('building_type', 'sido', 'sigungu', 'is_violated', 'road_ownership', 'location_grade')
    search_fields = ('road_addr', 'jibun_addr', 'bldg_name', 'lawd_cd', 'unique_addr_hash')
    inlines = [MarketPriceInline]


@admin.register(MarketPrice)
class MarketPriceAdmin(admin.ModelAdmin):
    list_display = (
        'property',
        'trade_type',
        'search_radius_m',
        'search_months',
        'avg_price',
        'min_price',
        'max_price',
        'sample_count',
        'updated_at',
    )
    list_filter = ('trade_type', 'is_expanded_search')
