from django.urls import path
from . import views

app_name = 'quiz'

urlpatterns = [
    path('', views.home, name='home'),
    path('papers/', views.papers_list, name='papers_list'),
    path('exam/<int:paper_id>/', views.exam_start, name='exam_start'),
]
