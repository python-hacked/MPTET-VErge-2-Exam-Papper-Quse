# MPTET Verge 2 Exam - Quiz Application

Django-based online quiz app with PDF upload, OCR (Gemini AI), and exam UI.

## Setup

```bash
# Create venv
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# Install
pip install -r requirements.txt

# Copy env
cp .env.example .env
# Edit .env - add GEMINI_API_KEY, DB vars if needed

# Migrate (already done if you ran earlier)
python manage.py migrate

# Run
python manage.py runserver
```

## .env Variables

| Variable | Description |
|----------|-------------|
| `GEMINI_API_KEY` | Gemini API key for OCR extraction |
| `DB_NAME` | Database name (default: db.sqlite3 for SQLite) |
| `DB_ENGINE` | `postgresql` or `mysql` for other DBs |
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | For PostgreSQL/MySQL |

## Models

- **QuestionPaper** – Uploaded paper
- **Question** – question_text, passage, subject, correct_answer (A/B/C/D)
- **AnswerOption** – 4 options per question (A,B,C,D), FK to Question

## OCR Integration

Add Gemini call in `quiz/services/ocr_gemini.py` → `extract_questions_from_pdf()`.
Use `save_questions_to_db(paper_id, questions_list)` to save parsed data.
