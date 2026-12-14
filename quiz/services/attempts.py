"""Score a submitted attempt and build the result report."""

from django.db.models import Avg, Max
from django.utils import timezone

VALID_OPTIONS = {'', 'A', 'B', 'C', 'D'}

TIERS = (
    ('Bronze', 0),
    ('Silver', 30),
    ('Gold', 45),
    ('Platinum', 60),
    ('Diamond', 70),
    ('Master', 80),
    ('Legendary', 90),
)


def time_left_seconds(attempt):
    limit = attempt.paper.duration_minutes * 60
    elapsed = (timezone.now() - attempt.started_at).total_seconds()
    return int(limit - elapsed)


def format_duration(seconds):
    seconds = max(0, int(seconds or 0))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def apply_answer_payload(attempt, items):
    """Write the client's answer list onto this attempt. Unknown questions are ignored."""
    if not items:
        return
    answers = {row.question_id: row for row in attempt.answers.all()}
    changed = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            question_id = int(item.get('question_id'))
        except (TypeError, ValueError):
            continue
        row = answers.get(question_id)
        if row is None:
            continue
        option = item.get('selected_option') or ''
        if option not in VALID_OPTIONS:
            option = ''
        row.selected_option = option
        row.marked_for_review = bool(item.get('marked_for_review'))
        row.visited = bool(item.get('visited')) or bool(option)
        changed.append(row)
    if changed:
        type(changed[0]).objects.bulk_update(
            changed, ['selected_option', 'marked_for_review', 'visited']
        )


def grade_attempt(attempt):
    """Freeze the score. Caller must already hold the row lock when this can race."""
    if attempt.submitted_at:
        return attempt

    correct = incorrect = unattempted = marked = 0
    for row in attempt.answers.select_related('question'):
        if row.marked_for_review:
            marked += 1
        if not row.selected_option:
            unattempted += 1
        elif row.selected_option == row.question.correct_answer:
            correct += 1
        else:
            incorrect += 1

    now = timezone.now()
    limit = attempt.paper.duration_minutes * 60
    elapsed = int((now - attempt.started_at).total_seconds())

    attempt.submitted_at = now
    attempt.time_taken_seconds = max(0, min(elapsed, limit))
    attempt.score = correct
    attempt.correct_count = correct
    attempt.incorrect_count = incorrect
    attempt.unattempted_count = unattempted
    attempt.marked_count = marked
    attempt.save()
    return attempt


def _tier_for(percentage):
    current_name, current_min = TIERS[0]
    next_name, next_min = None, None
    for name, minimum in TIERS:
        if percentage >= minimum:
            current_name, current_min = name, minimum
        elif next_name is None:
            next_name, next_min = name, minimum
            break
    if next_name is None:
        progress = 100
        next_label = current_name
    else:
        span = next_min - current_min
        progress = ((percentage - current_min) / span) * 100 if span else 100
        next_label = next_name
    return {
        'name': current_name,
        'next_name': next_label,
        'progress': max(0, min(100, round(progress, 1))),
    }


def build_result(attempt):
    """Stats, rank, sections and per-question review for a submitted attempt."""
    answers = list(
        attempt.answers.select_related('question').prefetch_related('question__options')
    )
    total = len(answers)
    max_marks = total
    score = attempt.score
    attempted = attempt.correct_count + attempt.incorrect_count
    percentage = (score / max_marks * 100) if max_marks else 0
    accuracy = (attempt.correct_count / attempted * 100) if attempted else 0

    submitted = attempt.paper.attempts.filter(submitted_at__isnull=False)
    total_members = submitted.count()
    ahead = submitted.filter(score__gt=attempt.score).count()
    rank = ahead + 1
    behind = max(0, total_members - rank)
    if total_members <= 1:
        percentile = 100.0 if total_members else 0.0
    else:
        percentile = behind / total_members * 100

    aggregate = submitted.aggregate(top=Max('score'), avg=Avg('score'))
    top_score = aggregate['top'] or 0
    avg_score = aggregate['avg'] or 0

    def width(value):
        if not max_marks:
            return 0
        return max(0, min(100, round(value / max_marks * 100, 1)))

    review = []
    sections = {}
    for row in answers:
        question = row.question
        if not row.selected_option:
            status = 'unattempted'
        elif row.selected_option == question.correct_answer:
            status = 'correct'
        else:
            status = 'incorrect'
        subject = (question.subject or '').strip() or 'Questions'
        item = {
            'number': question.question_number,
            'passage': question.passage,
            'text': question.question_text,
            'subject': subject,
            'selected': row.selected_option,
            'correct': question.correct_answer,
            'marked': row.marked_for_review,
            'status': status,
            'options': [
                {'key': opt.option_key, 'text': opt.option_text}
                for opt in question.options.all()
            ],
        }
        review.append(item)
        bucket = sections.setdefault(subject, {
            'name': subject,
            'score': 0,
            'attempted': 0,
            'correct': 0,
            'incorrect': 0,
            'unattempted': 0,
            'total': 0,
        })
        bucket['total'] += 1
        if status == 'correct':
            bucket['score'] += 1
            bucket['correct'] += 1
            bucket['attempted'] += 1
        elif status == 'incorrect':
            bucket['incorrect'] += 1
            bucket['attempted'] += 1
        else:
            bucket['unattempted'] += 1

    section_rows = []
    for bucket in sections.values():
        acc = (bucket['correct'] / bucket['attempted'] * 100) if bucket['attempted'] else 0
        bucket['accuracy'] = round(acc, 2)
        section_rows.append(bucket)

    counts = {
        'correct': attempt.correct_count,
        'incorrect': attempt.incorrect_count,
        'unattempted': attempt.unattempted_count,
    }
    peak = max(counts.values()) if counts else 1
    bars = []
    for key, color in (
        ('correct', 'green'),
        ('incorrect', 'red'),
        ('unattempted', 'gray'),
    ):
        count = counts[key]
        bars.append({
            'key': key,
            'label': key.capitalize(),
            'count': count,
            'color': color,
            'height': round((count / peak) * 100, 1) if peak else 0,
            'share': round((count / total) * 100) if total else 0,
        })

    tier = _tier_for(percentage)
    marker = percentile if total_members > 1 else (100 if rank == 1 else 0)

    return {
        'total': total,
        'max_marks': max_marks,
        'score': score,
        'percentage': round(percentage, 2),
        'accuracy': round(accuracy, 2),
        'attempted': attempted,
        'rank': rank,
        'total_members': total_members,
        'ahead': ahead,
        'behind': behind,
        'percentile': round(percentile, 2),
        'marker': round(marker, 2),
        'top_score': top_score,
        'avg_score': round(float(avg_score), 2),
        'top_width': width(top_score),
        'you_width': width(score),
        'avg_width': width(avg_score),
        'tier': tier,
        'tiers': [name for name, _minimum in TIERS],
        'time_label': format_duration(attempt.time_taken_seconds),
        'sections': section_rows,
        'review': review,
        'bars': bars,
        'marked': attempt.marked_count,
    }
