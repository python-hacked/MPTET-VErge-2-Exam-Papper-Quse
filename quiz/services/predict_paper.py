"""Build one predicted test from several past-year PDFs.

Answers stay the ones printed in the source papers. The ranker prefers questions
that showed up in more than one year, then recent years. Gemini only nudges that
order. If the model is down, the paper is still created from the same pattern.
"""

import logging
import re
import statistics
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.db import transaction

from quiz.services.pdf_text import questions_from_pdf

logger = logging.getLogger(__name__)

EXAMS = {
    'mptet-varg-2': {'label': 'MPTET Varg 2', 'varg': 2},
    'mptet-varg-1': {'label': 'MPTET Varg 1', 'varg': 1},
    'mptet-varg-3': {'label': 'MPTET Varg 3', 'varg': 3},
}

MIN_PAPERS = 2
MIN_QUESTIONS = 40
DUPLICATE_JACCARD = 0.82
CLUSTER_JACCARD = 0.84

_WORD = re.compile(r"[a-z0-9\u0900-\u097f]+", re.IGNORECASE)
_OTHER_BOARDS = (
    ('ctet', 'CTET'),
    ('uptet', 'UPTET'),
    ('reet', 'REET'),
    ('htet', 'HTET'),
    ('super tet', 'Super TET'),
)
_EMPTY_OPTION = {'', '—', '-', '–', '_'}

_LATIN_FONT = Path(__file__).resolve().parents[1] / 'fonts' / 'NotoSans-Regular.ttf'
_DEV_FONT = Path(__file__).resolve().parents[1] / 'fonts' / 'NotoSansDevanagari-Regular.ttf'


class PredictError(Exception):
    """A problem the teacher should see, already written in Hindi."""


def build_predicted_paper(files, exam_id):
    """
    files: list of (absolute pdf path, original filename).
    Returns the saved QuestionPaper. Raises PredictError when the upload
    cannot become a fair predicted paper.
    """
    exam = EXAMS.get(exam_id)
    if exam is None:
        raise PredictError('Exam choose karo: MPTET Varg 1, 2, ya 3.')
    if len(files) < MIN_PAPERS:
        raise PredictError('2 ya usse zyada PDF ek saath upload karo.')

    loaded = [_load_pdf(path, name) for path, name in files]
    _reject_wrong_exam(loaded, exam)
    papers, dropped = _drop_duplicates(loaded)
    if len(papers) < MIN_PAPERS:
        detail = ''
        if dropped:
            detail = ' ' + ' '.join(dropped)
        raise PredictError(
            f'Kam se kam {MIN_PAPERS} alag papers chahiye, abhi {len(papers)} alag mile.{detail} '
            'Ek hi PDF ko copy karke baar-baar upload mat karo. Pichhle alag saal ki file do.'
        )

    target_year = _target_year([paper['year'] for paper in papers])
    selected, quotas, ai_used = _select_questions(papers, exam['label'], target_year, use_ai=True)
    if len(selected) < MIN_QUESTIONS:
        raise PredictError(
            f'In papers se sirf {len(selected)} alag questions bane. Puri question paper ki PDF upload karo.'
        )

    note = _note(exam['label'], papers, selected, quotas, target_year, ai_used, dropped, loaded)
    paper = _save_paper(exam['label'], target_year, note, selected)
    pdf_ok = _write_pdf_for(paper, exam['label'], target_year, note, selected)
    paper.pdf_ok = pdf_ok
    return paper


