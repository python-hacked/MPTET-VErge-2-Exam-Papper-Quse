"""Student login, test series, live exam and result report."""

import json
import logging

from django.contrib.auth import login, logout
from django.db import transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from .forms import StudentLoginForm, StudentRegisterForm
from .models import AttemptAnswer, QuestionPaper, TestAttempt
from .roles import is_teacher, student_required
from .services.attempts import (
    apply_answer_payload,
    build_result,
    grade_attempt,
    time_left_seconds,
)

logger = logging.getLogger(__name__)


def _safe_next(raw):
    if raw and raw.startswith('/') and not raw.startswith('//'):
        return raw
    return ''


def _home_for(user):
    return 'quiz:teacher' if is_teacher(user) else 'quiz:tests'


def root(request):
    if request.user.is_authenticated:
        return redirect(_home_for(request.user))
    return redirect('quiz:login')


@require_http_methods(['GET', 'POST'])
def student_login(request):
    if request.user.is_authenticated:
        return redirect(_home_for(request.user))
    form = StudentLoginForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        login(request, user)
        return redirect(_safe_next(request.POST.get('next')) or _home_for(user))
    return render(request, 'student/login.html', {
        'form': form,
        'next': request.GET.get('next', ''),
    })


@require_http_methods(['GET', 'POST'])
def student_register(request):
    if request.user.is_authenticated:
        return redirect(_home_for(request.user))
    form = StudentRegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect(_home_for(user))
    return render(request, 'student/register.html', {'form': form})


@require_POST
def student_logout(request):
    logout(request)
    return redirect('quiz:login')


def _attempt_map(user):
    """Latest submitted attempt and any open attempt, keyed by paper id."""
    found = {}
    rows = (
        TestAttempt.objects.filter(user=user)
        .order_by('-started_at')
        .only('id', 'paper_id', 'submitted_at', 'started_at')
    )
    for row in rows:
        slot = found.setdefault(row.paper_id, {'progress': None, 'latest': None})
        if row.submitted_at is None and slot['progress'] is None:
            slot['progress'] = row
        elif row.submitted_at is not None and slot['latest'] is None:
            slot['latest'] = row
    return found


@student_required
def test_series(request):
    tab = request.GET.get('tab')
    if tab not in ('tests', 'pdfs'):
        tab = 'tests'
    papers = list(
        QuestionPaper.objects.annotate(question_count=Count('questions'))
        .order_by('-is_predicted', '-year', 'paper_set', '-created_at')
    )
    attempts = _attempt_map(request.user)
    for paper in papers:
        slot = attempts.get(paper.id, {})
        paper.in_progress = slot.get('progress')
        paper.latest = slot.get('latest')
        paper.max_marks = paper.question_count
    return render(request, 'student/tests.html', {
        'papers': papers,
        'tab': tab,
    })


def _paper_or_redirect(paper_id):
    paper = (
        QuestionPaper.objects.filter(pk=paper_id)
        .annotate(question_count=Count('questions'))
        .first()
    )
    return paper


@student_required
def test_instructions(request, paper_id):
    paper = _paper_or_redirect(paper_id)
    if paper is None:
        return redirect('quiz:tests')
    fresh = request.GET.get('fresh') == '1'
    in_progress = TestAttempt.objects.filter(
        user=request.user, paper=paper, submitted_at__isnull=True
    ).first()
    return render(request, 'student/instructions.html', {
        'paper': paper,
        'fresh': fresh,
        'in_progress': in_progress,
        'max_marks': paper.question_count,
    })


@student_required
@require_POST
def test_start(request, paper_id):
    paper = get_object_or_404(QuestionPaper, pk=paper_id)
    if request.POST.get('agreed') != 'yes':
        return redirect('quiz:test_instructions', paper_id=paper.id)
    questions = list(paper.questions.all())
    if not questions:
        return redirect('quiz:test_instructions', paper_id=paper.id)

    fresh = request.POST.get('fresh') == '1'
    with transaction.atomic():
        in_progress = (
            TestAttempt.objects.select_for_update()
            .filter(user=request.user, paper=paper, submitted_at__isnull=True)
            .first()
        )
        if fresh and in_progress:
            in_progress.delete()
            in_progress = None
        if in_progress is None:
            in_progress = TestAttempt.objects.create(user=request.user, paper=paper)
            AttemptAnswer.objects.bulk_create([
                AttemptAnswer(attempt=in_progress, question=question)
                for question in questions
            ])
    return redirect('quiz:exam_live', attempt_id=in_progress.id)


