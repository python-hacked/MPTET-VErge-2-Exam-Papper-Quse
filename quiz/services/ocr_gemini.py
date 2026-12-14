"""
OCR with Gemini AI - PDF से प्रश्न और उत्तर निकालकर DB में सेव करने के लिए।
"""

import io
import json
import logging
import re
import time
import traceback
from pathlib import Path

from django.conf import settings
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception,
)

from quiz.models import QuestionPaper, Question, AnswerOption

logger = logging.getLogger(__name__)

# Free Tier: hard rate-limit — 70s after every chunk to reset TPM quota
CHUNK_DELAY_SECONDS = 70
CHUNK_PAGES = 5  # Fixed: exactly 5 pages per request (61 pages → 13 chunks)

# Retry: exponential backoff for ResourceExhausted / 429
RETRY_MIN_WAIT_SECONDS = 75
RETRY_MAX_WAIT_SECONDS = 300
RETRY_MULTIPLIER = 2

# Model fallback list: try in order on 404 (no 'models/' prefix — SDK accepts short names)
MODEL_FALLBACKS = ['gemini-1.5-flash-latest', 'gemini-1.5-flash', 'gemini-2.0-flash']


def _model_id_for_client(configured_model):
    """
    Resolve the model string to pass to google-genai Client (v1beta).
    Robust 61-page flow uses gemini-1.5-flash-latest to avoid 404 on v1beta.
    """
    if not configured_model:
        return "gemini-1.5-flash-latest"
    configured_model = configured_model.strip()
    if configured_model in ("gemini-1.5-flash-latest", "models/gemini-1.5-flash"):
        return configured_model
    if configured_model == "gemini-1.5-flash":
        return getattr(
            settings,
            "GEMINI_MODEL_1_5_FLASH_ID",
            "gemini-1.5-flash-latest",
        )
    return configured_model


def _is_quota_error(exc):
    """Retry on 429 / RESOURCE_EXHAUSTED (ClientError or google.api_core ResourceExhausted)."""
    try:
        from google.api_core.exceptions import ResourceExhausted
        if isinstance(exc, ResourceExhausted):
            return True
    except ImportError:
        pass
    try:
        from google.genai.errors import ClientError
        if isinstance(exc, ClientError):
            s = str(exc)
            return "429" in s or "RESOURCE_EXHAUSTED" in s
    except ImportError:
        pass
    return False


def _before_sleep_resource_exhausted(retry_state):
    """Log clear message when waiting after RESOURCE_EXHAUSTED (429)."""
    attempt = retry_state.attempt_number
    max_attempts = 4
    logger.warning(
        "[OCR] RESOURCE_EXHAUSTED from Gemini. Waiting (exponential backoff min=%ss, max=%ss) before retry (attempt %s of %s).",
        RETRY_MIN_WAIT_SECONDS, RETRY_MAX_WAIT_SECONDS, attempt, max_attempts,
        exc_info=False,
    )


@retry(
    wait=wait_exponential(multiplier=RETRY_MULTIPLIER, min=RETRY_MIN_WAIT_SECONDS, max=RETRY_MAX_WAIT_SECONDS),
    retry=retry_if_exception(_is_quota_error),
    stop=stop_after_attempt(4),
    before_sleep=_before_sleep_resource_exhausted,
    reraise=True,
)
def _generate_content_with_retry(client, model, contents, config):
    """Single generate_content call; tenacity retries on 429/ResourceExhausted with 75–300s backoff."""
    return client.models.generate_content(
        model=model,
        contents=contents,
        config=config,
    )


