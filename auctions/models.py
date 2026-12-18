import builtins
from django.db import models
from properties.models import Property


class TargetRegion(models.Model):
    court_code = models.CharField('관할 법원 코드', max_length=20, db_index=True)
    court_name = models.CharField('관할 법원명', max_length=60)
    sido = models.CharField('시도명', max_length=30, db_index=True)
    sigungu = models.CharField('시군구명', max_length=40, db_index=True)
    lawd_cd = models.CharField('법정동코드 앞 5자리', max_length=5, db_index=True)
    is_active = models.BooleanField('수집 활성화 여부', default=True, db_index=True)
    last_crawled_at = models.DateTimeField('마지막 수집일시', null=True, blank=True)

    class Meta:
        verbose_name = '수집 대상 지역'
        verbose_name_plural = '수집 대상 지역 목록'
        unique_together = [('court_code', 'lawd_cd')]
        ordering = ['sido', 'sigungu']

    def __str__(self) -> str:
        status = '활성' if self.is_active else '비활성'
        return f"[{self.court_name}] {self.sido} {self.sigungu} ({self.lawd_cd}) - {status}"


class AuctionCase(models.Model):
    CATEGORY_CHOICES = [
        ('APT', '아파트'),
        ('VILLA', '빌라(연립/다세대)'),
        ('MULTI_HOUSE', '다가구주택'),
        ('COMMERCIAL_HOUSE', '근린주택(상가주택)'),
    ]

    STATUS_CHOICES = [
        ('NEW', '신건'),
        ('IN_PROGRESS', '진행'),
        ('FAILED', '유찰'),
        ('SOLD', '매각(낙찰)'),
        ('CHANGED', '변경/연기'),
        ('WITHDRAWN', '취하/기각'),
    ]

    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name='auction_cases',
        verbose_name='대상 물건',
    )
    region = models.ForeignKey(
        TargetRegion,
        on_delete=models.PROTECT,
        related_name='auction_cases',
        verbose_name='관할 지역',
    )
    case_no = models.CharField('사건번호', max_length=40, db_index=True)
    item_no = models.IntegerField('물건번호', default=1)
    court_dept = models.CharField('담당계', max_length=40, blank=True, default='')
    category = models.CharField('용도 카테고리', max_length=30, choices=CATEGORY_CHOICES, db_index=True)

    # 감정가 분리 표기 (총 감정가 / 토지 감정가 / 건물 감정가)
    appraisal_price = models.BigIntegerField('총 감정가(원)', default=0)
    land_appraisal_price = models.BigIntegerField('토지 감정가(원)', default=0)
    bldg_appraisal_price = models.BigIntegerField('건물 감정가(원)', default=0)
    min_price = models.BigIntegerField('최저매각가격(원)', default=0)
    bid_deposit = models.BigIntegerField('입찰보증금(원)', default=0)
    fail_count = models.IntegerField('유찰횟수', default=0, db_index=True)
    next_auction_date = models.DateField('매각기일', null=True, blank=True, db_index=True)

    # 권리분석 및 물건명세서 주의사항
    earliest_right_date = models.DateField('최선순위 설정일자(말소기준권리일)', null=True, blank=True)
    earliest_right_desc = models.CharField('말소기준권리 요약', max_length=120, blank=True, default='')
    has_assumed_right = models.BooleanField('매수인 인수권리 유무', default=False, db_index=True)
    assumed_deposit = models.BigIntegerField('추정 인수 보증금 합계(원)', default=0)
    dividend_req_deadline = models.DateField('배당요구종기일', null=True, blank=True)

    spec_warnings = models.JSONField('매각물건명세서 주의사항 기록(JSON)', default=list, blank=True)
    survey_summary = models.TextField('현황조사서 요약', blank=True, default='')
    appraisal_summary = models.TextField('감정평가서 지형·도로·구조 요약', blank=True, default='')
    recent_documents = models.JSONField('문건/송달내역 요약(JSON)', default=list, blank=True)
    risk_flags = models.JSONField('위험 태그(Red Flags JSON)', default=list, blank=True)
    original_docs_meta = models.JSONField('수집된 법원 원본/상세 메타(JSON)', default=dict, blank=True)

    status = models.CharField('진행상태', max_length=20, choices=STATUS_CHOICES, default='NEW', db_index=True)
    is_notified = models.BooleanField('텔레그램 알림 발송 여부', default=False)
    created_at = models.DateTimeField('수집일시', auto_now_add=True)
    updated_at = models.DateTimeField('갱신일시', auto_now=True)

    class Meta:
        verbose_name = '경매 사건'
        verbose_name_plural = '경매 사건 목록'
        unique_together = [('region', 'case_no', 'item_no')]
        ordering = ['next_auction_date', '-updated_at']

    def __str__(self) -> str:
        return f"[{self.region.court_name}] {self.case_no} (물건 {self.item_no})"

    @builtins.property
    def is_risky(self) -> bool:
        return bool(
            self.has_assumed_right
            or self.property.is_violated
            or self.property.road_ownership != 'PUBLIC'
            or self.risk_flags
        )

    @builtins.property
    def min_price_ratio(self) -> float:
        if self.appraisal_price > 0:
            return round((self.min_price / self.appraisal_price) * 100, 1)
        return 0.0

    @builtins.property
    def land_appraisal_eok(self) -> str:
        return f"{self.land_appraisal_price / 100_000_000:.1f}억"

    @builtins.property
    def bldg_appraisal_eok(self) -> str:
        return f"{self.bldg_appraisal_price / 100_000_000:.1f}억"

    @builtins.property
    def total_appraisal_eok(self) -> str:
        return f"{self.appraisal_price / 100_000_000:.1f}억"

    @builtins.property
    def min_price_eok(self) -> str:
        return f"{self.min_price / 100_000_000:.2f}억"

    @builtins.property
    def official_vs_land_appraisal_ratio(self) -> float:
        if self.land_appraisal_price > 0 and self.property.official_land_price > 0:
            return round((self.property.official_land_price / self.land_appraisal_price) * 100, 1)
        return 0.0


