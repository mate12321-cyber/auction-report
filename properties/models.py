import re
from django.db import models

PYEONG_DIVISOR = 3.3058
_UNIT_LABEL_RE = re.compile(
    r'(?:^|[\s,])'
    r'(?P<dong>(?:제?\d+|[가-하A-Za-z]|상가|관리|본관|별관|신관)동)?\s*'
    r'(?P<floor>(?:지하|지)?\d+층)?\s*'
    r'(?P<ho>(?:지하|지|B)?\d+(?:-\d+)?호)'
    r'(?=\s*(?:\(|$))'
)


class Property(models.Model):
    BUILDING_TYPE_CHOICES = [
        ('APT', '아파트'),
        ('VILLA', '빌라(연립/다세대)'),
        ('MULTI_HOUSE', '다가구주택'),
        ('COMMERCIAL_HOUSE', '근린주택(상가주택)'),
    ]

    ROAD_OWNERSHIP_CHOICES = [
        ('PUBLIC', '공도(국공유지)'),
        ('PRIVATE', '사도(개인소유/지분)'),
        ('LANDLOCKED', '맹지'),
        ('UNKNOWN', '미확인'),
    ]

    TERRAIN_SLOPE_CHOICES = [
        ('평지', '평지'),
        ('완경사', '완경사'),
        ('급경사/언덕', '급경사/언덕'),
    ]

    LOCATION_GRADE_CHOICES = [
        ('S', 'S등급'),
        ('A', 'A등급'),
        ('B', 'B등급'),
        ('C', 'C등급'),
    ]

    unique_addr_hash = models.CharField(
        '고유 주소 해시',
        max_length=64,
        unique=True,
        db_index=True,
        help_text='표준 법정동코드 + 정규화 주소 기반 SHA-256 해시',
    )
    sido = models.CharField('시도', max_length=30, db_index=True)
    sigungu = models.CharField('시군구', max_length=40, db_index=True)
    eupmyeondong = models.CharField('읍면동', max_length=40, blank=True, default='')
    lawd_cd = models.CharField('법정동코드(5자리)', max_length=10, db_index=True)
    full_bjdong_cd = models.CharField('전체 법정동코드(10자리)', max_length=10, blank=True, default='')
    road_addr = models.CharField('도로명주소', max_length=255)
    jibun_addr = models.CharField('지번주소', max_length=255, blank=True, default='')
    bldg_name = models.CharField('건물명', max_length=120, blank=True, default='')
    building_type = models.CharField(
        '물건 유형',
        max_length=30,
        choices=BUILDING_TYPE_CHOICES,
        default='APT',
        db_index=True,
    )

    # 면적 및 건물 기본 스펙
    land_area_m2 = models.FloatField('대지면적(㎡)', default=0.0)
    bldg_area_m2 = models.FloatField('건물연면적/전용면적(㎡)', default=0.0)
    approval_year = models.IntegerField('준공연도', null=True, blank=True)
    total_floors = models.IntegerField('총 지상층수', default=1)
    underground_floors = models.IntegerField('총 지하층수', default=0)
    has_elevator = models.BooleanField('엘리베이터 유무', null=True, blank=True)

    # 방 개수 요약 및 호실별 면적 JSON
    # room_summary 예: {"total": 10, "one_room": 5, "two_room": 3, "three_room": 2, "commercial": 0}
    room_summary = models.JSONField('방 개수 요약(JSON)', default=dict, blank=True)
    # room_details 예: [{"unit": "101호", "floor": "1층", "room_type": "원룸", "area_m2": 26.4, "area_pyeong": 7.99}]
    room_details = models.JSONField('호실별 면적 내역(JSON)', default=list, blank=True)

    is_violated = models.BooleanField('위반건축물 여부', default=False, db_index=True)
    violation_detail = models.CharField('위반건축물 내역', max_length=255, blank=True, default='')

    # 공시지가 및 지형·도로·도시계획
    official_land_price = models.BigIntegerField('총 개별공시지가(원)', default=0)
    official_land_price_per_m2 = models.BigIntegerField('㎡당 개별공시지가(원)', default=0)
    terrain_slope = models.CharField('지형(고저)', max_length=30, choices=TERRAIN_SLOPE_CHOICES, default='평지')
    land_shape = models.CharField('필지 형상', max_length=40, default='정방형')
    road_width_m = models.FloatField('접도 폭(m)', default=0.0)
    road_ownership = models.CharField(
        '공도/사도 구분',
        max_length=20,
        choices=ROAD_OWNERSHIP_CHOICES,
        default='PUBLIC',
    )
    redevelopment_zone = models.CharField(
        '정비구역(재개발/재건축/모아타운) 여부',
        max_length=100,
        blank=True,
        default='해당없음',
    )
    is_redevelopment_area = models.BooleanField('정비구역 지정 여부', default=False)
    nearby_aging_rate = models.FloatField('주변 500m 노후도(%)', default=0.0)

    # 교통 및 POI, 입지 등급
    nearest_subway_name = models.CharField('최인접 전철역명', max_length=80, blank=True, default='')
    subway_distance_m = models.IntegerField('전철역 거리(m)', null=True, blank=True)
    subway_walk_min = models.IntegerField('전철역 도보시간(분)', null=True, blank=True)
    poi_summary = models.JSONField('주변 생활편의시설 요약(JSON)', default=dict, blank=True)
    location_scores = models.JSONField('입지 4축 점수(JSON)', default=dict, blank=True)
    location_total_score = models.IntegerField('입지 종합점수(100점)', default=0)
    location_grade = models.CharField(
        '입지 등급',
        max_length=2,
        choices=LOCATION_GRADE_CHOICES,
        default='B',
        db_index=True,
    )

    lat = models.FloatField('위도', null=True, blank=True)
    lng = models.FloatField('경도', null=True, blank=True)
    naver_land_complex_no = models.CharField('네이버 부동산 단지번호', max_length=30, blank=True, default='')
    data_sources = models.JSONField('데이터 출처(실조회/추정 JSON)', default=dict, blank=True)
    created_at = models.DateTimeField('생성일시', auto_now_add=True)
    updated_at = models.DateTimeField('수정일시', auto_now=True)

    class Meta:
        verbose_name = '부동산 물건'
        verbose_name_plural = '부동산 물건 목록'
        ordering = ['-updated_at']

    def __str__(self) -> str:
        name = f" ({self.bldg_name})" if self.bldg_name else ""
        return f"[{self.get_building_type_display()}] {self.road_addr}{name}"

    @property
    def land_area_pyeong(self) -> float:
        return round(self.land_area_m2 / PYEONG_DIVISOR, 2) if self.land_area_m2 else 0.0

    @property
    def bldg_area_pyeong(self) -> float:
        return round(self.bldg_area_m2 / PYEONG_DIVISOR, 2) if self.bldg_area_m2 else 0.0

    @property
    def unit_label(self) -> str:
        """도로명·지번 주소에서 동/호수 식별 라벨(예: '102동 1001호')을 추출한다."""
        bldg = (self.bldg_name or '').strip()
        if not bldg:
            return ''

        for addr in (self.road_addr, self.jibun_addr):
            text = (addr or '').strip()
            if not text:
                continue
            m = _UNIT_LABEL_RE.search(text)
            if not m:
                continue
            parts = []
            if m.group('dong'):
                parts.append(m.group('dong'))
            floor = m.group('floor')
            if floor and floor.startswith('지'):
                parts.append(floor)
            if m.group('ho'):
                parts.append(m.group('ho'))
            unit = ' '.join(parts)
            if unit and unit not in bldg:
                return unit
            return ''
        return ''


