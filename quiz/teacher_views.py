"""Teacher login and the paper upload / manage screen."""

import logging
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.files.storage import default_storage
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from .forms import PDFUploadForm, PasteTextForm, PredictPapersForm
from .models import QuestionPaper
from .roles import teacher_required

logger = logging.getLogger(__name__)


@teacher_required
@require_http_methods(['GET', 'POST'])
def dashboard(request):
    pdf_form = PDFUploadForm()
    paste_form = PasteTextForm()
    predict_form = PredictPapersForm()

    if request.method == 'POST':
        if request.POST.get('action') == 'predict':
            _build_predicted_paper(request)
            return redirect('quiz:teacher')
        if request.POST.get('pasted_text'):
            paste_form = PasteTextForm(request.POST)
            if paste_form.is_valid():
                _save_pasted_paper(request, paste_form)
                return redirect('quiz:teacher')
        else:
            pdf_form = PDFUploadForm(request.POST, request.FILES)
            if pdf_form.is_valid():
                _save_pdf_paper(request, pdf_form)
                return redirect('quiz:teacher')

    papers = (
        QuestionPaper.objects.annotate(question_count=Count('questions'))
        .order_by('-is_predicted', '-year', 'paper_set', '-created_at')
    )
    return render(request, 'teacher/dashboard.html', {
        'pdf_form': pdf_form,
        'paste_form': paste_form,
        'predict_form': predict_form,
        'papers': papers,
    })


def _save_pasted_paper(request, form):
    year = form.cleaned_data['year']
    paper_set = form.cleaned_data['paper_set']
    title = form.cleaned_data.get('title', '').strip()
    paper = QuestionPaper.objects.create(
        year=year,
        paper_set=paper_set,
        title=title or f"{year} Set {paper_set}",
        source_file='(pasted text)',
    )
    from .services.ocr_gemini import extract_questions_from_text
    ok, msg, count = extract_questions_from_text(paper.pk, form.cleaned_data['pasted_text'])
    if ok:
        messages.success(request, f'Text se {count} questions save hue.')
    else:
        messages.error(request, f'Questions save nahi hue: {msg}')


def _save_pdf_paper(request, form):
    year = form.cleaned_data['year']
    paper_set = form.cleaned_data['paper_set']
    title = form.cleaned_data.get('title', '').strip()
    pdf_file = form.cleaned_data['pdf_file']
    logger.info("[UPLOAD] teacher paper year=%s set=%s", year, paper_set)
    paper = QuestionPaper.objects.create(
        year=year,
        paper_set=paper_set,
        title=title or f"{year} Set {paper_set}",
        source_file=pdf_file.name,
    )
    path = default_storage.save(f'uploads/{paper.pk}_{pdf_file.name}', pdf_file)
    paper.source_file = path
    paper.save()
    full_path = default_storage.path(path) if hasattr(default_storage, 'path') else Path(settings.MEDIA_ROOT) / path
    from .services.ocr_gemini import extract_questions_from_pdf
    ok, msg, count = extract_questions_from_pdf(paper.pk, str(full_path))
    if ok:
        messages.success(request, f'PDF upload hui aur {count} questions save hue.')
    elif "429" in msg or "quota" in msg.lower() or "RESOURCE_EXHAUSTED" in msg:
        messages.warning(request, 'File save hui. Gemini quota khatam hai. Thodi der baad dubara upload karo, ya text paste karo.')
    else:
        messages.warning(request, f'File save hui, OCR: {msg}')


def _build_predicted_paper(request):
    from .services.predict_paper import MIN_PAPERS, PredictError, build_predicted_paper

    predict_form = PredictPapersForm(request.POST)
    if not predict_form.is_valid():
        messages.error(request, 'Exam choose karo, phir PDF upload karo.')
        return
    uploads = request.FILES.getlist('pdfs')
    if len(uploads) < MIN_PAPERS:
        messages.error(request, 'Kam se kam 2 PDF ek saath choose karo.')
        return
    saved = []
    try:
        for upload in uploads:
            name = Path(upload.name).name
            if not name.lower().endswith('.pdf'):
                messages.error(request, f'{name} PDF nahi hai.')
                return
            if upload.size > 12 * 1024 * 1024:
                messages.error(request, f'{name} 12 MB se badi hai.')
                return
            relative = default_storage.save(f'predict_sources/{name}', upload)
            saved.append((str(Path(settings.MEDIA_ROOT) / relative), name))
        paper = build_predicted_paper(saved, predict_form.cleaned_data['exam'])
    except PredictError as exc:
        messages.error(request, str(exc))
        return
    except Exception:
        logger.exception('Predicted paper failed')
        messages.error(request, 'Predicted paper nahi ban paya. PDF ka format Q.No, A B C D, Correct Ans wala hona chahiye.')
        return
    finally:
        for full_path, _name in saved:
            Path(full_path).unlink(missing_ok=True)
    if getattr(paper, 'pdf_ok', False):
        messages.success(
            request,
            f'{paper.display_title} ready hai. Students test series mein attempt kar sakte hain, PDF bhi download ho sakti hai.',
        )
    else:
        messages.warning(
            request,
            f'{paper.display_title} test series mein lag gayi hai. PDF file is baar nahi bani, test phir bhi chalega.',
        )


@teacher_required
def download_predicted(request, paper_id):
    from django.http import FileResponse, Http404

    paper = get_object_or_404(QuestionPaper, pk=paper_id, is_predicted=True)
    relative = (paper.source_file or '').replace('\\', '/').lstrip('/')
    root = Path(settings.MEDIA_ROOT).resolve()
    full = (root / relative).resolve()
    if not relative or not full.is_relative_to(root) or not full.is_file():
        raise Http404
    filename = f'{paper.display_title}.pdf'.replace('/', '-')
    return FileResponse(full.open('rb'), as_attachment=True, filename=filename)


@teacher_required
@require_POST
def delete_paper(request, paper_id):
    paper = get_object_or_404(QuestionPaper, pk=paper_id)
    title = paper.display_title
    paper.delete()
    messages.success(request, f'"{title}" hata diya.')
    return redirect('quiz:teacher')
