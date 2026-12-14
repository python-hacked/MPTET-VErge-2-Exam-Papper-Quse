"""Read questions straight from a text-based exam PDF. No AI call."""

import re
from pathlib import Path

_CODE = re.compile(r"^\d+[A-Za-z]\d+\s*")
_CORRECT = re.compile(r"Correct\s+Ans\s*:\s*([A-D])", re.I)
_SUBJECT = re.compile(r"Subject\s*:\s*(.+)", re.I)


def questions_from_pdf(pdf_path):
    """Return a list of question dicts, or [] if this PDF has no Q.No blocks."""
    path = Path(pdf_path)
    if not path.exists():
        return []
    try:
        import fitz
    except ImportError:
        return []
    doc = fitz.open(str(path))
    try:
        text = "\n".join(page.get_text("text") for page in doc)
    finally:
        doc.close()
    return questions_from_text(text)


def questions_from_text(text):
    text = (text or "").replace("\u00a0", " ")
    if "Q.No" not in text and "Q. No" not in text:
        return []
    parts = re.split(r"Q\s*\.\s*No\s*:\s*", text)
    questions = []
    for part in parts[1:]:
        item = _parse_block(part)
        if item:
            questions.append(item)
    return questions


def _parse_block(part):
    lines = [line.strip() for line in part.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return None
    number_match = re.match(r"(\d+)\s*(.*)", lines[0])
    if not number_match:
        return None
    question_number = int(number_match.group(1))
    if number_match.group(2):
        lines[0] = number_match.group(2)
    else:
        lines = lines[1:]

    marks = {key: _line_index(lines, 0, key) for key in ("A", "B", "C", "D")}
    if any(index < 0 for index in marks.values()):
        return None
    if not (marks["A"] < marks["B"] < marks["C"] < marks["D"]):
        return None

    question = _clean_question(" ".join(lines[: marks["A"]]))
    if not question:
        return None
    options = {
        "A": _join(lines, marks["A"] + 1, marks["B"]),
        "B": _join(lines, marks["B"] + 1, marks["C"]),
        "C": _join(lines, marks["C"] + 1, marks["D"]),
        "D": _join(lines, marks["D"] + 1, len(lines)),
    }
    tail = lines[marks["D"] + 1 :]
    correct = ""
    subject = ""
    passage_lines = []
    seen_passage = False
    option_end = None
    for index, line in enumerate(tail):
        found = _CORRECT.search(line)
        if found and not correct:
            correct = found.group(1).upper()
            option_end = index
            continue
        subject_match = _SUBJECT.search(line)
        if subject_match and not subject:
            subject = subject_match.group(1).strip()
            continue
        if line.lower().startswith("passage"):
            seen_passage = True
            rest = re.sub(r"(?i)^passage\s*:?\s*", "", line).strip()
            if rest:
                passage_lines.append(rest)
            continue
        if seen_passage:
            passage_lines.append(line)
    if option_end is not None:
        options["D"] = _join(tail, 0, option_end) or options["D"]
        options["D"] = re.sub(r"(?i)correct\s+ans\s*:.*", "", options["D"]).strip()
    if correct not in ("A", "B", "C", "D"):
        return None
    options = {key: value or "—" for key, value in options.items()}
    return {
        "question_number": question_number,
        "question_text": question,
        "passage": " ".join(passage_lines).strip(),
        "subject": subject[:200],
        "options": options,
        "correct_answer": correct,
    }


def _line_index(lines, start, key):
    for index in range(start, len(lines)):
        if lines[index] == key:
            return index
    return -1


def _join(lines, start, end):
    return re.sub(r"\s+", " ", " ".join(lines[start:end])).strip()


def _clean_question(text):
    text = _CODE.sub("", text).strip()
    return re.sub(r"\s+", " ", text).strip()
