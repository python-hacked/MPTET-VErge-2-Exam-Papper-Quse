import logging
from django.shortcuts import render, redirect
from django.conf import settings
from django.contrib import messages

from .forms import PDFUploadForm, PasteTextForm
from .models import QuestionPaper

logger = logging.getLogger(__name__)


def home(request):
    """Home page: PDF upload form + Paste text form (dono options)."""
    pdf_form = PDFUploadForm()
    paste_form = PasteTextForm()

    if request.method == 'POST':
        # Paste-text form: has 'pasted_text' in POST
        if request.POST.get('pasted_text'):
            paste_form = PasteTextForm(request.POST)
            if paste_form.is_valid():
                year = paste_form.cleaned_data['year']
                paper_set = paste_form.cleaned_data['paper_set']
                title = paste_form.cleaned_data.get('title', '').strip()
                pasted_text = paste_form.cleaned_data['pasted_text']

                paper = QuestionPaper.objects.create(
                    year=year,
                    paper_set=paper_set,
                    title=title or f"{year} Set {paper_set}",
                    source_file='(pasted text)',
                )
                from .services.ocr_gemini import extract_questions_from_text
                ok, msg, count = extract_questions_from_text(paper.pk, pasted_text)
                if ok:
                    messages.success(request, f'टेक्स्ट से {count} प्रश्न DB में सेव हुए।')
                else:
                    messages.error(request, f'प्रश्न सेव नहीं हुए: {msg}')
                return redirect('quiz:papers_list')
        else:
            # PDF upload form
            pdf_form = PDFUploadForm(request.POST, request.FILES)
            if pdf_form.is_valid():
                year = pdf_form.cleaned_data['year']
                paper_set = pdf_form.cleaned_data['paper_set']
                title = pdf_form.cleaned_data.get('title', '').strip()
                pdf_file = pdf_form.cleaned_data['pdf_file']

                logger.info("[UPLOAD] Creating QuestionPaper year=%s paper_set=%s", year, paper_set)
                paper = QuestionPaper.objects.create(
                    year=year,
                    paper_set=paper_set,
                    title=title or f"{year} Set {paper_set}",
                    source_file=pdf_file.name,
                )

                from django.core.files.storage import default_storage
                path = default_storage.save(
                    f'uploads/{paper.pk}_{pdf_file.name}',
                    pdf_file
                )
                paper.source_file = path
                paper.save()

                from pathlib import Path
                from .services.ocr_gemini import extract_questions_from_pdf
                if hasattr(default_storage, 'path'):
                    full_path = default_storage.path(path)
                else:
                    full_path = Path(settings.MEDIA_ROOT) / path

                ok, msg, count = extract_questions_from_pdf(paper.pk, str(full_path))
                if ok:
                    messages.success(request, f'फाइल अपलोड हुई और {count} प्रश्न DB में सेव हुए।')
                else:
                    if "429" in msg or "quota" in msg.lower() or "RESOURCE_EXHAUSTED" in msg:
                        messages.warning(
                            request,
                            "फाइल सेव हुई। Gemini API की quota पूरी हो गई। 30–60 सेकंड बाद फिर अपलोड करें, या नीचे टेक्स्ट पेस्ट वाला विकल्प आज़माएं।"
                        )
                    else:
                        messages.warning(request, f'फाइल सेव हुई पर OCR: {msg}')
                return redirect('quiz:papers_list')

    return render(request, 'quiz/upload.html', {
        'pdf_form': pdf_form,
        'paste_form': paste_form,
    })


def papers_list(request):
    """पेपर सूची - पेपर नाम पर क्लिक करने पर exam शुरू।"""
    papers = QuestionPaper.objects.all().order_by('-year', 'paper_set')
    return render(request, 'quiz/papers_list.html', {'papers': papers})


def exam_start(request, paper_id):
    """पेपर पर क्लिक करने पर exam शुरू।"""
    paper = QuestionPaper.objects.filter(pk=paper_id).prefetch_related(
        'questions__options'
    ).first()
    if not paper:
        return redirect('quiz:papers_list')
    questions = list(paper.questions.all())
    return render(request, 'quiz/exam.html', {
        'paper': paper,
        'questions': questions,
    })
