from django import forms
from .models import User
from hospitals.models import Hospital

from django.contrib.auth.forms import UserCreationForm, PasswordResetForm, PasswordChangeForm

class CustomPasswordChangeForm(PasswordChangeForm):
    def clean(self):
        cleaned_data = super().clean()
        old_password = cleaned_data.get('old_password')
        new_password1 = cleaned_data.get('new_password1')
        
        if old_password and new_password1 and old_password == new_password1:
            raise forms.ValidationError(
                "New password cannot be the same as your current password."
            )
        return cleaned_data

class CustomPasswordResetForm(PasswordResetForm):
    def clean_email(self):
        email = self.cleaned_data.get('email')
        if not User.objects.filter(email=email).exists():
            raise forms.ValidationError("There is no account registered with this email address.")
        return email
class RegisterForm(UserCreationForm):

    hospital_name = forms.CharField(required=False)
    hospital_city = forms.CharField(required=False)
    hospital_address = forms.CharField(required=False)
    hospital_description = forms.CharField(required=False, widget=forms.Textarea)
    hospital_established_year = forms.IntegerField(required=False)
    hospital_beds_count = forms.IntegerField(required=False, min_value=1)
    hospital_international_patients = forms.IntegerField(required=False, min_value=0)
    hospital_certificate = forms.FileField(required=False)
    hospital_accreditation = forms.ChoiceField(choices=Hospital.ACCREDITATION_CHOICES, required=False)

    agree_terms = forms.BooleanField(
        required=True, 
        error_messages={'required': 'You must read and agree to the Terms of Use, Patient Agreement, and Privacy Policy.'}
    )
    agree_age = forms.BooleanField(
        required=True, 
        error_messages={'required': 'You must confirm that you are at least 18 years old and legally able to enter this agreement.'}
    )
    agree_marketing = forms.BooleanField(required=False)

    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "username",
            "email",
            "role",
            "phone",
            "country",
            "password1",
            "password2"
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Restrict public registration to only Patient and Hospital roles
        self.fields['role'].choices = [
            ('PATIENT', 'Patient'),
            ('HOSPITAL', 'Hospital'),
        ]

        for field in self.fields.values():
            field.widget.attrs.update({
                "class": "w-full border border-gray-300 rounded-md px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
            })

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get('role')
        first_name = cleaned_data.get('first_name')
        last_name = cleaned_data.get('last_name')

        if role == 'PATIENT':
            if not first_name:
                self.add_error('first_name', 'First name is required for patient accounts.')
            if not last_name:
                self.add_error('last_name', 'Last name is required for patient accounts.')

        if role == 'HOSPITAL':
            if not cleaned_data.get('hospital_name'):
                self.add_error('hospital_name', 'This field is required for hospitals.')
            if not cleaned_data.get('hospital_city'):
                self.add_error('hospital_city', 'This field is required for hospitals.')
            if not cleaned_data.get('hospital_address'):
                self.add_error('hospital_address', 'This field is required for hospitals.')
            if not cleaned_data.get('hospital_description'):
                self.add_error('hospital_description', 'This field is required for hospitals.')
            if not cleaned_data.get('hospital_established_year'):
                self.add_error('hospital_established_year', 'This field is required for hospitals.')
            if cleaned_data.get('hospital_beds_count') is None:
                self.add_error('hospital_beds_count', 'Please enter the number of beds.')
            if cleaned_data.get('hospital_international_patients') is None:
                self.add_error('hospital_international_patients', 'Please enter the annual international patients count.')
            if not self.files.get('hospital_certificate'):
                self.add_error('hospital_certificate', 'Certificate document is mandatory for hospitals.')
            if not cleaned_data.get('hospital_accreditation'):
                self.add_error('hospital_accreditation', 'Please select your primary accreditation.')
        return cleaned_data

    def clean_hospital_certificate(self):
        certificate = self.cleaned_data.get('hospital_certificate')
        if certificate:
            import os
            ext = os.path.splitext(certificate.name)[1].lower()
            valid_extensions = ['.pdf', '.jpg', '.jpeg', '.png']
            if ext not in valid_extensions:
                raise forms.ValidationError("Unsupported file format. Only PDF, JPG, JPEG, and PNG are allowed.")
        return certificate