def mask_korean_name(raw_name: str) -> str:
    """민감 개인정보 보호를 위한 임차인/개인 성명 마스킹 유틸리티"""
    if not raw_name:
        return '미상'
    clean = raw_name.strip()
    if any(corp in clean for corp in ['주식회사', '(주)', '은행', '신용협동조합', '새마을금고', '공사', '세무서', '구청', '시청', '보험', '캐피탈', '자산관리']):
        return clean
    if '*' in clean or '○' in clean:
        return clean
    if len(clean) == 2:
        return f"{clean[0]}*"
    if len(clean) >= 3:
        return f"{clean[0]}{'*' * (len(clean) - 2)}{clean[-1]}"
    return clean


class Tenant(models.Model):
    case = models.ForeignKey(
        AuctionCase,
        on_delete=models.CASCADE,
        related_name='tenants',
        verbose_name='경매 사건',
    )
    name = models.CharField('임차인명(마스킹)', max_length=60)
    occupied_part = models.CharField('점유부분', max_length=100, blank=True, default='건물 전체')
    usage = models.CharField('용도(주거/상가)', max_length=30, default='주거')
    move_in_date = models.DateField('전입신고일(사업자등록일)', null=True, blank=True)
    fixed_date = models.DateField('확정일자', null=True, blank=True)
    dividend_req_date = models.DateField('배당요구일', null=True, blank=True)
    deposit = models.BigIntegerField('보증금(원)', default=0)
    monthly_rent = models.BigIntegerField('월세(원)', default=0)
    is_senior = models.BooleanField('대항력(선순위) 여부', default=False)
    note = models.CharField('비고', max_length=200, blank=True, default='')

    class Meta:
        verbose_name = '임차인 현황'
        verbose_name_plural = '임차인 현황 목록'
        ordering = ['move_in_date', 'id']

    def save(self, *args, **kwargs):
        self.name = mask_korean_name(self.name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.case.case_no} - {self.name} ({self.occupied_part})"


class ScheduleHistory(models.Model):
    case = models.ForeignKey(
        AuctionCase,
        on_delete=models.CASCADE,
        related_name='schedules',
        verbose_name='경매 사건',
    )
    round_no = models.IntegerField('회차', default=1)
    auction_date = models.DateField('매각기일')
    min_price = models.BigIntegerField('최저매각가격(원)', default=0)
    result = models.CharField('진행결과', max_length=40, default='진행예정')
    winning_price = models.BigIntegerField('낙찰가액(원)', null=True, blank=True)

    class Meta:
        verbose_name = '기일 진행 내역'
        verbose_name_plural = '기일 진행 내역 목록'
        ordering = ['round_no', 'auction_date']

    def __str__(self) -> str:
        return f"{self.case.case_no} [{self.round_no}회차] {self.auction_date} ({self.result})"


class RegistryRecord(models.Model):
    SECTION_CHOICES = [
        ('GAP', '갑구(소유권에 관한 사항)'),
        ('EUL', '을구(소유권 이외의 권리)'),
    ]

    case = models.ForeignKey(
        AuctionCase,
        on_delete=models.CASCADE,
        related_name='registry_records',
        verbose_name='경매 사건',
    )
    section = models.CharField('구분(갑구/을구)', max_length=10, choices=SECTION_CHOICES, default='EUL')
    rank_no = models.CharField('순위번호', max_length=20, blank=True, default='')
    receipt_date = models.DateField('접수일자', null=True, blank=True)
    receipt_no = models.CharField('접수번호', max_length=40, blank=True, default='')
    right_type = models.CharField('권리종류', max_length=60)
    holder = models.CharField('권리자', max_length=100)
    claim_amount = models.BigIntegerField('채권최고액/청구금액(원)', default=0)
    is_extinguished = models.BooleanField('매각으로 소멸 여부(False면 인수)', default=True)
    is_base_right = models.BooleanField('말소기준권리 여부', default=False)
    note = models.CharField('비고', max_length=200, blank=True, default='')

    class Meta:
        verbose_name = '등기부 권리 내역'
        verbose_name_plural = '등기부 권리 내역 목록'
        ordering = ['receipt_date', 'id']

    def save(self, *args, **kwargs):
        self.holder = mask_korean_name(self.holder)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        status = '소멸' if self.is_extinguished else '인수'
        return f"[{self.get_section_display()}] {self.receipt_date} {self.right_type} - {self.holder} ({status})"