EXTRACT_PROMPT = """यह PDF MPTET/Teacher Eligibility का प्रश्नपत्र है। PDF में हर प्रश्न इसी फॉर्मैट में है:

Q.No: 1
[कभी-कभी कोड जैसे 2705308S0] प्रश्न का पूरा टेक्स्ट यहाँ।
A पहला विकल्प
B दूसरा विकल्प
C तीसरा विकल्प
D चौथा विकल्प
Correct Ans : A  (या B/C/D)
Subject : Gen. Hindi (Hindi Lang PM 4 Question  आदि)
Passage:
[अगर हो तो पूरा गद्यांश/निर्देश यहाँ - "निर्देश: नीचे दिए गए गद्यांश को..." जैसा]

फिर अगला प्रश्न Q.No: 2 से शुरू होता है।

Task: पूरी PDF से हर प्रश्न निकालो। हर प्रश्न के लिए:
1. question_number = Q.No वाला नंबर (1, 2, 3...)
2. passage = "Passage:" के नीचे वाला पूरा टेक्स्ट (अगर नहीं है तो "")
3. question_text = सिर्फ प्रश्न वाला वाक्य (कोड/नंबर हटा दो, सिर्फ प्रश्न)
4. subject = "Subject :" के बाद वाला टेक्स्ट
5. options = A, B, C, D के पूरे टेक्स्ट (A/B/C/D लेबल हटाकर सिर्फ विकल्प का टेक्स्ट)
6. correct_answer = "Correct Ans :" के बाद वाला अक्षर (बस A, B, C या D)

Output: सिर्फ यही valid JSON दो, कोई और टेक्स्ट मत लिखो।

{"questions": [
  {
    "question_number": 1,
    "passage": "निर्देश: नीचे दिए गए गद्यांश को पढ़कर... पूरा गद्यांश",
    "question_text": "दिए गए विकल्पों में से उपर्युक्त गद्यांश के लिए उचित शीर्षक का चयन कीजिए।",
    "subject": "Gen. Hindi (Hindi Lang PM 4 Question",
    "options": {
      "A": "विश्व स्वास्थ्य संगठन",
      "B": "स्वास्थ्य,पोषण और खाद्य सुरक्षा में सुधार",
      "C": "संचारी रोगों तक पहुंच",
      "D": "एनसीडी का संबोधन"
    },
    "correct_answer": "A"
  }
]}

- पूरी PDF के सभी प्रश्न इसी सूची में डालो। passage, question_text और हर option का पूरा टेक्स्ट रखो, काटो मत।
- correct_answer हमेशा बिल्कुल A, B, C या D हो।
- Return ONLY this JSON object, no explanation before or after."""

CHUNK_PROMPT = """नीचे दिए गए चित्र एक ही प्रश्नपत्र के कुछ पन्नों के हैं। इन पन्नों में से हर प्रश्न निकालो। फॉर्मैट वही रखो जैसा नीचे। सिर्फ valid JSON लौटाओ।

""" + EXTRACT_PROMPT

# For direct paste: user pastes PDF text; we send this + text to Gemini and get JSON
TEXT_EXTRACT_PROMPT_PREFIX = """नीचे MPTET प्रश्नपत्र का कॉपी-पेस्ट टेक्स्ट दिया गया है। इसमें से सभी प्रश्न निकालकर ठीक नीचे दिए JSON फॉर्मैट में लौटाओ।
कोई व्याख्या या टेक्स्ट मत लिखो — सिर्फ एक valid JSON object जिसमें "questions" key हो (array)। बिना ``` या markdown के।

""" + EXTRACT_PROMPT + """

---
नीचे पेस्ट किया गया टेक्स्ट:
---
"""


def _pixmap_to_png_bytes(pix):
    """PyMuPDF Pixmap → PNG bytes (अलग-अलग versions में method अलग होता है)."""
    if hasattr(pix, "getPNGData"):
        return pix.getPNGData()
    if hasattr(pix, "pil_tobytes"):
        return pix.pil_tobytes("png")
    buf = io.BytesIO()
    try:
        pix.save("png", buf)
        return buf.getvalue()
    except (TypeError, AttributeError):
        pass
    # कुछ versions: save(filename) only — temp file से पढ़ो
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as f:
        pix.save(f.name)
        f.flush()
        with open(f.name, "rb") as r:
            return r.read()


