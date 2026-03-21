# forms.py

from django import forms
from .models import Meet, Session, Official


class MeetCreateForm(forms.ModelForm):
    class Meta:
        model = Meet
        fields = [
            "name",
            "location",
            "start_date",
            "end_date",
            "description",
            "num_sessions",
            "course_type",
        ]

        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "name": forms.TextInput(attrs={"class": "form-control form-control-lg"}),
            "location": forms.TextInput(attrs={"class": "form-control form-control-lg"}),
            "num_sessions": forms.NumberInput(attrs={"class": "form-control w-25", "min": 1}),
            "course_type": forms.Select(attrs={"class": "form-select w-auto"}),
        }


    def clean(self):
        cleaned = super().clean()
        if cleaned["end_date"] < cleaned["start_date"]:
            raise forms.ValidationError("End date must be after start date")
        return cleaned

class SessionEditForm(forms.ModelForm):
    class Meta:
        model = Session
        fields = ['session_number', 'date', 'start_time', 'end_time', 'num_pools', 'has_relays']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'start_time': forms.TimeInput(attrs={'type': 'time', 'class': 'form-control'}),
            'end_time': forms.TimeInput(attrs={'type': 'time', 'class': 'form-control'}),
            'num_pools': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 10}),
            'has_relays': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

class CSVUploadForm(forms.Form):
    file = forms.FileField()
