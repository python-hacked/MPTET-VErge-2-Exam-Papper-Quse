"""
Django settings for MPTET Verge 2 Exam project.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'django-insecure-change-me-in-production')

DEBUG = os.getenv('DEBUG', 'True').lower() == 'true'

ALLOWED_HOSTS = [h.strip() for h in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]
if DEBUG and '[::1]' not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append('[::1]')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'quiz',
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
                'quiz.context_processors.role',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database - .env से: DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT
# अगर DB_USER सेट है तो PostgreSQL use करो, नहीं तो SQLite
_db_user = os.getenv('DB_USER', '')
if _db_user:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME', 'Examset'),
            'USER': _db_user,
            'PASSWORD': os.getenv('DB_PASSWORD', ''),
            'HOST': os.getenv('DB_HOST', 'localhost'),
            'PORT': os.getenv('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / os.getenv('DB_NAME', 'db.sqlite3'),
        }
    }

# MySQL (optional - DB_ENGINE=mysql से override)
_db_engine = os.getenv('DB_ENGINE', '').lower()
if _db_engine == 'mysql':
    DATABASES['default'] = {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': os.getenv('DB_NAME', 'mptet_exam'),
        'USER': os.getenv('DB_USER', 'root'),
        'PASSWORD': os.getenv('DB_PASSWORD', ''),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '3306'),
    }

# Gemini API - OCR/AI extraction
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '')
# Model name. Default: gemini-2.0-flash. For Free Tier 429 fallback use one of:
#   GEMINI_MODEL=models/gemini-1.5-flash   or   GEMINI_MODEL=gemini-1.5-flash-latest
# (Setting GEMINI_MODEL=gemini-1.5-flash is auto-resolved to models/gemini-1.5-flash for v1beta.)
GEMINI_MODEL = os.getenv('GEMINI_MODEL', 'gemini-2.0-flash')
# If 404 with models/gemini-1.5-flash, try: GEMINI_MODEL_1_5_FLASH_ID=gemini-1.5-flash-latest
GEMINI_MODEL_1_5_FLASH_ID = os.getenv('GEMINI_MODEL_1_5_FLASH_ID', 'models/gemini-1.5-flash')

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'hi-in'

TIME_ZONE = 'Asia/Kolkata'

USE_I18N = True

USE_TZ = True

STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static'] if (BASE_DIR / 'static').exists() else []
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Five exam PDFs in one request. Default 2.5MB rejects that upload.
DATA_UPLOAD_MAX_MEMORY_SIZE = 40 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'quiz:login'
LOGIN_REDIRECT_URL = 'quiz:tests'

# Logs console में दिखें (Docker/runserver) - हर step trace के लिए
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{levelname}] {asctime} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'quiz': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}