def _response_text(response):
    """Get generated text from Gemini response (SDK may expose .text or via candidates)."""
    if hasattr(response, "text") and response.text:
        return (response.text or "").strip()
    if getattr(response, "candidates", None):
        for c in response.candidates:
            parts = getattr(getattr(c, "content", None), "parts", None) or []
            for p in parts:
                if hasattr(p, "text") and p.text:
                    return (p.text or "").strip()
    return ""


def _normalize_question_item(item):
    """Gemini JSON item को DB-ready dict में बदलो (keys अलग हो सकते हैं)."""
    if not isinstance(item, dict):
        return None
    # Support both snake_case and camelCase from API
    question_text = item.get('question_text') or item.get('questionText') or ''
    if not question_text or not str(question_text).strip():
        return None
    passage = item.get('passage') or item.get('passage', '') or ''
    subject = (item.get('subject') or '')[:200]
    options = item.get('options') or {}
    if not isinstance(options, dict):
        options = {}
    correct = str(item.get('correct_answer') or item.get('correctAnswer') or 'A').strip().upper()
    if correct not in ('A', 'B', 'C', 'D'):
        correct = 'A'
    return {
        'passage': passage or '',
        'question_text': question_text.strip(),
        'subject': subject,
        'options': options,
        'correct_answer': correct,
    }


def save_questions_to_db(paper_id, questions_data):
    """
    Gemini से मिले JSON को DB में सेव करें.
    Returns: (success: bool, count: int, error_msg: str)
    """
    logger.info("[OCR] save_questions_to_db: paper_id=%s len(questions_data)=%s", paper_id, len(questions_data) if isinstance(questions_data, list) else "N/A")
    paper = QuestionPaper.objects.filter(pk=paper_id).first()
    if not paper:
        logger.error("[OCR] save_questions_to_db: QuestionPaper not found id=%s", paper_id)
        return False, 0, "QuestionPaper not found"

    if not isinstance(questions_data, list):
        logger.error("[OCR] save_questions_to_db: questions_data is not list type=%s", type(questions_data).__name__)
        return False, 0, "questions_data must be a list"

    saved = 0
    for i, item in enumerate(questions_data):
        try:
            norm = _normalize_question_item(item)
            if not norm:
                continue
            # Always use sequential question_number to avoid unique_together violation
            q_num = saved + 1
            q = Question.objects.create(
                question_paper=paper,
                question_number=q_num,
                passage=norm['passage'],
                question_text=norm['question_text'],
                subject=norm['subject'],
                correct_answer=norm['correct_answer'],
            )
            for key in ('A', 'B', 'C', 'D'):
                opt_text = norm['options'].get(key) or norm['options'].get(key.lower()) or ''
                AnswerOption.objects.create(
                    question=q,
                    option_key=key,
                    option_text=str(opt_text)[:10000] if opt_text else '',
                )
            saved += 1
        except Exception as e:
            logger.exception("[OCR] save_questions_to_db: exception at index=%s (saved so far=%s) item=%s: %s", i, saved, item, e)
            return False, saved, str(e)

    if saved == 0 and questions_data:
        return False, 0, "किसी भी आइटम में question_text नहीं मिला। JSON में हर प्रश्न के लिए question_text ज़रूरी है।"
    logger.info("[OCR] save_questions_to_db: success saved=%s", saved)
    return True, saved, ""


def _parse_json_from_response(text):
    """Extract JSON from model response (may be inside ```json ... ``` or have extra text)."""
    text = (text or "").strip()
    # Try raw parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Try extract from markdown code block (```json ... ``` or ``` ... ```)
    match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', text)
    if match:
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            pass
    # Try find first complete {...} object
    start = text.find('{')
    if start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == '{':
                depth += 1
            elif text[i] == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : i + 1])
                    except json.JSONDecodeError:
                        break
    return None


