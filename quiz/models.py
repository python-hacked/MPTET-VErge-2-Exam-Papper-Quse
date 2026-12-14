"""
Models for MPTET Exam - Question, Answer (options), correct answer.
Structure ensures no mismatch: each AnswerOption is FK to Question,
correct_answer stored in Question references option_key (A/B/C/D).
"""

from django.conf import settings
from django.db import models


class QuestionPaper(models.Model):
    """Uploaded question paper (PDF) - one per upload."""
    year = models.PositiveIntegerField(help_text="पेपर का वर्ष", default=2024)
    paper_set = models.CharField(
        max_length=20,
        help_text="पेपर सेट (जैसे Set A, Set B)",
        default='A',
        choices=[
            ('A', 'Set A'),
            ('B', 'Set B'),
            ('C', 'Set C'),
            ('D', 'Set D'),
        ]
    )
    title = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    source_file = models.CharField(max_length=500, blank=True)
    duration_minutes = models.PositiveIntegerField(default=120, help_text="Test duration in minutes")
    language = models.CharField(max_length=10, default='hi')
    is_predicted = models.BooleanField(default=False)
    exam_name = models.CharField(max_length=120, blank=True, default='')
    prediction_note = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-year', '-paper_set', '-created_at']

    def __str__(self):
        return f"{self.year} - Set {self.paper_set}" + (f" ({self.title})" if self.title else "")

    @property
    def display_title(self):
        title = (self.title or '').strip()
        if title:
            return title
        return f"MPTET {self.year} Set {self.paper_set}"

    @property
    def source_name(self):
        name = (self.source_file or '').replace('\\', '/').split('/')[-1]
        return name or 'PDF'


class Question(models.Model):
    """
    Single question - passage (description) and question text separate.
    correct_answer = 'A'|'B'|'C'|'D' - must match one AnswerOption.option_key.
    """
    question_paper = models.ForeignKey(
        QuestionPaper,
        on_delete=models.CASCADE,
        related_name='questions'
    )
    question_number = models.PositiveIntegerField(help_text="Q.No from PDF")
    # Passage/description - optional, can be long
    passage = models.TextField(blank=True)
    # Actual question text
    question_text = models.TextField()
    subject = models.CharField(max_length=200, blank=True)
    # Correct option: A, B, C, or D - must match AnswerOption.option_key
    correct_answer = models.CharField(max_length=1, choices=[
        ('A', 'A'), ('B', 'B'), ('C', 'C'), ('D', 'D'),
    ])

    class Meta:
        ordering = ['question_paper', 'question_number']
        unique_together = [['question_paper', 'question_number']]

    def __str__(self):
        return f"Q{self.question_number}: {self.question_text[:50]}..."


class AnswerOption(models.Model):
    """
    One option (A/B/C/D) for a question. Each Question has 4 AnswerOptions.
    option_key ensures correct linking - no mismatch with other questions.
    """
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='options'
    )
    option_key = models.CharField(max_length=1, choices=[
        ('A', 'A'), ('B', 'B'), ('C', 'C'), ('D', 'D'),
    ])
    option_text = models.TextField()

    class Meta:
        ordering = ['question', 'option_key']
        unique_together = [['question', 'option_key']]

    def __str__(self):
        return f"Q{self.question_id} - {self.option_key}"


class UserProfile(models.Model):
    STUDENT = 'student'
    TEACHER = 'teacher'
    ADMIN = 'admin'
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    role = models.CharField(
        max_length=20,
        choices=[
            (STUDENT, 'Student'),
            (TEACHER, 'Teacher'),
            (ADMIN, 'Admin'),
        ],
        default=STUDENT,
    )

    def __str__(self):
        return f"{self.user} ({self.role})"


class TestAttempt(models.Model):
    """One student sitting of a paper. Score is stored when the test is submitted."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='test_attempts',
    )
    paper = models.ForeignKey(
        QuestionPaper,
        on_delete=models.CASCADE,
        related_name='attempts',
    )
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    time_taken_seconds = models.PositiveIntegerField(default=0)
    score = models.PositiveIntegerField(default=0)
    correct_count = models.PositiveIntegerField(default=0)
    incorrect_count = models.PositiveIntegerField(default=0)
    unattempted_count = models.PositiveIntegerField(default=0)
    marked_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['user', 'paper', 'submitted_at']),
        ]

    def __str__(self):
        state = 'submitted' if self.submitted_at else 'in progress'
        return f"{self.user} · {self.paper} · {state}"

    @property
    def is_submitted(self):
        return self.submitted_at is not None


class AttemptAnswer(models.Model):
    """Selected option for one question inside an attempt. Correct answer stays on Question."""
    attempt = models.ForeignKey(
        TestAttempt,
        on_delete=models.CASCADE,
        related_name='answers',
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='attempt_answers',
    )
    selected_option = models.CharField(max_length=1, blank=True, default='')
    marked_for_review = models.BooleanField(default=False)
    visited = models.BooleanField(default=False)

    class Meta:
        ordering = ['question__question_number']
        unique_together = [['attempt', 'question']]

    def __str__(self):
        return f"Attempt {self.attempt_id} Q{self.question_id} {self.selected_option or '-'}"