def _load_pdf(path, filename):
    try:
        header = _header_text(path)
        raw_questions = questions_from_pdf(path)
    except PredictError:
        raise
    except Exception as exc:
        logger.exception('Could not read %s', filename)
        raise PredictError(f'{filename} padhi nahi gayi. File sahi PDF honi chahiye.') from exc

    questions = []
    for raw in raw_questions:
        text = re.sub(r'^\d{4,}\s+', '', (raw.get('question_text') or '')).strip()
        words = _words(text)
        if len(' '.join(words)) < 8:
            continue
        item = {
            'question_number': int(raw.get('question_number') or 0),
            'question_text': text,
            'passage': raw.get('passage') or '',
            'subject': subject_label(raw.get('subject')),
            'options': raw.get('options') or {},
            'correct_answer': raw.get('correct_answer') or '',
            'words': frozenset(words[:18]),
            'fingerprint': ' '.join(words[:12]),
        }
        if item['correct_answer'] not in ('A', 'B', 'C', 'D') or not item['fingerprint']:
            continue
        questions.append(item)

    if len(questions) < MIN_QUESTIONS:
        raise PredictError(
            f'{filename} se sirf {len(questions)} questions nikle. '
            'Puri paper honi chahiye, jisme Q.No, A B C D, aur Correct Ans ho.'
        )

    year = detect_year(filename, header)
    if year is None:
        raise PredictError(
            f'{filename} mein saal nahi mila. File ke naam mein saal rakho, jaise MPTET-Varg-2-2022.pdf.'
        )
    for item in questions:
        item['year'] = year

    return {
        'name': filename,
        'year': year,
        'varg': detect_varg(filename, header),
        'other_board': detect_other_board(filename, header),
        'questions': questions,
        'signature': {item['fingerprint'] for item in questions},
    }


def _header_text(path):
    import pymupdf

    doc = pymupdf.open(path)
    try:
        chunks = []
        for index in range(min(2, doc.page_count)):
            chunks.append(doc[index].get_text('text'))
        return '\n'.join(chunks)[:5000]
    finally:
        doc.close()


def detect_year(filename, text):
    dated = re.search(r'Testdate\s+(\d{1,2}\s+[A-Za-z]+\s+(20\d{2}))', text or '', re.I)
    if dated:
        return int(dated.group(2))
    held = re.search(r'Held\s+On[^0-9]{0,16}(20\d{2})', filename or '', re.I)
    if held:
        return int(held.group(1))
    named = re.search(r'(20\d{2})', filename or '')
    if named:
        return int(named.group(1))
    titled = re.search(r'Eligibility Test\s*-\s*(20\d{2})', (text or '')[:1500], re.I)
    if titled:
        return int(titled.group(1))
    return None


def detect_varg(filename, text):
    blob = f'{filename or ""}\n{(text or "")[:1500]}'
    if re.search(r'varg[\s\-_]*2', blob, re.I) or re.search(r'वर्ग\s*2', blob):
        return 2
    if re.search(r'varg[\s\-_]*3', blob, re.I) or re.search(r'वर्ग\s*3', blob):
        return 3
    if re.search(r'varg[\s\-_]*1', blob, re.I) or re.search(r'वर्ग\s*1', blob):
        return 1
    low = blob.lower()
    if 'middle and primary' in low or 'middle school' in low:
        return 2
    if 'high school' in low:
        return 3
    if re.search(r'\bprimary\b', low) and 'middle' not in low:
        return 1
    return None


def detect_other_board(filename, text):
    blob = f'{filename or ""}\n{(text or "")[:800]}'.lower()
    for needle, label in _OTHER_BOARDS:
        if needle in blob:
            return label
    return ''


def subject_label(raw):
    text = (raw or '').strip().lower().split('(')[0]
    rules = (
        ('child', 'Child Development'),
        ('pedagogy', 'Pedagogy'),
        ('hindi', 'Hindi'),
        ('english', 'English'),
        ('sanskrit', 'Sanskrit'),
        ('urdu', 'Urdu'),
        ('social', 'Social Science'),
        ('science', 'Science'),
        ('math', 'Mathematics'),
        ('reason', 'Reasoning'),
        ('numerical', 'Reasoning'),
        ('gnowledge', 'General Knowledge'),
        ('knowledge', 'General Knowledge'),
        ('current', 'General Knowledge'),
        ('environment', 'EVS'),
        ('evs', 'EVS'),
    )
    for needle, label in rules:
        if needle in text:
            return label
    cleaned = re.sub(r'\s+', ' ', text).strip(' -')
    return (cleaned.title()[:40] if cleaned else 'General')


