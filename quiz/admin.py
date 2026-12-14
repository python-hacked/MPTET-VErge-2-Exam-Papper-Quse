from django.contrib import admin
from .models import AnswerOption, AttemptAnswer, Question, QuestionPaper, TestAttempt, UserProfile


class AnswerOptionInline(admin.TabularInline):
    model = AnswerOption
    extra = 0


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 0
    show_change_link = True


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ['user', 'role']
    list_filter = ['role']


@admin.register(QuestionPaper)
class QuestionPaperAdmin(admin.ModelAdmin):
    list_display = ['id', 'year', 'paper_set', 'title', 'is_predicted', 'exam_name', 'created_at']
    list_filter = ['year', 'paper_set', 'is_predicted']
    inlines = [QuestionInline]


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ['question_number', 'question_paper', 'subject', 'correct_answer']
    list_filter = ['question_paper']
    inlines = [AnswerOptionInline]


@admin.register(AnswerOption)
class AnswerOptionAdmin(admin.ModelAdmin):
    list_display = ['question', 'option_key', 'option_text']
    list_filter = ['question__question_paper']


class AttemptAnswerInline(admin.TabularInline):
    model = AttemptAnswer
    extra = 0
    raw_id_fields = ['question']


@admin.register(TestAttempt)
class TestAttemptAdmin(admin.ModelAdmin):
    list_display = ['id', 'user', 'paper', 'score', 'started_at', 'submitted_at']
    list_filter = ['paper', 'submitted_at']
    inlines = [AttemptAnswerInline]
