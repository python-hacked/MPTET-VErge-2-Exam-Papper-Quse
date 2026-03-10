from django import forms
from datetime import datetime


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