def _words(text):
    return [word.lower() for word in _WORD.findall(text or '')]


def _reject_wrong_exam(papers, exam):
    problems = []
    for paper in papers:
        if paper['other_board']:
            problems.append(
                f"{paper['name']} {paper['other_board']} ki lag rahi hai, {exam['label']} ki nahi."
            )
        elif paper['varg'] and paper['varg'] != exam['varg']:
            problems.append(
                f"{paper['name']} Varg {paper['varg']} ki hai. {exam['label']} ki PDF upload karo."
            )
    if problems:
        raise PredictError(' '.join(problems))


def _drop_duplicates(papers):
    kept = []
    dropped = []
    for paper in papers:
        match = next(
            (
                prev['name']
                for prev in kept
                if _jaccard(paper['signature'], prev['signature']) >= DUPLICATE_JACCARD
            ),
            None,
        )
        if match:
            dropped.append(f"{paper['name']} aur {match} same paper hain, isliye ek hata di.")
        else:
            kept.append(paper)
    return kept, dropped


def _jaccard(left, right):
    if not left or not right:
        return 0.0
    shared = len(left & right)
    return shared / len(left | right)


def _target_year(years):
    from datetime import datetime

    upcoming = max(years) + 1
    this_year = datetime.now().year
    if upcoming < this_year:
        return this_year
    return upcoming


