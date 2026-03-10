"""
Models for MPTET Exam - Question, Answer (options), correct answer.
Structure ensures no mismatch: each AnswerOption is FK to Question,
correct_answer stored in Question references option_key (A/B/C/D).
"""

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

    class Meta:
        ordering = ['-year', '-paper_set', '-created_at']

    def __str__(self):
        return f"{self.year} - Set {self.paper_set}" + (f" ({self.title})" if self.title else "")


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