class MarketPrice(models.Model):
    TRADE_TYPE_CHOICES = [
        ('SALE', '매매'),
        ('JEONSE', '전세'),
        ('MONTHLY', '월세'),
    ]

    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name='market_prices',
        verbose_name='대상 물건',
    )
    trade_type = models.CharField('거래유형', max_length=20, choices=TRADE_TYPE_CHOICES, default='SALE')
    search_radius_m = models.IntegerField('적용 검색 반경(m)', default=300)
    search_months = models.IntegerField('적용 검색 기간(개월)', default=12)
    is_expanded_search = models.BooleanField('반경/기간 자동확장 적용여부', default=False)
    avg_price = models.BigIntegerField('평균 실거래가(원)', default=0)
    min_price = models.BigIntegerField('최저 실거래가(원)', default=0)
    max_price = models.BigIntegerField('최고 실거래가(원)', default=0)
    unit_price_pyeong = models.BigIntegerField('평당 평균가(원)', default=0)
    sample_count = models.IntegerField('거래 표본수', default=0)
    recent_samples = models.JSONField('최근 거래 표본 목록(JSON)', default=list, blank=True)
    updated_at = models.DateTimeField('갱신일시', auto_now=True)

    class Meta:
        verbose_name = '실거래 시세 비교'
        verbose_name_plural = '실거래 시세 비교 목록'
        ordering = ['-updated_at']
        unique_together = [('property', 'trade_type')]

    def __str__(self) -> str:
        return f"{self.property.road_addr} ({self.get_trade_type_display()} 반경 {self.search_radius_m}m / {self.search_months}개월)"