def _select_questions(papers, exam_label, target_year, use_ai=True):
    lengths = sorted(len(paper['questions']) for paper in papers)
    target = min(200, max(MIN_QUESTIONS, lengths[len(lengths) // 2]))
    max_year = max(paper['year'] for paper in papers)
    clusters = _cluster(papers)
    quotas = _fit_quotas(_quotas(papers, target), clusters)
    ai_ids = _ai_rank(exam_label, target_year, quotas, clusters) if use_ai else {}
    for cluster in clusters:
        rank = ai_ids.get(cluster['id'])
        if rank:
            cluster['score'] += min(2.5, 0.25 * rank)

    by_subject = defaultdict(list)
    for cluster in clusters:
        by_subject[cluster['subject']].append(cluster)
    for group in by_subject.values():
        group.sort(key=lambda item: item['score'], reverse=True)

    chosen_clusters = []
    for subject, count in quotas.items():
        chosen_clusters.extend(by_subject.get(subject, [])[:count])
    chosen_clusters.sort(key=lambda item: item['position'])

    selected = []
    for cluster in chosen_clusters:
        member = cluster['best']
        selected.append({
            'question_text': member['question_text'],
            'passage': member['passage'],
            'subject': cluster['subject'],
            'options': member['options'],
            'correct_answer': member['correct_answer'],
            'year_count': len(cluster['years']),
        })
    return selected, quotas, bool(ai_ids)


def _cluster(papers):
    reps = []
    for paper in papers:
        for question in paper['questions']:
            home = None
            best = 0.0
            for cluster in reps:
                if cluster['subject'] != question['subject']:
                    continue
                score = _jaccard(cluster['words'], question['words'])
                if score > best:
                    best = score
                    home = cluster
            if home is not None and best >= CLUSTER_JACCARD:
                home['members'].append(question)
            else:
                reps.append({
                    'subject': question['subject'],
                    'words': question['words'],
                    'members': [question],
                })

    max_year = max(paper['year'] for paper in papers)
    clusters = []
    for index, cluster in enumerate(reps, start=1):
        years = sorted({item['year'] for item in cluster['members']})
        best = max(
            cluster['members'],
            key=lambda item: (_option_quality(item), item['year'], len(item['question_text'])),
        )
        clusters.append({
            'id': index,
            'subject': cluster['subject'],
            'years': years,
            'members': cluster['members'],
            'best': best,
            'words': cluster['words'],
            'score': _pattern_score(years, best, max_year),
            'position': statistics.median(item['question_number'] or index for item in cluster['members']),
            'text': best['question_text'],
        })
    return clusters


def _pattern_score(years, best, max_year):
    score = 0.0
    for year in years:
        age = max(0, max_year - year)
        score += 3.0 * (0.75 ** age)
    if len(years) >= 2:
        score += 4.0 * (len(years) - 1)
    score += _option_quality(best) * 0.35
    return score


def _option_quality(question):
    ready = 0
    for key in ('A', 'B', 'C', 'D'):
        text = str((question.get('options') or {}).get(key) or '').strip()
        if text not in _EMPTY_OPTION:
            ready += 1
    return ready


def _quotas(papers, target):
    subjects = sorted({question['subject'] for paper in papers for question in paper['questions']})
    means = {}
    for subject in subjects:
        counts = [
            sum(1 for question in paper['questions'] if question['subject'] == subject)
            for paper in papers
        ]
        means[subject] = sum(counts) / len(papers)
    total = sum(means.values()) or 1
    raw = {subject: means[subject] / total * target for subject in subjects}
    floors = {subject: int(raw[subject]) for subject in subjects}
    leftover = target - sum(floors.values())
    for subject in sorted(subjects, key=lambda name: raw[name] - floors[name], reverse=True):
        if leftover <= 0:
            break
        floors[subject] += 1
        leftover -= 1
    return {subject: count for subject, count in floors.items() if count > 0}


def _fit_quotas(quotas, clusters):
    available = defaultdict(int)
    for cluster in clusters:
        available[cluster['subject']] += 1
    quotas = dict(quotas)
    for _ in range(12):
        short = 0
        spare = []
        for subject, count in list(quotas.items()):
            cap = available.get(subject, 0)
            if count > cap:
                short += count - cap
                quotas[subject] = cap
            elif cap > count:
                spare.append(subject)
        if short == 0 or not spare:
            break
        spare.sort(key=lambda name: available[name] - quotas[name], reverse=True)
        for subject in spare:
            room = available[subject] - quotas[subject]
            take = min(room, short)
            quotas[subject] += take
            short -= take
            if short == 0:
                break
    return {subject: count for subject, count in quotas.items() if count > 0}


def _ai_rank(exam_label, target_year, quotas, clusters):
    """Return {cluster id: priority} or {} when the model cannot rank."""
    api_key = getattr(settings, 'GEMINI_API_KEY', '') or ''
    if not api_key:
        return {}

    by_subject = defaultdict(list)
    for cluster in clusters:
        by_subject[cluster['subject']].append(cluster)
    catalog = []
    allowed = set()
    for subject in quotas:
        pool = sorted(by_subject.get(subject, []), key=lambda item: item['score'], reverse=True)
        repeats = [item for item in pool if len(item['years']) >= 2][:8]
        if not repeats:
            repeats = pool[:4]
        for item in repeats:
            catalog.append({
                'id': item['id'],
                'subject': subject,
                'years': item['years'],
                'q': item['text'][:160],
            })
            allowed.add(item['id'])
    if not catalog:
        return {}

    import json

    prompt = (
        "Rank which of these past exam questions are most likely to be asked again in "
        f"{exam_label} {target_year}. Use only ids from the list. Do not invent questions. "
        "Prefer questions that appear in several years and in recent years. "
        'Return JSON only: {"ids":[1,2,3]} with the most likely id first.\n'
        + json.dumps(catalog, ensure_ascii=False)
    )
    text = _gemini_text(api_key, prompt)
    if not text:
        return {}
    from quiz.services.ocr_gemini import _parse_json_from_response

    data = _parse_json_from_response(text)
    raw_ids = data.get('ids') if isinstance(data, dict) else None
    if not isinstance(raw_ids, list):
        logger.info('Prediction ranker returned no id list')
        return {}
    ranked = []
    for value in raw_ids:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number in allowed and number not in ranked:
            ranked.append(number)
    if not ranked:
        return {}
    total = len(ranked)
    return {number: total - index for index, number in enumerate(ranked)}


def _gemini_text(api_key, prompt):
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        logger.warning('google-genai is not installed; predicted paper uses pattern ranking only')
        return ''

    configured = (getattr(settings, 'GEMINI_MODEL', '') or '').strip() or 'gemini-2.0-flash'
    models = []
    for name in (configured, 'gemini-2.0-flash', 'gemini-1.5-flash-latest'):
        if name not in models:
            models.append(name)
    try:
        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=20000))
    except Exception:
        client = genai.Client(api_key=api_key)

    for model_name in models:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config={'temperature': 0.1},
            )
            text = getattr(response, 'text', None) or ''
            if text.strip():
                logger.info('Prediction ranker used %s', model_name)
                return text
        except Exception as exc:
            logger.warning('Prediction ranker %s failed: %s', model_name, exc)
    return ''