class StaffInvitationForm(forms.ModelForm):
    class Meta:
        from .models import StaffInvitation
        model = StaffInvitation
        fields = ['email', 'role']
        
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = [
            ('ADMIN', 'Admin'),
            ('COORDINATOR', 'Coordinator'),
        ]
        for field in self.fields.values():
            field.widget.attrs.update({
                "class": "w-full bg-slate-50 border border-slate-200 rounded-xl px-4 py-3 text-slate-800 focus:bg-white focus:border-sky-500 outline-none"
            })

class StaffSignupForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "username"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].required = True
        self.fields['last_name'].required = True
        for field in self.fields.values():
            field.widget.attrs.update({
                "class": "w-full border border-gray-300 rounded-md px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
            })
    


class ProfileForm(forms.ModelForm):
    remove_avatar = forms.BooleanField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'phone', 'country', 'avatar']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        if self.instance.role == 'HOSPITAL':
            self.fields['first_name'].label = "Admin First Name"
            self.fields['last_name'].label = "Admin Last Name"
            self.fields['first_name'].required = False
            self.fields['last_name'].required = False


        # If the user is a hospital, show hospital-specific fields
        if hasattr(self.instance, 'hospital'):
            self.fields['hospital_name'] = forms.CharField(
                initial=self.instance.hospital.name, label="Hospital Name"
            )
            self.fields['hospital_address'] = forms.CharField(
                initial=self.instance.hospital.address, label="Address"
            )
            self.fields['hospital_city'] = forms.CharField(
                initial=self.instance.hospital.city, label="City"
            )
            self.fields['hospital_description'] = forms.CharField(
                initial=self.instance.hospital.description, label="Description", widget=forms.Textarea
            )
            self.fields['hospital_beds_count'] = forms.IntegerField(
                initial=self.instance.hospital.beds_count, label="Total Beds", min_value=1
            )
            self.fields['hospital_international_patients'] = forms.IntegerField(
                initial=self.instance.hospital.international_patients, label="International Patients", min_value=0
            )

        # If the user is a patient, show patient-specific fields
        elif hasattr(self.instance, 'patientprofile'):
            self.fields['date_of_birth'] = forms.DateField(
                initial=self.instance.patientprofile.date_of_birth,
                required=False,
                widget=forms.DateInput(attrs={'type': 'date'})
            )
            self.fields['medical_history'] = forms.CharField(
                initial=self.instance.patientprofile.medical_history,
                required=False,
                widget=forms.Textarea
            )

    def save(self, commit=True):
        user = super().save(commit=commit)
        if self.cleaned_data.get('remove_avatar'):
            user.avatar = None
            if commit:
                user.save()
                
        if hasattr(user, 'hospital'):
            hospital = user.hospital
            hospital.name = self.cleaned_data.get('hospital_name')
            hospital.address = self.cleaned_data.get('hospital_address')
            hospital.city = self.cleaned_data.get('hospital_city')
            hospital.description = self.cleaned_data.get('hospital_description')
            if self.cleaned_data.get('hospital_beds_count') is not None:
                hospital.beds_count = self.cleaned_data.get('hospital_beds_count')
            if self.cleaned_data.get('hospital_international_patients') is not None:
                hospital.international_patients = self.cleaned_data.get('hospital_international_patients')
            hospital.save()
        elif hasattr(user, 'patientprofile'):
            profile = user.patientprofile
            profile.date_of_birth = self.cleaned_data.get('date_of_birth')
            profile.medical_history = self.cleaned_data.get('medical_history')
            profile.save()
        return user

    def clean_avatar(self):
        avatar = self.cleaned_data.get('avatar')
        if avatar:
            from django.core.files.images import get_image_dimensions
            try:
                w, h = get_image_dimensions(avatar)
                if w and h:
                    if w < 200 or h < 200:
                        raise forms.ValidationError("Image resolution is too low. Minimum 200x200 pixels required.")
                    ratio = w / h
                    if ratio < 0.3 or ratio > 3.0:
                        raise forms.ValidationError("Image aspect ratio is too extreme. Please upload a more balanced image.")
            except Exception:
                pass
        return avatar