def _owned_attempt(request, attempt_id):
    return get_object_or_404(
        TestAttempt.objects.select_related('paper'),
        pk=attempt_id,
        user=request.user,
    )


def _lock_attempt(attempt_id, user):
    return (
        TestAttempt.objects.select_for_update()
        .select_related('paper')
        .get(pk=attempt_id, user=user)
    )


def _exam_payload(attempt):
    rows = attempt.answers.select_related('question').prefetch_related('question__options')
    questions = []
    for row in rows:
        question = row.question
        questions.append({
            'id': question.id,
            'number': question.question_number,
            'passage': question.passage,
            'text': question.question_text,
            'selected': row.selected_option,
            'marked': row.marked_for_review,
            'visited': row.visited,
            'options': [
                {'key': opt.option_key, 'text': opt.option_text}
                for opt in question.options.all()
            ],
        })
    remaining = time_left_seconds(attempt)
    return {
        'title': attempt.paper.display_title,
        'remainingSeconds': max(0, remaining),
        'saveUrl': reverse('quiz:exam_save', args=[attempt.id]),
        'submitUrl': reverse('quiz:exam_submit', args=[attempt.id]),
        'resultsUrl': reverse('quiz:exam_results', args=[attempt.id]),
        'questions': questions,
    }


@student_required
def exam_live(request, attempt_id):
    attempt = _owned_attempt(request, attempt_id)
    if attempt.is_submitted:
        return redirect('quiz:exam_results', attempt_id=attempt.id)
    if time_left_seconds(attempt) <= 0:
        with transaction.atomic():
            locked = _lock_attempt(attempt.id, request.user)
            grade_attempt(locked)
        return redirect('quiz:exam_results', attempt_id=attempt.id)
    return render(request, 'student/exam.html', {
        'attempt': attempt,
        'paper': attempt.paper,
        'exam_data': _exam_payload(attempt),
    })


def _read_json(request):
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


@student_required
@require_POST
def exam_save(request, attempt_id):
    data = _read_json(request)
    if data is None:
        return JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400)
    with transaction.atomic():
        try:
            attempt = _lock_attempt(attempt_id, request.user)
        except TestAttempt.DoesNotExist:
            return JsonResponse({'ok': False}, status=404)
        if attempt.is_submitted:
            return JsonResponse({
                'ok': True,
                'redirect': reverse('quiz:exam_results', args=[attempt.id]),
            })
        if time_left_seconds(attempt) <= 0:
            grade_attempt(attempt)
            return JsonResponse({
                'ok': True,
                'redirect': reverse('quiz:exam_results', args=[attempt.id]),
            })
        items = data.get('answers')
        if not isinstance(items, list):
            items = [data]
        apply_answer_payload(attempt, items)
    return JsonResponse({'ok': True})


@student_required
@require_POST
def exam_submit(request, attempt_id):
    data = _read_json(request) or {}
    with transaction.atomic():
        try:
            attempt = _lock_attempt(attempt_id, request.user)
        except TestAttempt.DoesNotExist:
            return JsonResponse({'ok': False}, status=404)
        if not attempt.is_submitted:
            apply_answer_payload(attempt, data.get('answers') or [])
            grade_attempt(attempt)
            logger.info(
                "[EXAM] submitted attempt=%s user=%s score=%s",
                attempt.id, request.user.pk, attempt.score,
            )
    return JsonResponse({
        'ok': True,
        'redirect': reverse('quiz:exam_results', args=[attempt.id]),
    })


@student_required
def exam_results(request, attempt_id):
    attempt = _owned_attempt(request, attempt_id)
    if not attempt.is_submitted:
        return redirect('quiz:exam_live', attempt_id=attempt.id)
    report = build_result(attempt)
    return render(request, 'student/results.html', {
        'attempt': attempt,
        'paper': attempt.paper,
        'report': report,
    })