def _note(exam_label, papers, selected, quotas, target_year, ai_used, dropped, loaded):
    years = ', '.join(str(year) for year in sorted({paper['year'] for paper in papers}))
    subjects = ', '.join(
        f'{name} {count}' for name, count in sorted(quotas.items(), key=lambda item: (-item[1], item[0]))
    )
    repeats = sum(1 for question in selected if question['year_count'] >= 2)
    unclear = [
        paper['name']
        for paper in loaded
        if paper['name'] in {item['name'] for item in papers} and not paper['varg']
    ]
    parts = [
        f'{exam_label} ka {target_year} predicted paper.',
        f'Source saal: {years} ({len(papers)} papers).',
        f'{repeats} questions 2 ya usse zyada saal mein aaye.',
        f'Subjects: {subjects}.',
    ]
    if ai_used:
        parts.append('AI ne inme se zyada sambhavit questions ko aage kiya.')
    else:
        parts.append('Ranking saal aur repeat pattern se lagi. AI is waqt jawab nahi de payi.')
    parts.append('Sahi answer wahi hai jo source PDF mein Correct Ans tha. Naya answer invent nahi kiya gaya.')
    if dropped:
        parts.append(' '.join(dropped))
    if unclear:
        parts.append('Kuch file mein exam code saaf nahi tha, aapke choose kiye exam par paper bana hai.')
    return ' '.join(parts)


def _save_paper(exam_label, target_year, note, selected):
    from quiz.models import QuestionPaper
    from quiz.services.ocr_gemini import save_questions_to_db

    payload = [
        {
            'question_text': item['question_text'],
            'passage': item['passage'],
            'subject': item['subject'],
            'options': item['options'],
            'correct_answer': item['correct_answer'],
        }
        for item in selected
    ]
    with transaction.atomic():
        paper = QuestionPaper.objects.create(
            year=target_year,
            paper_set='A',
            title=f'{exam_label} Predicted {target_year}',
            source_file='',
            duration_minutes=120,
            language='hi',
            is_predicted=True,
            exam_name=exam_label,
            prediction_note=note,
        )
        ok, count, err = save_questions_to_db(paper.pk, payload)
        if not ok or count < MIN_QUESTIONS:
            raise PredictError(err or 'Predicted questions save nahi hue.')
    return paper


def _write_pdf_for(paper, exam_label, target_year, note, selected):
    relative = f'predicted/{paper.pk}_{exam_label.replace(" ", "-")}-{target_year}.pdf'
    destination = Path(settings.MEDIA_ROOT) / relative
    try:
        write_predicted_pdf(
            destination,
            title=paper.title,
            exam_label=exam_label,
            year=target_year,
            note=note,
            questions=selected,
        )
    except Exception:
        logger.exception('Predicted PDF failed for paper %s', paper.pk)
        return False
    paper.source_file = relative
    paper.save(update_fields=['source_file'])
    return True


