from django.shortcuts import render

def terms_of_use(request):
    return render(request, 'legal/terms_of_use.html')

def medical_disclaimer(request):
    return render(request, 'legal/medical_disclaimer.html')

def privacy_policy(request):
    return render(request, 'legal/privacy_policy.html')

def patient_agreement(request):
    return render(request, 'legal/patient_agreement.html')

def health_data_consent(request):
    return render(request, 'legal/health_data_consent.html')

def risk_acknowledgment(request):
    return render(request, 'legal/risk_acknowledgment.html')

def refund_policy(request):
    return render(request, 'legal/refund_cancellation.html')

def complaints(request):
    return render(request, 'legal/complaints.html')

def cookie_policy(request):
    return render(request, 'legal/cookie_policy.html')

def accessibility(request):
    return render(request, 'legal/accessibility.html')

def acceptable_use(request):
    return render(request, 'legal/acceptable_use.html')


# Hospital & Provider Terms and Policies
def provider_terms(request):
    return render(request, 'legal/provider_terms.html', {'active_policy': 'provider_terms'})


def provider_credentialing(request):
    return render(request, 'legal/provider_credentialing.html', {'active_policy': 'provider_credentialing'})


def provider_payments(request):
    return render(request, 'legal/provider_payments.html', {'active_policy': 'provider_payments'})


def provider_cancellations(request):
    return render(request, 'legal/provider_cancellations.html', {'active_policy': 'provider_cancellations'})


def provider_patient_safety(request):
    return render(request, 'legal/provider_patient_safety.html', {'active_policy': 'provider_patient_safety'})


def provider_data_protection(request):
    return render(request, 'legal/provider_data_protection.html', {'active_policy': 'provider_data_protection'})


def provider_listing_standards(request):
    return render(request, 'legal/provider_listing_standards.html', {'active_policy': 'provider_listing_standards'})


def provider_ethics(request):
    return render(request, 'legal/provider_ethics.html', {'active_policy': 'provider_ethics'})


def provider_liability(request):
    return render(request, 'legal/provider_liability.html', {'active_policy': 'provider_liability'})


def provider_disputes(request):
    return render(request, 'legal/provider_disputes.html', {'active_policy': 'provider_disputes'})


def platform_disclaimer(request):
    return render(request, 'legal/platform_disclaimer.html', {'active_policy': 'platform_disclaimer'})
