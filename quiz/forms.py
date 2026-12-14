from datetime import datetime

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.contrib.auth.validators import UnicodeUsernameValidator

from .models import UserProfile
from .services.predict_paper import EXAMS


def get_year_choices():
    """वर्ष के विकल्प - 2018 से अगले साल तक"""
    current = datetime.now().year
    return [(y, str(y)) for y in range(current, 2017, -1)]


class PDFUploadForm(forms.Form):
    """Form for uploading PDF question paper."""
    year = forms.TypedChoiceField(
        choices=get_year_choices,
        coerce=int,
        label='वर्ष चुनें',
        help_text='पेपर किस वर्ष का है?',
        widget=forms.Select(attrs={'class': 'form-input'})
    )
    paper_set = forms.ChoiceField(
        choices=[
            ('', '-- सेट चुनें --'),
            ('A', 'Set A'),
            ('B', 'Set B'),
            ('C', 'Set C'),
            ('D', 'Set D'),
        ],
        label='पेपर सेट चुनें',
        help_text='कौन सा सेट है?',
        widget=forms.Select(attrs={'class': 'form-input'})
    )
    title = forms.CharField(
        max_length=255,
        required=False,
        label='पेपर का नाम (वैकल्पिक)',
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'जैसे: Gen. Hindi - Hindi Lang PM 4',
        })
    )
    pdf_file = forms.FileField(
        label='PDF फाइल चुनें',
        help_text='केवल PDF फाइलें स्वीकार की जाती हैं',
        widget=forms.FileInput(attrs={
            'class': 'form-input',
            'accept': 'application/pdf,.pdf',
        })
    )

    def clean_pdf_file(self):
        f = self.cleaned_data.get('pdf_file')
        if f and not f.name.lower().endswith('.pdf'):
            raise forms.ValidationError('कृपया केवल PDF फाइल अपलोड करें।')
        return f

    def clean_paper_set(self):
        val = self.cleaned_data.get('paper_set')
        if not val:
            raise forms.ValidationError('कृपया पेपर सेट चुनें।')
        return val


class PasteTextForm(forms.Form):
    """Form for pasting PDF text directly — AI extracts questions and saves to DB."""
    year = forms.TypedChoiceField(
        choices=get_year_choices,
        coerce=int,
        label='वर्ष चुनें',
        widget=forms.Select(attrs={'class': 'form-input'})
    )
    paper_set = forms.ChoiceField(
        choices=[
            ('', '-- सेट चुनें --'),
            ('A', 'Set A'),
            ('B', 'Set B'),
            ('C', 'Set C'),
            ('D', 'Set D'),
        ],
        label='पेपर सेट',
        widget=forms.Select(attrs={'class': 'form-input'})
    )
    title = forms.CharField(
        max_length=255,
        required=False,
        label='पेपर का नाम (वैकल्पिक)',
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'जैसे: Gen. Hindi - Hindi Lang PM 4',
        })
    )
    pasted_text = forms.CharField(
        label='PDF का टेक्स्ट यहाँ पेस्ट करें',
        widget=forms.Textarea(attrs={
            'class': 'form-input',
            'rows': 18,
            'placeholder': 'Passage: ... Q.No: 1 ... A ... B ... C ... D ... Correct Ans : A ... Subject : ...',
        }),
        required=True,
    )

    def clean_paper_set(self):
        val = self.cleaned_data.get('paper_set')
        if not val:
            raise forms.ValidationError('कृपया पेपर सेट चुनें।')
        return val

    def clean_pasted_text(self):
        t = (self.cleaned_data.get('pasted_text') or '').strip()
        if len(t) < 50:
            raise forms.ValidationError('कृपया कम से कम कुछ प्रश्न वाला टेक्स्ट पेस्ट करें।')
        return t


class PredictPapersForm(forms.Form):
    """Several past-year PDFs. The files themselves are read from request.FILES."""
    exam = forms.ChoiceField(
        choices=[(key, meta['label']) for key, meta in EXAMS.items()],
        initial='mptet-varg-2',
        label='Kaun si exam',
        widget=forms.Select(attrs={'class': 'form-input'}),
    )


class StudentLoginForm(AuthenticationForm):
    username = forms.CharField(
        label='Username',
        widget=forms.TextInput(attrs={'class': 'form-input', 'autofocus': True, 'placeholder': 'Username'}),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Password'}),
    )


class StudentRegisterForm(forms.Form):
    full_name = forms.CharField(
        max_length=150,
        label='Full name',
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Your name'}),
    )
    username = forms.CharField(
        max_length=150,
        label='Username',
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Username'}),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Password'}),
    )
    password2 = forms.CharField(
        label='Confirm password',
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Repeat password'}),
    )
    role = forms.ChoiceField(
        label='Account type',
        choices=[
            (UserProfile.STUDENT, 'Student'),
            (UserProfile.TEACHER, 'Teacher'),
            (UserProfile.ADMIN, 'Admin'),
        ],
        widget=forms.Select(attrs={'class': 'form-input'}),
    )

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        if not username:
            raise forms.ValidationError('Username is required.')
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('This username is already taken.')
        UnicodeUsernameValidator()(username)
        return username

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        password2 = cleaned.get('password2')
        if password and password2 and password != password2:
            self.add_error('password2', 'Passwords do not match.')
        return cleaned

    def save(self):
        role = self.cleaned_data['role']
        user = User.objects.create_user(
            username=self.cleaned_data['username'],
            password=self.cleaned_data['password'],
            first_name=self.cleaned_data['full_name'].strip(),
            is_staff=role == UserProfile.ADMIN,
        )
        UserProfile.objects.create(user=user, role=role)
        return user