def write_predicted_pdf(destination, title, exam_label, year, note, questions):
    import pymupdf

    destination.parent.mkdir(parents=True, exist_ok=True)
    if not _LATIN_FONT.is_file() or not _DEV_FONT.is_file():
        raise PredictError('PDF font missing.')

    latin = pymupdf.Font(fontfile=str(_LATIN_FONT))
    dev = pymupdf.Font(fontfile=str(_DEV_FONT))
    fonts = {'lat': latin, 'dev': dev}
    doc = pymupdf.open()
    page_box = {'page': None, 'y': 0.0}

    def new_page():
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname='lat', fontfile=str(_LATIN_FONT))
        page.insert_font(fontname='dev', fontfile=str(_DEV_FONT))
        page_box['page'] = page
        page_box['y'] = 52

    def write_block(text, size=11, gap=8, color=(0.12, 0.12, 0.12)):
        max_width = 595 - 100
        line_height = size * 1.45
        for line in _wrap(text, size, max_width, fonts):
            if page_box['y'] + line_height > 800:
                new_page()
            _draw(page_box['page'], 50, page_box['y'], line, size, fonts, color)
            page_box['y'] += line_height
        page_box['y'] += gap

    new_page()
    write_block(title, size=18, gap=4, color=(0.45, 0.08, 0.1))
    write_block(f'{exam_label}  ·  predicted for {year}', size=12, gap=10, color=(0.25, 0.25, 0.25))
    write_block(note, size=10, gap=14, color=(0.2, 0.2, 0.2))

    previous_passage = None
    for number, question in enumerate(questions, start=1):
        passage = (question.get('passage') or '').strip()
        if passage and passage != previous_passage:
            write_block('Passage: ' + passage, size=10, gap=6, color=(0.15, 0.15, 0.15))
            previous_passage = passage
        elif not passage:
            previous_passage = None
        write_block(f'Q{number}. {question["question_text"]}', size=11, gap=3)
        for key in ('A', 'B', 'C', 'D'):
            option = str((question.get('options') or {}).get(key) or '—')
            write_block(f'{key}.  {option}', size=10, gap=1, color=(0.18, 0.18, 0.18))
        page_box['y'] += 8

    write_block('Answer key', size=16, gap=8, color=(0.45, 0.08, 0.1))
    cells = [f'{number}. {question["correct_answer"]}' for number, question in enumerate(questions, start=1)]
    rows = []
    row = []
    for cell in cells:
        row.append(cell)
        if len(row) == 8:
            rows.append('    '.join(f'{item:<8}' for item in row))
            row = []
    if row:
        rows.append('    '.join(f'{item:<8}' for item in row))
    for line in rows:
        write_block(line, size=11, gap=2)

    for index, pdf_page in enumerate(doc, start=1):
        pdf_page.insert_text((280, 824), str(index), fontname='lat', fontsize=9, color=(0.45, 0.45, 0.45))

    doc.save(str(destination))
    doc.close()


def _wrap(text, size, max_width, fonts):
    words = (text or '').split(' ')
    lines = []
    current = ''
    for word in words:
        trial = word if not current else f'{current} {word}'
        if _width(trial, size, fonts) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
        if _width(word, size, fonts) <= max_width:
            current = word
            continue
        buffer = ''
        for char in word:
            if _width(buffer + char, size, fonts) <= max_width:
                buffer += char
            else:
                if buffer:
                    lines.append(buffer)
                buffer = char
        current = buffer
    if current:
        lines.append(current)
    return lines or ['']


def _width(text, size, fonts):
    total = 0.0
    for name, chunk in _runs(text, fonts):
        total += fonts[name].text_length(chunk, fontsize=size)
    return total


def _draw(page, x, y, text, size, fonts, color):
    cursor = x
    for name, chunk in _runs(text, fonts):
        page.insert_text((cursor, y), chunk, fontname=name, fontsize=size, color=color)
        cursor += fonts[name].text_length(chunk, fontsize=size)


def _runs(text, fonts):
    runs = []
    for char in text or '':
        name = _font_for(char, fonts)
        if name == 'lat' and not fonts['lat'].has_glyph(ord(char)):
            if fonts['dev'].has_glyph(ord(char)):
                name = 'dev'
            else:
                char = ' '
                name = 'lat'
        if runs and runs[-1][0] == name:
            runs[-1][1] += char
        else:
            runs.append([name, char])
    return runs


def _font_for(char, fonts):
    code = ord(char)
    if 0x0900 <= code <= 0x097F or 0xA8E0 <= code <= 0xA8FF:
        if fonts['dev'].has_glyph(code):
            return 'dev'
    return 'lat'