def extract_questions_from_text(paper_id, raw_text):
    """
    पेस्ट किए गए PDF टेक्स्ट से Gemini द्वारा प्रश्न निकालकर DB में सेव करें.
    raw_text = user pasted text (Passage:, Q.No:, A/B/C/D, Correct Ans, Subject वाला)
    Returns: (success: bool, message: str, count: int)
    """
    logger.info("[OCR] extract_questions_from_text: paper_id=%s len(text)=%s", paper_id, len(raw_text or ""))

    api_key = getattr(settings, "GEMINI_API_KEY", "") or ""
    if not api_key:
        logger.error("[OCR] GEMINI_API_KEY missing")
        return False, "GEMINI_API_KEY .env में सेट करें", 0

    text = (raw_text or "").strip()
    if not text:
        return False, "टेक्स्ट खाली है। PDF का टेक्स्ट कॉपी करके पेस्ट करें।", 0

    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        config = {"temperature": 0.1}
        contents = TEXT_EXTRACT_PROMPT_PREFIX + text
        response_text = None

        for model_name in MODEL_FALLBACKS:
            try:
                logger.info("[OCR] Calling Gemini for pasted text (model=%s).", model_name)
                response = _generate_content_with_retry(client, model_name, contents, config)
                response_text = _response_text(response)
                break
            except Exception as e:
                err_str = str(e)
                if "404" in err_str or "NOT_FOUND" in err_str:
                    logger.warning("[OCR] Paste text: model %s returned 404, trying next.", model_name)
                    continue
                raise

        if response_text is None:
            return False, "सभी मॉडल 404 दिए: %s। API key चेक करें।" % ", ".join(MODEL_FALLBACKS), 0

        logger.info("[OCR] Gemini response length=%s", len(response_text or ""))
        if not response_text:
            logger.warning("[OCR] Gemini returned empty text for pasted content.")
            return False, "Gemini ने खाली जवाब दिया। टेक्स्ट फिर से पेस्ट करके जमा करें।", 0

        data = _parse_json_from_response(response_text)
        if not data:
            logger.warning("[OCR] Could not parse JSON. Response snippet: %s", response_text[:1500])
            return False, "जवाब में सही JSON नहीं मिला। टेक्स्ट छोटा करके (1–2 प्रश्न) फिर आज़माएं।", 0
        if "questions" not in data:
            logger.warning("[OCR] JSON has no 'questions'. Keys=%s. Snippet: %s", list(data.keys()) if isinstance(data, dict) else type(data), response_text[:1000])
            return False, "जवाब में 'questions' सूची नहीं मिली। टेक्स्ट में Passage, Q.No, A/B/C/D, Correct Ans होना चाहिए।", 0

        questions_list = data.get("questions", [])
        if not isinstance(questions_list, list):
            return False, "questions सूची नहीं मिली।", 0
        if not questions_list:
            return False, "कोई प्रश्न नहीं निकला। टेक्स्ट में Passage:, Q.No:, A, B, C, D, Correct Ans :, Subject : होना चाहिए।", 0

        logger.info("[OCR] Parsed %s questions from pasted text, saving to DB.", len(questions_list))
        ok, count, err = save_questions_to_db(paper_id, questions_list)
        if not ok:
            logger.error("[OCR] save_questions_to_db failed: %s", err)
            return False, err or "DB में सेव करते समय त्रुटि", count
        return True, f"{count} प्रश्न सेव हुए", count
    except Exception as e:
        err_str = str(e)
        if "404" in err_str or "NOT_FOUND" in err_str:
            logger.warning("[OCR] Paste text: model 404 NOT_FOUND. Try .env GEMINI_MODEL_1_5_FLASH_ID=models/gemini-1.5-flash")
            return False, "मॉडल नहीं मिला (404)। .env में GEMINI_MODEL_1_5_FLASH_ID=models/gemini-1.5-flash आज़माएं।", 0
        if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
            return False, "API quota पूरी। कुछ देर बाद दोबारा कोशिश करें।", 0
        logger.exception("[OCR] extract_questions_from_text failed: %s", e)
        return False, str(e), 0


