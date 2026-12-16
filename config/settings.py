from pathlib import Path
import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, True),
    SECRET_KEY=(str, 'django-insecure-auction-report-default-key'),
    ALLOWED_HOSTS=(list, ['localhost', '127.0.0.1', '0.0.0.0', 'testserver']),
    TIME_ZONE=(str, 'Asia/Seoul'),
    ALERT_DEFAULT_MAX_PRICE_RATIO=(float, 80.0),
    ALERT_DEFAULT_MIN_LOCATION_GRADE=(str, 'B'),
    CRAWLER_MIN_DELAY_SEC=(float, 1.5),
    CRAWLER_MAX_DELAY_SEC=(float, 3.5),
    CRAWLER_USE_LIVE_COURTAUCTION=(bool, False),
)

env_file = BASE_DIR / '.env'
if env_file.exists():
    environ.Env.read_env(str(env_file))

SECRET_KEY = env('SECRET_KEY')
DEBUG = env('DEBUG')
ALLOWED_HOSTS = env('ALLOWED_HOSTS')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    # Core Apps
    'properties.apps.PropertiesConfig',
    'auctions.apps.AuctionsConfig',
    'analysis.apps.AnalysisConfig',
    'dashboard.apps.DashboardConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

DATABASES = {
    'default': env.db('DATABASE_URL', default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'ko-kr'
TIME_ZONE = env('TIME_ZONE')
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Cache Configuration (API 일일 호출 한도 대응 및 데이터 캐싱)
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'auction-report-api-cache',
        'TIMEOUT': 60 * 60 * 12,  # 12 hours
    }
}

# External API Keys & Fallback Configurations
DATA_GO_KR_API_KEY = env('DATA_GO_KR_API_KEY', default='').strip()
MOLIT_REAL_TRADE_API_KEY = env('MOLIT_REAL_TRADE_API_KEY', default='').strip() or DATA_GO_KR_API_KEY
MOLIT_BUILDING_LEDGER_API_KEY = env('MOLIT_BUILDING_LEDGER_API_KEY', default='').strip() or DATA_GO_KR_API_KEY
MOLIT_LAND_PRICE_API_KEY = env('MOLIT_LAND_PRICE_API_KEY', default='').strip() or DATA_GO_KR_API_KEY
MOLIT_LAND_PLAN_API_KEY = env('MOLIT_LAND_PLAN_API_KEY', default='').strip() or DATA_GO_KR_API_KEY
NSDI_GIS_AGING_API_KEY = env('NSDI_GIS_AGING_API_KEY', default='').strip() or DATA_GO_KR_API_KEY

# Naver Cloud Platform Maps (Web Dynamic Map / Geocoding / Panorama / Cadastral) & Naver Search API
NCP_MAP_CLIENT_ID = env('NCP_MAP_CLIENT_ID', default='').strip()
NCP_MAP_CLIENT_SECRET = env('NCP_MAP_CLIENT_SECRET', default='').strip()
NAVER_SEARCH_CLIENT_ID = env('NAVER_SEARCH_CLIENT_ID', default='').strip()
NAVER_SEARCH_CLIENT_SECRET = env('NAVER_SEARCH_CLIENT_SECRET', default='').strip()

TELEGRAM_BOT_TOKEN = env('TELEGRAM_BOT_TOKEN', default='').strip()
TELEGRAM_CHAT_ID = env('TELEGRAM_CHAT_ID', default='').strip()

ALERT_DEFAULT_MAX_PRICE_RATIO = env('ALERT_DEFAULT_MAX_PRICE_RATIO')
ALERT_DEFAULT_MIN_LOCATION_GRADE = env('ALERT_DEFAULT_MIN_LOCATION_GRADE')

CRAWLER_MIN_DELAY_SEC = env('CRAWLER_MIN_DELAY_SEC')
CRAWLER_MAX_DELAY_SEC = env('CRAWLER_MAX_DELAY_SEC')
CRAWLER_USE_LIVE_COURTAUCTION = env('CRAWLER_USE_LIVE_COURTAUCTION')
