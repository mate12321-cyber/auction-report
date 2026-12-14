from django.db import models


class AlertRule(models.Model):
    GRADE_CHOICES = [
        ('S', 'S등급 이상'),
        ('A', 'A등급 이상'),
        ('B', 'B등급 이상'),
        ('C', 'C등급 전체'),
    ]

    name = models.CharField('알림 규칙명', max_length=100)
    categories = models.JSONField(
        '대상 용도(JSON)',
        default=list,
        help_text='예: ["APT", "VILLA", "MULTI_HOUSE", "COMMERCIAL_HOUSE"]',
    )
    target_lawd_cds = models.JSONField(
        '대상 법정동코드 필터(JSON, 비어 있으면 활성 지역 전체)',
        default=list,
        blank=True,
    )
    max_price_ratio = models.FloatField('최대 시세(또는 감정가) 대비 최저가율(%)', default=80.0)
    allow_senior_tenant = models.BooleanField('선순위 임차인(인수권리) 허용 여부', default=False)
    allow_violated = models.BooleanField('위반건축물 허용 여부', default=False)
    min_location_grade = models.CharField('최소 입지 등급', max_length=2, choices=GRADE_CHOICES, default='B')
    is_active = models.BooleanField('활성화 여부', default=True)
    created_at = models.DateTimeField('생성일시', auto_now_add=True)
    updated_at = models.DateTimeField('수정일시', auto_now=True)

    class Meta:
        verbose_name = '알림 규칙'
        verbose_name_plural = '알림 규칙 목록'
        ordering = ['-is_active', 'id']

    def __str__(self) -> str:
        state = 'ON' if self.is_active else 'OFF'
        return f"[{state}] {self.name} (최대 {self.max_price_ratio}%, 최소 {self.min_location_grade}등급)"