def extract_questions_from_pdf(paper_id, pdf_path):
    """
    PDF से Gemini AI द्वारा प्रश्न निकालें और DB में सेव करें.
    pdf_path = path relative to MEDIA_ROOT or absolute path
    Returns: (success: bool, message: str, count: int)
    """
    logger.info("[OCR] extract_questions_from_pdf: paper_id=%s pdf_path=%s", paper_id, pdf_path)

    api_key = getattr(settings, 'GEMINI_API_KEY', '') or ''
    if not api_key:
        logger.error("[OCR] GEMINI_API_KEY missing in settings/.env")
        return False, "GEMINI_API_KEY .env में सेट करें", 0
    logger.info("[OCR] Step 1: API key present (len=%s)", len(api_key))

    base_dir = Path(settings.MEDIA_ROOT)
    full_path = base_dir / pdf_path if not Path(pdf_path).is_absolute() else Path(pdf_path)
    if not full_path.exists():
        logger.error("[OCR] Step 2: PDF file not found full_path=%s", full_path)
        return False, f"PDF फाइल नहीं मिली: {pdf_path}", 0
    logger.info("[OCR] Step 2: PDF exists full_path=%s size=%s", full_path, full_path.stat().st_size)

    from .pdf_text import questions_from_pdf
    parsed = questions_from_pdf(full_path)
    if parsed:
        logger.info("[OCR] PDF text parser found %s questions. Skipping Gemini.", len(parsed))
        ok, count, err = save_questions_to_db(paper_id, parsed)
        if ok:
            return True, f"{count} प्रश्न सेव हुए", count
        return False, err or "DB में सेव करते समय त्रुटि", count

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        config = {"temperature": 0.1}
        working_model = None  # Set after first successful chunk; reuse for rest

        # Step 3: Chunked processing — exactly CHUNK_PAGES (5) per request
        try:
            import fitz
            doc = fitz.open(str(full_path))
            page_count = len(doc)
            doc.close()
        except Exception as fitz_err:
            logger.warning("[OCR] PyMuPDF open failed, will try full PDF: %s", fitz_err)
            page_count = 0

        if page_count > 0:
            logger.info(
                "[OCR] Chunked mode: PDF has %s pages, %s pages per request. Model fallbacks: %s",
                page_count, CHUNK_PAGES, MODEL_FALLBACKS,
            )
            doc = fitz.open(str(full_path))
            total_saved = 0
            chunk_index = 0
            next_question_number = 1

            for start in range(0, page_count, CHUNK_PAGES):
                end = min(start + CHUNK_PAGES, page_count)
                chunk_index += 1
                parts = [CHUNK_PROMPT]
                for pi in range(start, end):
                    page = doc[pi]
                    pix = page.get_pixmap(dpi=150)
                    img_bytes = _pixmap_to_png_bytes(pix)
                    parts.append(types.Part.from_bytes(data=img_bytes, mime_type="image/png"))

                models_to_try = [working_model] if working_model else MODEL_FALLBACKS
                response_text = None
                model_used = None

                for model_name in models_to_try:
                    try:
                        logger.info("[OCR] Chunk %s: requesting pages %s–%s (model=%s)", chunk_index, start + 1, end, model_name)
                        response = _generate_content_with_retry(client, model_name, parts, config)
                        response_text = (getattr(response, "text", None) or "").strip()
                        model_used = model_name
                        break
                    except Exception as e:
                        err_str = str(e)
                        if "404" in err_str or "NOT_FOUND" in err_str:
                            logger.warning("[OCR] Chunk %s: model %s returned 404, trying next.", chunk_index, model_name)
                            continue
                        raise

                if not model_used or response_text is None:
                    doc.close()
                    return False, (
                        "सभी मॉडल 404 दिए: %s। API key या quota चेक करें।" % ", ".join(MODEL_FALLBACKS)
                    ), total_saved

                working_model = model_used

                if not response_text:
                    logger.warning("[OCR] Chunk %s: empty response, skipping.", chunk_index)
                    if end < page_count:
                        logger.info("[OCR] Sleeping for %ss to reset quota.", CHUNK_DELAY_SECONDS)
                        time.sleep(CHUNK_DELAY_SECONDS)
                    continue

                # Robust JSON parse: one bad chunk must not crash the whole loop
                try:
                    data = _parse_json_from_response(response_text)
                except Exception as parse_err:
                    logger.warning("[OCR] Chunk %s: JSON parse failed, skipping chunk: %s", chunk_index, parse_err)
                    if end < page_count:
                        logger.info("[OCR] Sleeping for %ss to reset quota.", CHUNK_DELAY_SECONDS)
                        time.sleep(CHUNK_DELAY_SECONDS)
                    continue

                if not data or "questions" not in data:
                    logger.warning("[OCR] Chunk %s: no 'questions' in response, skipping.", chunk_index)
                    if end < page_count:
                        logger.info("[OCR] Sleeping for %ss to reset quota.", CHUNK_DELAY_SECONDS)
                        time.sleep(CHUNK_DELAY_SECONDS)
                    continue

                chunk_q = data.get("questions", [])
                if not isinstance(chunk_q, list):
                    chunk_q = []
                for i, q in enumerate(chunk_q):
                    q["question_number"] = next_question_number + i
                next_question_number += len(chunk_q)

                # Immediate DB commit after each successful chunk
                logger.info("[OCR] Saving chunk %s to DB (%s questions).", chunk_index, len(chunk_q))
                ok, count, err = save_questions_to_db(paper_id, chunk_q)
                if not ok:
                    doc.close()
                    return False, err or "DB में सेव करते समय त्रुटि", total_saved + count
                total_saved += count
                logger.info("[OCR] Chunk %s saved. Total so far: %s.", chunk_index, total_saved)

                # Mandatory 70s sleep after every chunk to reset TPM quota (Free Tier)
                if end < page_count:
                    logger.info("[OCR] Sleeping for %ss to reset quota.", CHUNK_DELAY_SECONDS)
                    time.sleep(CHUNK_DELAY_SECONDS)

            doc.close()
            return True, f"{total_saved} प्रश्न सेव हुए", total_saved

        # Fallback: full PDF upload (छोटे PDF या जब chunked न चले)
        logger.info("[OCR] Step 3 fallback: Uploading full PDF to Gemini...")
        pdf_file = client.files.upload(file=str(full_path))
        time.sleep(3)
        response = None
        for model_name in MODEL_FALLBACKS:
            try:
                logger.info("[OCR] Step 4: Calling generate_content model=%s (full PDF)...", model_name)
                response = _generate_content_with_retry(
                    client, model_name, [EXTRACT_PROMPT, pdf_file], config
                )
                break
            except Exception as e:
                err_str = str(e)
                if "404" in err_str or "NOT_FOUND" in err_str:
                    logger.warning("[OCR] Full PDF: model %s returned 404, trying next.", model_name)
                    continue
                raise
        if response is None:
            return False, (
                "सभी मॉडल 404 दिए (full PDF): %s। API key चेक करें।" % ", ".join(MODEL_FALLBACKS)
            ), 0

        response_text = (getattr(response, "text", None) or "").strip()
        if not response_text:
            return False, "Gemini ने खाली जवाब दिया", 0
        data = _parse_json_from_response(response_text)
        if not data or "questions" not in data:
            return False, "Gemini का जवाब सही JSON नहीं था", 0
        questions_list = data["questions"]
        if not isinstance(questions_list, list):
            return False, "questions सूची नहीं मिली", 0
        ok, count, err = save_questions_to_db(paper_id, questions_list)
        if not ok:
            return False, err or "DB में सेव करते समय त्रुटि", count
        return True, f"{count} प्रश्न सेव हुए", count

    except Exception as e:
        logger.exception("[OCR] Exception: %s\n%s", e, traceback.format_exc())
        return False, str(e), 0
