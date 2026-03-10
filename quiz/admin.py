from django.contrib import admin
from .models import QuestionPaper, Question, AnswerOption


class AnswerOptionInline(admin.TabularInline):
    model = AnswerOption
    extra = 0


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 0
    show_change_link = True


@admin.register(QuestionPaper)
class QuestionPaperAdmin(admin.ModelAdmin):
    list_display = ['id', 'year', 'paper_set', 'title', 'created_at']
    list_filter = ['year', 'paper_set']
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
