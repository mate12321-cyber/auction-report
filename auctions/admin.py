from django.contrib import admin
from .models import TargetRegion, AuctionCase, Tenant, ScheduleHistory, RegistryRecord


@admin.register(TargetRegion)
class TargetRegionAdmin(admin.ModelAdmin):
    list_display = ('court_name', 'court_code', 'sido', 'sigungu', 'lawd_cd', 'is_active', 'last_crawled_at')
    list_filter = ('is_active', 'sido', 'court_name')
    list_editable = ('is_active',)
    search_fields = ('court_name', 'sido', 'sigungu', 'lawd_cd')


class TenantInline(admin.TabularInline):
    model = Tenant
    extra = 0


class ScheduleHistoryInline(admin.TabularInline):
    model = ScheduleHistory
    extra = 0


class RegistryRecordInline(admin.TabularInline):
    model = RegistryRecord
    extra = 0


@admin.register(AuctionCase)
class AuctionCaseAdmin(admin.ModelAdmin):
    list_display = (
        'case_no',
        'item_no',
        'region',
        'category',
        'appraisal_price',
        'land_appraisal_price',
        'bldg_appraisal_price',
        'min_price',
        'fail_count',
        'has_assumed_right',
        'status',
    )
    list_filter = ('status', 'category', 'has_assumed_right', 'region')
    search_fields = ('case_no', 'property__road_addr', 'property__bldg_name')
    inlines = [TenantInline, ScheduleHistoryInline, RegistryRecordInline]


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ('case', 'name', 'occupied_part', 'move_in_date', 'fixed_date', 'dividend_req_date', 'deposit', 'monthly_rent', 'is_senior')
    list_filter = ('is_senior', 'usage')


@admin.register(ScheduleHistory)
class ScheduleHistoryAdmin(admin.ModelAdmin):
    list_display = ('case', 'round_no', 'auction_date', 'min_price', 'result', 'winning_price')


@admin.register(RegistryRecord)
class RegistryRecordAdmin(admin.ModelAdmin):
    list_display = ('case', 'section', 'receipt_date', 'right_type', 'holder', 'claim_amount', 'is_extinguished')
    list_filter = ('section', 'is_extinguished')
