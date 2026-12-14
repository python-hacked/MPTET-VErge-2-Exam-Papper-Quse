from django.urls import path
from django.views.generic import RedirectView
from . import student_views, teacher_views, views

app_name = 'quiz'

urlpatterns = [
    path('', student_views.root, name='root'),
    path('login/', student_views.student_login, name='login'),
    path('register/', student_views.student_register, name='register'),
    path('logout/', student_views.student_logout, name='logout'),
    path('teacher/login/', RedirectView.as_view(pattern_name='quiz:login', query_string=True), name='teacher_login'),
    path('teacher/register/', RedirectView.as_view(pattern_name='quiz:register'), name='teacher_register'),
    path('teacher/', teacher_views.dashboard, name='teacher'),
    path('teacher/papers/<int:paper_id>/delete/', teacher_views.delete_paper, name='teacher_delete'),
    path('teacher/papers/<int:paper_id>/pdf/', teacher_views.download_predicted, name='predicted_pdf'),
    path('tests/', student_views.test_series, name='tests'),
    path('tests/<int:paper_id>/', student_views.test_instructions, name='test_instructions'),
    path('tests/<int:paper_id>/start/', student_views.test_start, name='test_start'),
    path('attempt/<int:attempt_id>/', student_views.exam_live, name='exam_live'),
    path('attempt/<int:attempt_id>/save/', student_views.exam_save, name='exam_save'),
    path('attempt/<int:attempt_id>/submit/', student_views.exam_submit, name='exam_submit'),
    path('attempt/<int:attempt_id>/results/', student_views.exam_results, name='exam_results'),
    path('upload/', teacher_views.dashboard, name='home'),
    path('papers/', views.papers_list, name='papers_list'),
    path('exam/<int:paper_id>/', views.exam_start, name='exam_start'),
]
