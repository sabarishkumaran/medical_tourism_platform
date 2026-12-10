from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import render, redirect, get_object_or_404
from inquiries.models import MedicalDocument, Inquiry, Quote
from .forms import InquiryForm, QuoteForm
from accounts.decorators import hospital_required
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, Http404
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.urls import reverse

@login_required
@hospital_required
def respond_inquiry(request, inquiry_id):
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    hospital = request.user.hospital

    # Double check if this hospital should be responding
    if inquiry.hospital and inquiry.hospital != hospital:
        raise PermissionDenied("This inquiry belongs to a different hospital.")

    # Fetch existing quote if any
    quote = Quote.objects.filter(inquiry=inquiry, hospital=hospital).first()
    quote_already_sent = inquiry.status != "NEW"

    if request.method == "POST":
        if quote_already_sent:
            return redirect('hospital_dashboard')

        form = QuoteForm(request.POST, request.FILES, instance=quote)
        if form.is_valid():
            quote = form.save(commit=False)
            quote.inquiry = inquiry
            quote.hospital = hospital
            quote.save()

            # Process dynamic sittings
            from .models import QuoteSitting
            QuoteSitting.objects.filter(quote=quote).delete()
            
            sitting_prices = request.POST.getlist('sitting_price[]')
            sitting_descriptions = request.POST.getlist('sitting_desc[]')
            
            if sitting_prices and sitting_descriptions:
                from decimal import Decimal
                total_price = Decimal('0.00')
                for i, (price, desc) in enumerate(zip(sitting_prices, sitting_descriptions)):
                    if price.strip() and desc.strip():
                        qs = QuoteSitting.objects.create(
                            quote=quote,
                            sitting_number=i+1,
                            description=desc,
                            price=price
                        )
                        total_price += Decimal(price)
                # Update total quote price to sum of sittings if provided
                if total_price > 0:
                    quote.price = total_price
                    quote.save()
            else:
                QuoteSitting.objects.create(
                    quote=quote,
                    sitting_number=1,
                    description="Full Treatment",
                    price=quote.price
                )

            inquiry.status = "QUOTE_SENT"
            inquiry.save()
            
            from .utils import log_inquiry_event
            log_inquiry_event(inquiry, request.user, "Quote Sent", f"Hospital sent a quote for ${quote.price}.")

            return redirect('hospital_dashboard')
    else:
        form = QuoteForm(instance=quote)

    return render(request, "respond_inquiry.html", {
        "form": form,
        "inquiry": inquiry,
        "quote_already_sent": quote_already_sent,
        "quote": quote
    })


@login_required
def submit_inquiry(request):
    if request.user.role != 'PATIENT':
        raise PermissionDenied("Only patients can submit inquiries.")

    from hospitals.models import Hospital

    initial_data = {}
    
    hospital_id = request.GET.get('hospital_id')
    if hospital_id:
        hospital = Hospital.objects.filter(id=hospital_id).first()
        if hospital:
            initial_data['hospital'] = hospital
            initial_data['preferred_country'] = hospital.user.country
            
    package_id = request.GET.get('package_id')
    if package_id:
        from hospitals.models import TreatmentPackage
        package = TreatmentPackage.objects.select_related('treatment', 'hospital').filter(id=package_id).first()
        if package:
            initial_data = {
                'treatment': package.treatment,
                'hospital': package.hospital,
                'package': package,
                'budget': int(package.price),
                'preferred_country': package.hospital.user.country
            }

    hospitals_list = Hospital.objects.filter(status='APPROVED')

    if request.method == "POST":
        form = InquiryForm(request.POST, request.FILES)
        if form.is_valid():
            inquiry = form.save(commit=False)
            
            if request.user.is_authenticated:
                inquiry.patient = request.user
            
            inquiry.save()
            
            from .utils import log_inquiry_event
            log_inquiry_event(inquiry, request.user if request.user.is_authenticated else None, "Inquiry Submitted", "Patient submitted a new inquiry.")

            files = request.FILES.getlist("documents")
            for file in files:
                MedicalDocument.objects.create(
                    inquiry=inquiry,
                    file=file
                )

            if request.headers.get('HX-Request'):
                return render(request, "partials/inquiry_success.html")

            return redirect("patient_dashboard")
    else:
        form = InquiryForm(initial=initial_data)
        
        # Filter treatments if hospital is pre-selected
        if hospital_id and 'hospital' in initial_data:
            from hospitals.models import TreatmentPackage
            from treatments.models import Treatment
            treatment_ids = TreatmentPackage.objects.filter(
                hospital=initial_data['hospital']
            ).values_list('treatment_id', flat=True)
            
            form.fields['treatment'].queryset = Treatment.objects.filter(id__in=treatment_ids).order_by('name')

    if request.headers.get('HX-Request') and request.method == "POST":
        return render(request, "submit_inquiry.html", {"form": form, "hospitals_list": hospitals_list})

    return render(request, "submit_inquiry.html", {"form": form, "hospitals_list": hospitals_list})

def load_hospital_treatments(request):
    hospital_id = request.GET.get('hospital')
    if hospital_id:
        from hospitals.models import TreatmentPackage
        from treatments.models import Treatment
        treatment_ids = TreatmentPackage.objects.filter(
            hospital_id=hospital_id
        ).values_list('treatment_id', flat=True)
        treatments = Treatment.objects.filter(id__in=treatment_ids).order_by('name')
    else:
        from treatments.models import Treatment
        treatments = Treatment.objects.all().order_by('name')
        
    return render(request, "partials/treatment_options.html", {"treatments": treatments})

@login_required
def get_treatment_price(request):
    treatment_id = request.GET.get('treatment')
    hospital_id = request.GET.get('hospital')

    from django.http import JsonResponse

    if not treatment_id:
        return JsonResponse({"price": None})

    price = None
    from hospitals.models import TreatmentPackage
    if treatment_id and hospital_id:
        package = TreatmentPackage.objects.filter(treatment_id=treatment_id, hospital_id=hospital_id).first()
        if package:
            price = int(package.price)
    
    if not price and treatment_id:
        # If no specific package exists or no hospital is selected, calculate the average price for the treatment
        from django.db.models import Avg
        avg_price = TreatmentPackage.objects.filter(treatment_id=treatment_id).aggregate(Avg('price'))['price__avg']
        if avg_price:
            price = int(avg_price)
    
    return JsonResponse({"price": price})

@login_required
def inquiry_hub(request):
    if request.user.role not in ['ADMIN', 'COORDINATOR'] and not request.user.is_superuser:
        raise PermissionDenied("Unauthorized access.")
        
    inquiries_list = Inquiry.objects.select_related('patient', 'treatment', 'hospital').all().order_by('-created_at')
    
    q = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    sort = request.GET.get('sort')
    
    if q:
        from django.db.models import Q
        inquiries_list = inquiries_list.filter(
            Q(patient__first_name__icontains=q) |
            Q(patient__last_name__icontains=q) |
            Q(patient__username__icontains=q) |
            Q(treatment__name__icontains=q) |
            Q(hospital__name__icontains=q)
        )
        
    if status:
        inquiries_list = inquiries_list.filter(status=status)
        
    if sort == 'oldest':
        inquiries_list = inquiries_list.order_by('created_at')
    elif sort == 'patient_asc':
        inquiries_list = inquiries_list.order_by('patient__first_name', 'patient__last_name', '-created_at')
    elif sort == 'patient_desc':
        inquiries_list = inquiries_list.order_by('-patient__first_name', '-patient__last_name', '-created_at')
    elif sort == 'treatment_asc':
        inquiries_list = inquiries_list.order_by('treatment__name', '-created_at')
    elif sort == 'treatment_desc':
        inquiries_list = inquiries_list.order_by('-treatment__name', '-created_at')
    elif sort == 'hospital_asc':
        inquiries_list = inquiries_list.order_by('hospital__name', '-created_at')
    elif sort == 'hospital_desc':
        inquiries_list = inquiries_list.order_by('-hospital__name', '-created_at')
    elif sort == 'status_asc':
        inquiries_list = inquiries_list.order_by('status', '-created_at')
    elif sort == 'status_desc':
        inquiries_list = inquiries_list.order_by('-status', '-created_at')
    else:
        inquiries_list = inquiries_list.order_by('-created_at')

    paginator = Paginator(inquiries_list, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        "page_obj": page_obj,
        "q": q,
        "status": status,
        "sort": sort,
        "STATUS_CHOICES": Inquiry.STATUS_CHOICES,
    }
    
    if request.headers.get('HX-Request'):
        return render(request, "partials/admin_inquiry_grid.html", context)
        
    return render(request, "admin_inquiries_list.html", context)

@login_required
def contact_messages_hub(request):
    if request.user.role not in ['ADMIN', 'COORDINATOR'] and not request.user.is_superuser:
        raise PermissionDenied("Unauthorized access.")

    from .models import ContactMessage
    from django.contrib import messages
    from accounts.models import User

    message_type = request.GET.get('type', 'guest')
    patient_emails = User.objects.filter(role='PATIENT').values('email')
    
    if message_type == 'auth':
        messages_all = ContactMessage.objects.filter(email__in=patient_emails)
    else:
        messages_all = ContactMessage.objects.exclude(email__in=patient_emails)
        
    q = request.GET.get('q', '').strip()
    if q:
        from django.db.models import Q
        messages_all = messages_all.filter(
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(email__icontains=q) |
            Q(message__icontains=q)
        )
        
    sort = request.GET.get('sort')
    if sort == 'oldest':
        messages_all = messages_all.order_by('created_at')
    elif sort == 'status_asc':
        messages_all = messages_all.order_by('is_read', '-created_at')
    elif sort == 'status_desc':
        messages_all = messages_all.order_by('-is_read', '-created_at')
    elif sort == 'sender_asc':
        messages_all = messages_all.order_by('first_name', 'last_name', '-created_at')
    elif sort == 'sender_desc':
        messages_all = messages_all.order_by('-first_name', '-last_name', '-created_at')
    else:
        messages_all = messages_all.order_by('-created_at')
    
    if request.method == "POST":
        message_id = request.POST.get('message_id')
        reply_text = request.POST.get('reply_text')
        try:
            msg = ContactMessage.objects.get(id=message_id)
            if reply_text:
                from django.core.mail import send_mail
                from django.conf import settings
                from django.utils import timezone
                from django.template.loader import render_to_string
                
                msg.reply_text = reply_text
                msg.replied_at = timezone.now()
                msg.is_read = True
                msg.save()
                
                html_message = render_to_string('generic_email_html.html', {
                    'title': f"Response to Your Inquiry",
                    'message': f"Dear {msg.first_name},\n\nThank you for reaching out to us.\n\n<b>Your message:</b>\n\"{msg.message}\"\n\n<b>Our Response:</b>\n{reply_text}",
                })
                
                send_mail(
                    subject=f"Response to Your Inquiry - TeavelNTreat",
                    message=f"Dear {msg.first_name},\n\nThank you for reaching out to us.\n\nYour message:\n\"{msg.message}\"\n\nOur Response:\n{reply_text}\n\nBest regards,\nThe TeavelNTreat Team",
                    from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@example.com'),
                    recipient_list=[msg.email],
                    fail_silently=True,
                    html_message=html_message,
                )
        except ContactMessage.DoesNotExist:
            pass
            
        if request.headers.get('HX-Request'):
            paginator = Paginator(messages_all, 10)
            page_number = request.GET.get('page')
            page_obj = paginator.get_page(page_number)
            return render(request, "partials/inquiry_list.html", {"page_obj": page_obj, "message_type": message_type, "q": q, "sort": sort})
        
        return redirect(f"{reverse('contact_messages_hub')}?type={message_type}")

    paginator = Paginator(messages_all, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        "page_obj": page_obj, 
        "message_type": message_type,
        "q": q,
        "sort": sort
    }
    
    if request.headers.get('HX-Request'):
        return render(request, "partials/inquiry_list.html", context)
        
    return render(request, "inquiry_hub.html", context)

@login_required
def inquiry_detail(request, inquiry_id):
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    
    # Check permissions: only the patient themselves or staff can see it
    if inquiry.patient != request.user and request.user.role not in ['ADMIN', 'COORDINATOR'] and not request.user.is_superuser:
        # Also allow the assigned hospital to see it (though they have respond_inquiry)
        if not (request.user.role == 'HOSPITAL' and inquiry.hospital == request.user.hospital):
            raise PermissionDenied("You do not have permission to view this inquiry.")

    quote = Quote.objects.filter(inquiry=inquiry).order_by('-created_at').first()
    
    # Calculate travel deadlines and remaining days
    from django.utils import timezone
    from datetime import timedelta
    current_date = timezone.now().date()
    
    deadline_date = None
    days_remaining = None
    ticket_upload_allowed = True
    
    if inquiry.travel_date:
        if inquiry.payment_status in ['FULL', 'PARTIAL']:
            # Paid: 1 week (7 days) deadline
            deadline_date = inquiry.travel_date - timedelta(days=7)
        else:
            # Unpaid: 2 weeks (14 days) deadline
            deadline_date = inquiry.travel_date - timedelta(days=14)
            
        days_remaining = (inquiry.travel_date - current_date).days
        # For ticket upload, check how many days remaining before travel date vs the deadline requirement
        required_days = 7 if inquiry.payment_status in ['FULL', 'PARTIAL'] else 14
        if days_remaining < required_days:
            ticket_upload_allowed = False
            
    # Calculate Required Total (always use full quote/package/budget price for Quoted Amount & Balance Due)
    current_visit_price = 0
    total_quote_base = 0
    if quote:
        sitting = quote.sittings.filter(sitting_number=inquiry.current_sitting_number).first()
        current_visit_price = sitting.price if sitting else quote.price
        total_quote_base = quote.price
    elif inquiry.package:
        current_visit_price = inquiry.package.price
        total_quote_base = inquiry.package.price
    else:
        current_visit_price = inquiry.budget or 0
        total_quote_base = inquiry.budget or 0
        
    required_total = float(total_quote_base) + float(inquiry.service_fees_total)
    balance_amount = max(0, required_total - float(inquiry.total_amount_paid))
            
    from django.conf import settings
    return render(request, "inquiry_detail.html", {
        "inquiry": inquiry,
        "quote": quote,
        "deadline_date": deadline_date,
        "days_remaining": days_remaining,
        "ticket_upload_allowed": ticket_upload_allowed,
        "current_date": current_date,
        "required_total": required_total,
        "current_visit_price": float(current_visit_price),
        "balance_amount": balance_amount,
        "paypal_client_id": getattr(settings, 'PAYPAL_CLIENT_ID', '')
    })

@login_required
def patient_inquiries(request):
    if request.user.role != 'PATIENT':
        raise PermissionDenied("Unauthorized access.")
        
    inquiries_list = Inquiry.objects.filter(patient=request.user).order_by('-created_at')
    
    status_filter = request.GET.get('status')
    filter_display = "All Inquiries"
    
    if status_filter == 'active':
        inquiries_list = inquiries_list.filter(status__in=['QUOTE_SENT', 'PAYMENT_LINK_SENT'])
        filter_display = "Active Quotes"
    elif status_filter == 'confirmed':
        inquiries_list = inquiries_list.filter(status__in=['CONFIRMED', 'COMPLETED'])
        filter_display = "Confirmed Inquiries"

    paginator = Paginator(inquiries_list, 10)
    page_number = request.GET.get('page')
    inquiries = paginator.get_page(page_number)
    
    from django.utils import timezone
    current_date = timezone.now().date()
    
    context = {
        "inquiries": inquiries,
        "filter_display": filter_display,
        "current_status": status_filter,
        "current_date": current_date,
    }
    
    if request.headers.get('HX-Request'):
        return render(request, "partials/patient_inquiry_list.html", context)
        
    return render(request, "patient_inquiries.html", context)

@login_required
def accept_quote(request, inquiry_id):
    if request.user.role != 'PATIENT':
        raise PermissionDenied("Unauthorized access.")
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    if request.method == "POST":
        quote_id = request.POST.get('quote_id')
        if quote_id:
            quote = get_object_or_404(Quote, id=quote_id, inquiry=inquiry)
            inquiry.hospital = quote.hospital
            
        inquiry.status = "CONFIRMED"
        inquiry.save()
        
        from .utils import log_inquiry_event
        log_inquiry_event(inquiry, request.user, "Plan Confirmed", "Patient confirmed the treatment plan.")
        
        if request.headers.get('HX-Request'):
            response = render(request, "partials/quote_accepted_success.html", {"inquiry": inquiry})
            response['HX-Refresh'] = 'true'
            return response
            
        from django.contrib import messages
        messages.success(request, "Congratulations! You have confirmed your treatment plan. Our team will contact you for the next steps.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    return HttpResponse("Method not allowed", status=405)

@login_required
def edit_confirmation(request, inquiry_id):
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    if inquiry.status != "CONFIRMED":
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    from .forms import ConfirmedInquiryForm
    
    if request.method == 'POST':
        form = ConfirmedInquiryForm(request.POST, instance=inquiry)
        if form.is_valid():
            form.save()
            if request.headers.get('HX-Request'):
                return render(request, "partials/quote_accepted_success.html", {"inquiry": inquiry})
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)
    else:
        form = ConfirmedInquiryForm(instance=inquiry)
        
    from .models import Quote
    quote = Quote.objects.filter(inquiry=inquiry).order_by('-created_at').first()
        
    return render(request, "edit_confirmation.html", {"form": form, "inquiry": inquiry, "quote": quote})

@login_required
def send_payment_link(request, inquiry_id):
    if request.user.role not in ['HOSPITAL', 'ADMIN', 'COORDINATOR'] and not request.user.is_superuser:
        raise PermissionDenied("Unauthorized access.")
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    
    if request.user.role == 'HOSPITAL' and inquiry.hospital != request.user.hospital:
        raise PermissionDenied("This inquiry belongs to a different hospital.")
        
    if request.method == "POST":
        inquiry.status = "PAYMENT_LINK_SENT"
        inquiry.save()
        
        from .utils import log_inquiry_event
        log_inquiry_event(inquiry, request.user, "Payment Link Sent", "Hospital requested a deposit payment.")
        
        from django.contrib import messages
        messages.success(request, f"Payment link successfully sent to {inquiry.patient.get_full_name()}!")
        
        if request.headers.get('HX-Request'):
            return HttpResponse(status=204, headers={'HX-Refresh': 'true'})
            
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    return HttpResponse("Method not allowed", status=405)

def get_payment_details(inquiry, payment_choice, request_post):
    """Helper to calculate payment amounts."""
    needs_visa = request_post.get('visa') == 'true' or request_post.get('visa') == 'on'
    needs_travel = request_post.get('travel') == 'true' or request_post.get('travel') == 'on'
    needs_concierge = request_post.get('concierge') == 'true' or request_post.get('concierge') == 'on'
    
    service_fees = 0.00
    if needs_visa: service_fees += 99.00
    if needs_travel: service_fees += 49.00
    if needs_concierge: service_fees += 199.00
        
    base_price = 0
    quote = inquiry.quote_set.order_by('-created_at').first()
    if quote:
        sitting = quote.sittings.filter(sitting_number=inquiry.current_sitting_number).first()
        base_price = sitting.price if sitting else quote.price
    elif inquiry.package:
        base_price = inquiry.package.price
    else:
        base_price = inquiry.budget or 0
        
    commission_amount = float(base_price) * 0.05
    
    if inquiry.hospital.subscription_plan == 'ELITE':
        from datetime import date
        current_month_leads = inquiry.hospital.inquiry_set.filter(
            status='COMPLETED',
            created_at__year=date.today().year,
            created_at__month=date.today().month
        ).count()
        if current_month_leads < 5:
            commission_amount = 0.00
            
    if payment_choice == 'full':
        amount_to_pay = float(base_price) + float(service_fees)
        payment_status = 'FULL'
    else:
        deposit = min(100.00, float(base_price))
        amount_to_pay = deposit + float(service_fees)
        payment_status = 'FULL' if amount_to_pay >= (float(base_price) + float(service_fees)) and float(base_price) > 0 else 'PARTIAL'
        
    return {
        'amount_to_pay': amount_to_pay,
        'service_fees': service_fees,
        'commission_amount': commission_amount,
        'payment_status': payment_status,
        'needs_visa': needs_visa,
        'needs_travel': needs_travel,
        'needs_concierge': needs_concierge,
    }

from django.http import JsonResponse
import json
import logging

payment_logger = logging.getLogger('inquiries')


def _record_failed_payment(inquiry, user, amount, order_id, reason):
    """Persist failed payment attempts for admin tracking and audit trail."""
    from payments.models import Payment
    from .utils import log_inquiry_event
    payment_logger.error("Payment failed for Inquiry #%s (order=%s): %s", inquiry.id, order_id or 'N/A', reason)
    Payment.objects.create(
        inquiry=inquiry,
        amount=amount or 0,
        currency="USD",
        status="Failed",
        payment_type='TREATMENT',
        paypal_order_id=order_id or None,
    )
    log_inquiry_event(inquiry, user, "Payment Failed", f"{reason} (Order: {order_id or 'N/A'})")

@login_required
def create_payment_order(request, inquiry_id):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid method'}, status=405)
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
        
    payment_choice = data.get('payment_choice', 'partial')
    details = get_payment_details(inquiry, payment_choice, data)
    
    return_url = request.build_absolute_uri(reverse('payment_return', args=[inquiry.uuid]))
    cancel_url = request.build_absolute_uri(reverse('view_inquiry', args=[inquiry.uuid]))
    
    from payments.paypal import create_paypal_order
    order_res = create_paypal_order(
        amount=details['amount_to_pay'], 
        description=f"TeavelNTreat Payment - {inquiry.treatment.name}",
        return_url=return_url,
        cancel_url=cancel_url
    )
    
    if order_res and 'id' in order_res:
        approve_url = next((link['href'] for link in order_res.get('links', []) if link['rel'] == 'approve'), '')
        return JsonResponse({'orderID': order_res['id'], 'approve_url': approve_url})
    else:
        _record_failed_payment(inquiry, request.user, details['amount_to_pay'], None, "Failed to create PayPal order.")
        return JsonResponse({'error': 'Failed to create PayPal order'}, status=500)

@login_required
def payment_return(request, inquiry_id):
    """Fallback return handler when paying directly on PayPal site."""
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    token = request.GET.get('token') or request.GET.get('orderID')
    
    # Check if already processed by the frontend JS capture
    if inquiry.booking_confirmed and not request.GET.get('cancel'):
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    if token:
        from payments.models import Payment
        if Payment.objects.filter(paypal_order_id=token, status='Completed').exists():
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)

        from payments.paypal import capture_paypal_order
        capture_res = capture_paypal_order(token)
        if capture_res and capture_res.get('status') == 'COMPLETED':
            # Calculate proper payment details (default to partial payment for redirect flow)
            payment_choice = request.GET.get('payment_choice', 'partial')
            details = get_payment_details(inquiry, payment_choice, request.GET)
            
            inquiry.needs_visa_assistance = details['needs_visa']
            inquiry.needs_travel_booking = details['needs_travel']
            inquiry.needs_concierge = details['needs_concierge']
            inquiry.service_fees_total = details['service_fees']
            inquiry.commission_amount = details['commission_amount']
            inquiry.status = "CONFIRMED"
            inquiry.payment_status = details['payment_status']
            inquiry.booking_confirmed = True
            inquiry.save()
            
            payer_id = capture_res.get('payer', {}).get('payer_id', '')
            from payments.models import Payment
            Payment.objects.create(
                inquiry=inquiry,
                amount=details['amount_to_pay'],
                currency="USD",
                status="Completed",
                payment_type='TREATMENT',
                paypal_order_id=token,
                paypal_payer_id=payer_id
            )
            
            quote_obj = inquiry.quote_set.order_by('-created_at').first()
            total_base = float(quote_obj.price) if quote_obj else float(inquiry.package.price if inquiry.package else (inquiry.budget or 0))
            total_req = total_base + float(inquiry.service_fees_total)
            total_paid = float(inquiry.total_amount_paid)
            if total_req > 0 and total_paid >= total_req:
                inquiry.payment_status = 'FULL'
            elif total_paid > 0:
                inquiry.payment_status = 'PARTIAL'
            inquiry.save(update_fields=['payment_status'])
            
            from .utils import log_inquiry_event, send_payment_receipt
            log_inquiry_event(inquiry, request.user, "Payment Successful", f"Patient completed {payment_choice} payment of ${details['amount_to_pay']:.2f} via PayPal redirect.")
            send_payment_receipt(inquiry, details['amount_to_pay'], payment_choice)
            
            from django.contrib import messages
            messages.success(request, "Payment completed successfully via PayPal!")
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        else:
            payment_choice = request.GET.get('payment_choice', 'partial')
            details = get_payment_details(inquiry, payment_choice, request.GET)
            status_val = capture_res.get('status') if capture_res else 'NO_RESPONSE'
            _record_failed_payment(inquiry, request.user, details['amount_to_pay'], token, f"PayPal redirect capture failed (status: {status_val}).")
            
    from django.contrib import messages
    messages.warning(request, "Payment was cancelled or could not be completed. No charges were made.")
    return redirect('view_inquiry', inquiry_id=inquiry.uuid)

@login_required
def capture_payment_order(request, inquiry_id):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid method'}, status=405)
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
        
    order_id = data.get('orderID')
    payment_choice = data.get('payment_choice', 'partial')
    
    if not order_id:
        return JsonResponse({'error': 'Missing order ID'}, status=400)

    from payments.models import Payment
    if Payment.objects.filter(paypal_order_id=order_id, status='Completed').exists():
        return JsonResponse({'success': True})
        
    from payments.paypal import capture_paypal_order
    capture_res = capture_paypal_order(order_id)
    
    if capture_res and capture_res.get('status') == 'COMPLETED':
        details = get_payment_details(inquiry, payment_choice, data)
        
        # Update inquiry
        inquiry.needs_visa_assistance = details['needs_visa']
        inquiry.needs_travel_booking = details['needs_travel']
        inquiry.needs_concierge = details['needs_concierge']
        inquiry.service_fees_total = details['service_fees']
        inquiry.commission_amount = details['commission_amount']
        inquiry.status = "CONFIRMED"
        inquiry.payment_status = details['payment_status']
        inquiry.booking_confirmed = True
        inquiry.save()
        
        # Save payment details
        payer_id = capture_res.get('payer', {}).get('payer_id', '')
        from payments.models import Payment
        Payment.objects.create(
            inquiry=inquiry,
            amount=details['amount_to_pay'],
            currency="USD",
            status="Completed",
            payment_type='TREATMENT',
            paypal_order_id=order_id,
            paypal_payer_id=payer_id
        )

        quote_obj = inquiry.quote_set.order_by('-created_at').first()
        total_base = float(quote_obj.price) if quote_obj else float(inquiry.package.price if inquiry.package else (inquiry.budget or 0))
        total_req = total_base + float(inquiry.service_fees_total)
        total_paid = float(inquiry.total_amount_paid)
        if total_req > 0 and total_paid >= total_req:
            inquiry.payment_status = 'FULL'
        elif total_paid > 0:
            inquiry.payment_status = 'PARTIAL'
        inquiry.save(update_fields=['payment_status'])
        
        from .utils import log_inquiry_event, send_payment_receipt
        log_inquiry_event(inquiry, request.user, "Payment Successful", f"Patient completed {payment_choice} payment of ${details['amount_to_pay']:.2f} successfully via PayPal.")
        send_payment_receipt(inquiry, details['amount_to_pay'], payment_choice)
        
        return JsonResponse({'success': True})
    else:
        details = get_payment_details(inquiry, payment_choice, data)
        status_val = capture_res.get('status') if capture_res else 'NO_RESPONSE'
        _record_failed_payment(inquiry, request.user, details['amount_to_pay'], order_id, f"PayPal capture failed (status: {status_val}).")
        return JsonResponse({'error': 'Failed to capture PayPal payment'}, status=400)

@login_required
def process_payment(request, inquiry_id):
    """Fallback for unpaid flow"""
    if request.method != "POST":
        return HttpResponse("Method not allowed", status=405)
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    payment_choice = request.POST.get('payment_choice', 'unpaid')
    
    if payment_choice != 'unpaid':
        return HttpResponse("Invalid choice for this endpoint. Use PayPal for paid options.", status=400)
        
    details = get_payment_details(inquiry, payment_choice, request.POST)
    inquiry.needs_visa_assistance = details['needs_visa']
    inquiry.needs_travel_booking = details['needs_travel']
    inquiry.needs_concierge = details['needs_concierge']
    inquiry.service_fees_total = details['service_fees']
    inquiry.commission_amount = details['commission_amount']
    inquiry.status = "CONFIRMED"
    inquiry.payment_status = 'UNPAID'
    inquiry.booking_confirmed = False
    inquiry.save()
    
    from .utils import log_inquiry_event
    log_inquiry_event(inquiry, request.user, "Booking Finalized (Unpaid)", "Patient chose to finalize booking without payment.")
    
    from django.contrib import messages
    messages.success(request, "Your booking request has been submitted. Please upload your ticket at least 2 weeks before travel to confirm your booking.")
    return redirect('view_inquiry', inquiry_id=inquiry.uuid)

@login_required
@hospital_required
def mark_treatment_completed(request, inquiry_id):
    if request.method != "POST":
        return HttpResponse("Method not allowed", status=405)
        
    hospital = request.user.hospital
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, hospital=hospital)
    
    # Must have booking confirmed by patient
    if not (inquiry.booking_confirmed or inquiry.status in ["CONFIRMED", "PAYMENT_LINK_SENT", "COMPLETED"]):
        from django.contrib import messages
        messages.error(request, "Cannot mark as completed until booking is confirmed by the patient.")
        return redirect('hospital_manage_inquiries')
        
    from django.utils import timezone
    if inquiry.travel_date and inquiry.travel_date > timezone.now().date():
        from django.contrib import messages
        messages.error(request, "Cannot mark treatment as completed before the travel date.")
        return redirect('hospital_manage_inquiries')
        
    # Check if full payment is received
    base_price = 0
    quote = Quote.objects.filter(inquiry=inquiry).order_by('-created_at').first()
    if quote:
        sitting = quote.sittings.filter(sitting_number=inquiry.current_sitting_number).first()
        base_price = sitting.price if sitting else quote.price
    elif inquiry.package:
        base_price = inquiry.package.price
    else:
        base_price = inquiry.budget or 0
        
    required_total = float(base_price) + float(inquiry.service_fees_total)
    
    if inquiry.payment_status != 'FULL' and inquiry.total_amount_paid < required_total:
        from django.contrib import messages
        messages.error(request, "Cannot mark as completed until full payment is recorded in the system.")
        return redirect('hospital_manage_inquiries')
        
    # Check if there are more sittings
    quote = Quote.objects.filter(inquiry=inquiry).first()
    if quote:
        total_sittings = quote.sittings.count()
        if inquiry.current_sitting_number < total_sittings:
            inquiry.status = "AWAITING_NEXT_SITTING"
            inquiry.treatment_completed = False
        else:
            inquiry.status = "COMPLETED"
            inquiry.treatment_completed = True
    else:
        inquiry.status = "COMPLETED"
        inquiry.treatment_completed = True
        
    inquiry.save()
    
    # Transfer the paid amount (if any) to the hospital
    hospital_acc = inquiry.hospital
    from decimal import Decimal
    total_paid = Decimal(str(inquiry.total_amount_paid))
    
    if total_paid > 0:
        from hospitals.models import Transaction
        Transaction.objects.create(
            hospital=hospital_acc,
            amount=total_paid,
            transaction_type='TREATMENT_PAYMENT',
            description=f"Initial Payment Transfer for completed Inquiry #{inquiry.id}"
        )
    
    # Send email/link to collect reviews from both parties
    from django.core.mail import send_mail
    from django.conf import settings
    
    # Email to Patient
    patient_review_url = request.build_absolute_uri(reverse('submit_review', args=[inquiry.uuid]))
    from django.template.loader import render_to_string
    patient_html = render_to_string('generic_email_html.html', {
        'title': f"Please rate your experience with {inquiry.hospital.name}",
        'message': f"Dear {inquiry.patient.get_full_name() or inquiry.patient.username},\n\nWe hope your treatment was successful. Please click the button below to submit a review of the hospital.",
        'cta_link': patient_review_url,
        'cta_text': "Submit Review"
    })
    send_mail(
        subject="Please rate your experience with " + inquiry.hospital.name,
        message=f"Dear {inquiry.patient.get_full_name() or inquiry.patient.username},\n\nWe hope your treatment was successful. Please click the link below to submit a review of the hospital:\n\n{patient_review_url}\n\nBest regards,\nThe TeavelNTreat Team",
        from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@example.com'),
        recipient_list=[inquiry.patient.email],
        fail_silently=True,
        html_message=patient_html
    )
    
    # Email to Hospital
    hospital_review_url = request.build_absolute_uri(reverse('submit_patient_review', args=[inquiry.uuid]))
    hospital_html = render_to_string('generic_email_html.html', {
        'title': f"Please rate your patient {inquiry.patient.get_full_name() or inquiry.patient.username}",
        'message': f"Dear Partner,\n\nPlease rate and review your experience with the patient {inquiry.patient.get_full_name() or inquiry.patient.username} using this link.",
        'cta_link': hospital_review_url,
        'cta_text': "Rate Patient"
    })
    send_mail(
        subject="Please rate your patient " + (inquiry.patient.get_full_name() or inquiry.patient.username),
        message=f"Dear Partner,\n\nPlease rate and review your experience with the patient {inquiry.patient.get_full_name() or inquiry.patient.username} using this link:\n\n{hospital_review_url}\n\nBest regards,\nThe TeavelNTreat Team",
        from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@example.com'),
        recipient_list=[inquiry.hospital.user.email],
        fail_silently=True,
        html_message=hospital_html
    )
    
    from django.contrib import messages
    messages.success(request, f"Treatment marked as completed. Review collection links sent to both parties.")
    return redirect('hospital_manage_inquiries')

@login_required
def upload_ticket(request, inquiry_id):
    if request.method != "POST":
        return HttpResponse("Method not allowed", status=405)
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    if not inquiry.travel_date:
        from django.contrib import messages
        messages.error(request, "Please set a travel/arrival date before uploading your ticket.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    ticket_file = request.FILES.get('ticket_file')
    if not ticket_file:
        from django.contrib import messages
        messages.error(request, "Please select a valid ticket file to upload.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    # Check deadline
    from django.utils import timezone
    from datetime import timedelta
    current_date = timezone.now().date()
    travel_date = inquiry.travel_date
    days_remaining = (travel_date - current_date).days
    
    if inquiry.payment_status in ['FULL', 'PARTIAL']:
        # Paid: 1 week (7 days) deadline
        if days_remaining < 7:
            from django.contrib import messages
            messages.error(request, f"Deadline missed. Ticket must be uploaded at least 1 week before travel date. ({days_remaining} days remaining).")
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)
    else:
        # Unpaid: 2 weeks (14 days) deadline
        if days_remaining < 14:
            from django.contrib import messages
            messages.error(request, f"Deadline missed. Unpaid booking ticket must be uploaded at least 2 weeks before travel date. ({days_remaining} days remaining).")
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)
            
    inquiry.ticket_file = ticket_file
    inquiry.ticket_uploaded_at = timezone.now()
    inquiry.booking_confirmed = True  # Officially confirmed now!
    inquiry.save()
    
    from .utils import log_inquiry_event
    log_inquiry_event(inquiry, request.user, "Ticket Uploaded", "Patient uploaded travel ticket. Booking confirmed.")
    
    from django.contrib import messages
    messages.success(request, "Ticket uploaded successfully! Your booking is confirmed.")
    return redirect('view_inquiry', inquiry_id=inquiry.uuid)

@login_required
@hospital_required
def submit_patient_review(request, inquiry_id):
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, hospital=request.user.hospital)
    
    if not inquiry.treatment_completed:
        raise PermissionDenied("Cannot submit review until treatment is completed.")
        
    if hasattr(inquiry, 'patient_review') and inquiry.patient_review is not None:
        from django.contrib import messages
        messages.error(request, "You have already submitted a review for this patient.")
        return redirect('hospital_manage_inquiries')
        
    if request.method == "POST":
        rating_str = request.POST.get('rating')
        comment = request.POST.get('comment', '').strip()
        
        try:
            rating = int(rating_str)
            if rating < 1 or rating > 5:
                raise ValueError
        except (ValueError, TypeError):
            from django.contrib import messages
            messages.error(request, "Invalid rating submitted.")
            return redirect('hospital_manage_inquiries')
            
        from reviews.models import PatientReview
        PatientReview.objects.create(
            inquiry=inquiry,
            hospital=inquiry.hospital,
            patient=inquiry.patient,
            rating=rating,
            comment=comment
        )
        
        from django.contrib import messages
        messages.success(request, "Thank you! Patient review submitted successfully.")
        return redirect('hospital_manage_inquiries')
        
    return render(request, "submit_patient_review.html", {"inquiry": inquiry})

@login_required
def send_commission_link(request, inquiry_id):
    if request.user.role not in ['ADMIN', 'COORDINATOR'] and not request.user.is_superuser:
        raise PermissionDenied("Unauthorized access.")
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    
    if not inquiry.treatment_completed:
        from django.contrib import messages
        messages.error(request, "Treatment must be completed before sending the commission link.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    if request.method == "POST":
        inquiry.commission_payment_link_sent = True
        inquiry.save()
        
        from .utils import log_inquiry_event
        log_inquiry_event(inquiry, request.user, "Commission Link Sent", f"Admin sent commission payment link of ${inquiry.commission_amount} to hospital.")
        
        # Send Email to Hospital
        from django.core.mail import send_mail
        from django.conf import settings
        from django.template.loader import render_to_string
        pay_commission_url = request.build_absolute_uri(reverse('pay_commission', args=[inquiry.uuid]))
        commission_html = render_to_string('generic_email_html.html', {
            'title': f"Commission Payment Request for Case #{inquiry.id}",
            'message': f"Dear Partner,\n\nTreatment is completed for patient {inquiry.patient.get_full_name() or inquiry.patient.username}. Please pay the platform commission of ${inquiry.commission_amount:.2f} using the link below.",
            'cta_link': pay_commission_url,
            'cta_text': "Pay Commission"
        })
        send_mail(
            subject=f"Commission Payment Request for Case #{inquiry.id}",
            message=f"Dear Partner,\n\nTreatment is completed for patient {inquiry.patient.get_full_name() or inquiry.patient.username}. Please pay the platform commission of ${inquiry.commission_amount:.2f} using the link below:\n\n{pay_commission_url}\n\nBest regards,\nThe TeavelNTreat Team",
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@example.com'),
            recipient_list=[inquiry.hospital.user.email],
            fail_silently=True,
            html_message=commission_html
        )
        
        from django.contrib import messages
        messages.success(request, "Commission payment link successfully sent to the hospital.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    return HttpResponse("Method not allowed", status=405)

@login_required
def pay_commission(request, inquiry_id):
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    
    # Must be hospital assigned or staff
    if request.user.role == 'HOSPITAL' and inquiry.hospital != request.user.hospital:
        raise PermissionDenied("Unauthorized access.")
        
    if request.method == "POST":
        inquiry.commission_paid = True
        inquiry.save()
        
        # Log event
        from .utils import log_inquiry_event
        log_inquiry_event(inquiry, request.user, "Commission Paid", f"Hospital paid the commission of ${inquiry.commission_amount:.2f} via PayPal.")
        
        # Record Wallet Transaction for history (inflow for platform / negative for hospital ledger)
        from hospitals.models import Transaction
        from decimal import Decimal
        Transaction.objects.create(
            hospital=inquiry.hospital,
            amount=-Decimal(str(inquiry.commission_amount)),
            transaction_type='COMMISSION_FEE',
            description=f"PayPal Commission payment for completed Inquiry #{inquiry.id}"
        )
        
        # Track payment in system
        from payments.models import Payment
        Payment.objects.create(
            inquiry=inquiry,
            amount=inquiry.commission_amount,
            status='Completed',
            payment_type='COMMISSION',
            currency="USD"
        )
        
        from .utils import send_commission_receipt
        send_commission_receipt(inquiry, inquiry.commission_amount)
        
        from django.contrib import messages
        messages.success(request, "Commission paid successfully! Thank you.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    from django.conf import settings
    return render(request, "pay_commission.html", {
        "inquiry": inquiry,
        "paypal_client_id": getattr(settings, 'PAYPAL_CLIENT_ID', '')
    })

@login_required
def create_commission_order(request, inquiry_id):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid request method'}, status=405)
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    if request.user.role == 'HOSPITAL' and inquiry.hospital != request.user.hospital:
        return JsonResponse({'error': 'Unauthorized'}, status=403)
        
    if inquiry.commission_paid:
        return JsonResponse({'error': 'Commission already paid'}, status=400)
        
    amount = float(inquiry.commission_amount)
    
    return_url = request.build_absolute_uri(reverse('commission_return', args=[inquiry.uuid]))
    cancel_url = request.build_absolute_uri(reverse('view_inquiry', args=[inquiry.uuid]))
    
    from payments.paypal import create_paypal_order
    order_res = create_paypal_order(
        amount, 
        description=f"Commission for Inquiry #{inquiry.id}",
        return_url=return_url,
        cancel_url=cancel_url
    )
    
    if order_res and 'id' in order_res:
        approve_url = next((link['href'] for link in order_res.get('links', []) if link['rel'] == 'approve'), '')
        return JsonResponse({'orderID': order_res['id'], 'approve_url': approve_url})
    
    return JsonResponse({'error': 'Failed to create PayPal order'}, status=500)

@login_required
def commission_return(request, inquiry_id):
    """Fallback return handler for commission payment via direct PayPal link."""
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    token = request.GET.get('token') or request.GET.get('orderID')
    
    # Check if already processed by the frontend JS capture
    if inquiry.commission_paid and not request.GET.get('cancel'):
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    if token and not inquiry.commission_paid:
        from payments.paypal import capture_paypal_order
        capture_res = capture_paypal_order(token)
        if capture_res and capture_res.get('status') == 'COMPLETED':
            inquiry.commission_paid = True
            inquiry.save()
            
            from hospitals.models import Transaction
            from decimal import Decimal
            Transaction.objects.create(
                hospital=inquiry.hospital,
                amount=-Decimal(str(inquiry.commission_amount)),
                transaction_type='COMMISSION_FEE',
                description=f"PayPal Commission payment for Inquiry #{inquiry.id}",
                paypal_order_id=token
            )
            
            # Track payment in system
            from payments.models import Payment
            Payment.objects.create(
                inquiry=inquiry,
                amount=inquiry.commission_amount,
                status='Completed',
                payment_type='COMMISSION',
                paypal_order_id=token,
                currency="USD"
            )
            
            from .utils import send_commission_receipt
            send_commission_receipt(inquiry, inquiry.commission_amount)
            
            from django.contrib import messages
            messages.success(request, "Commission paid successfully via PayPal!")
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)
            
    from django.contrib import messages
    messages.warning(request, "Commission payment was cancelled or could not be completed.")
    return redirect('view_inquiry', inquiry_id=inquiry.uuid)

@login_required
def capture_commission_order(request, inquiry_id):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid request method'}, status=405)
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id)
    if request.user.role == 'HOSPITAL' and inquiry.hospital != request.user.hospital:
        return JsonResponse({'error': 'Unauthorized'}, status=403)
        
    try:
        data = json.loads(request.body)
        order_id = data.get('orderID')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
        
    if not order_id:
        return JsonResponse({'error': 'No order ID provided'}, status=400)
        
    from payments.paypal import capture_paypal_order
    capture_res = capture_paypal_order(order_id)
    
    if capture_res and capture_res.get('status') == 'COMPLETED':
        inquiry.commission_paid = True
        inquiry.save()
        
        # Log event
        from .utils import log_inquiry_event
        log_inquiry_event(inquiry, request.user, "Commission Paid", f"Hospital paid the commission of ${inquiry.commission_amount:.2f} via PayPal.")
        
        # Record Wallet Transaction for history
        from hospitals.models import Transaction
        from decimal import Decimal
        Transaction.objects.create(
            hospital=inquiry.hospital,
            amount=-Decimal(str(inquiry.commission_amount)),
            transaction_type='COMMISSION_FEE',
            description=f"PayPal Commission payment for completed Inquiry #{inquiry.id}",
            paypal_order_id=order_id
        )
        
        # Track payment in system
        from payments.models import Payment
        Payment.objects.create(
            inquiry=inquiry,
            amount=inquiry.commission_amount,
            status='Completed',
            payment_type='COMMISSION',
            paypal_order_id=order_id,
            currency="USD"
        )
        
        from .utils import send_commission_receipt
        send_commission_receipt(inquiry, inquiry.commission_amount)
        
        from django.contrib import messages
        messages.success(request, "Commission paid successfully! Thank you.")
        return JsonResponse({'success': True})
        
    return JsonResponse({'error': 'Failed to capture payment', 'details': capture_res}, status=400)

@login_required
def submit_review(request, inquiry_id):
    if request.user.role != 'PATIENT':
        raise PermissionDenied("Only patients can submit reviews.")
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    if not inquiry.treatment_completed:
        raise PermissionDenied("Cannot review until treatment is marked as completed.")
        
    if hasattr(inquiry, 'review') and inquiry.review is not None:
        from django.contrib import messages
        messages.error(request, "You have already submitted a review for this treatment.")
        return redirect('patient_inquiries')
        
    if request.method == "POST":
        rating_str = request.POST.get('rating')
        comment = request.POST.get('comment', '').strip()
        
        try:
            rating = int(rating_str)
            if rating < 1 or rating > 5:
                raise ValueError
        except (ValueError, TypeError):
            from django.contrib import messages
            messages.error(request, "Invalid rating submitted.")
            return redirect('patient_inquiries')
            
        from reviews.models import Review
        Review.objects.create(
            inquiry=inquiry,
            hospital=inquiry.hospital,
            patient=request.user,
            rating=rating,
            comment=comment
        )
        
        from django.contrib import messages
        messages.success(request, "Thank you for your feedback! Your review has been submitted.")
        
        if request.headers.get('HX-Request'):
            return HttpResponse(status=204, headers={'HX-Refresh': 'true'})
            
        return redirect('patient_inquiries')
        
    return HttpResponse("Method not allowed", status=405)


@login_required
def cancel_and_refund_inquiry(request, inquiry_id):
    if request.user.role != 'PATIENT':
        raise PermissionDenied("Only patients can cancel/refund inquiries.")
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    # Can only refund if it's paid but not completed
    if inquiry.status == "COMPLETED" and not inquiry.treatment_completed:
        if request.method == "POST":
            inquiry.status = "CANCELLED_REFUNDED"
            inquiry.save()
            
            from .utils import log_inquiry_event
            log_inquiry_event(inquiry, request.user, "Cancelled & Refunded", "Patient cancelled the inquiry and requested a refund.")
            
            # In a real app, integrate with Stripe to refund the 100 dollars here.
            
            from django.contrib import messages
            messages.success(request, "Your treatment has been cancelled and your initial payment has been refunded.")
            return redirect('view_inquiry', inquiry_id=inquiry.uuid)
            
    return HttpResponse("Method not allowed", status=405)

@login_required
def book_next_sitting(request, inquiry_id):
    if request.user.role != 'PATIENT':
        raise PermissionDenied('Only patients can book visits.')
        
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, patient=request.user)
    
    if inquiry.status != 'AWAITING_NEXT_SITTING':
        from django.contrib import messages
        messages.error(request, 'This inquiry is not awaiting a new visit.')
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    from .models import Quote
    quote = Quote.objects.filter(inquiry=inquiry).first()
    if not quote or inquiry.current_sitting_number >= quote.sittings.count():
        from django.contrib import messages
        messages.error(request, 'No more visits available.')
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    inquiry.current_sitting_number += 1
    inquiry.status = 'CONFIRMED'
    inquiry.travel_date = None
    inquiry.save()
    
    from .templatetags.inquiry_extras import visit_ordinal
    visit_label = visit_ordinal(inquiry.current_sitting_number)
    from .utils import log_inquiry_event
    log_inquiry_event(inquiry, request.user, "Next Visit Booked", f"Patient started booking {visit_label}.")
    
    from django.contrib import messages
    messages.success(request, f'You are now booking your {visit_label}. Please set your travel date.')
    return redirect('edit_confirmation', inquiry_id=inquiry.uuid)

@login_required
@hospital_required
def record_offline_payment(request, inquiry_id):
    if request.method != "POST":
        return HttpResponse("Method not allowed", status=405)
        
    hospital = request.user.hospital
    inquiry = get_object_or_404(Inquiry, uuid=inquiry_id, hospital=hospital)
    
    amount_str = request.POST.get('amount')
    if not amount_str:
        from django.contrib import messages
        messages.error(request, "Amount is required.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    try:
        amount = float(amount_str)
        if amount <= 0:
            raise ValueError()
    except ValueError:
        from django.contrib import messages
        messages.error(request, "Invalid amount.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    # Calculate required total (full quote/package/budget) before accepting payment
    base_price = 0
    quote = inquiry.quote_set.order_by('-created_at').first()
    if quote:
        base_price = quote.price
    elif inquiry.package:
        base_price = inquiry.package.price
    else:
        base_price = inquiry.budget or 0
        
    required_total = float(base_price) + float(inquiry.service_fees_total)
    
    # Validation: Do not exceed the planned budget
    if float(inquiry.total_amount_paid) + amount > required_total:
        from django.contrib import messages
        messages.error(request, f"Payment exceeds the remaining budget! Only ${required_total - float(inquiry.total_amount_paid):.2f} is left to pay.")
        return redirect('view_inquiry', inquiry_id=inquiry.uuid)
        
    from payments.models import Payment
    Payment.objects.create(
        inquiry=inquiry,
        amount=amount,
        status='Completed',
        payment_type='TREATMENT',
        paypal_order_id='OFFLINE_CASH'
    )
    
    # Check if total paid is now enough for FULL
    if float(inquiry.total_amount_paid) >= required_total and required_total > 0:
        inquiry.payment_status = 'FULL'
    elif float(inquiry.total_amount_paid) > 0:
        inquiry.payment_status = 'PARTIAL'
        
    inquiry.booking_confirmed = True
    if inquiry.status in ['NEW', 'QUOTE_SENT']:
        inquiry.status = "CONFIRMED"
        
    inquiry.save()
        
    from .utils import log_inquiry_event
    log_inquiry_event(inquiry, request.user, "Offline Payment Recorded", f"Hospital recorded a cash/offline payment of ${amount:.2f}.")
    
    from django.contrib import messages
    messages.success(request, f"Successfully recorded cash payment of ${amount:.2f}.")
    
    return redirect('view_inquiry', inquiry_id=inquiry.uuid)

@login_required
def send_cumulative_commission_link(request, hospital_id):
    if not (request.user.role in ['ADMIN', 'COORDINATOR'] or request.user.is_superuser):
        raise PermissionDenied("Administrative access required.")
        
    from hospitals.models import Hospital
    hospital = get_object_or_404(Hospital, id=hospital_id)
    
    outstanding_inquiries = hospital.inquiry_set.filter(commission_paid=False, treatment_completed=True)
    if not outstanding_inquiries.exists():
        from django.contrib import messages
        messages.info(request, "No outstanding commissions for this hospital.")
        return redirect('admin_commission_settlements')
        
    total_amount = sum([inquiry.commission_amount for inquiry in outstanding_inquiries])
    
    pay_link = request.build_absolute_uri(reverse('pay_cumulative_commission', args=[hospital.id]))
    
    from django.core.mail import send_mail
    from django.conf import settings
    from django.template.loader import render_to_string
    comm_html = render_to_string('generic_email_html.html', {
        'title': "Action Required: Outstanding Platform Commissions",
        'message': f"Dear Partner,\n\nYou have outstanding platform commissions totaling <b>${total_amount:.2f}</b>.",
        'cta_link': pay_link,
        'cta_text': "Pay Commission"
    })
    send_mail(
        subject="Action Required: Outstanding Platform Commissions",
        message=f"Dear Partner,\n\nYou have outstanding platform commissions totaling ${total_amount:.2f}. Please pay this using the link below:\n\n{pay_link}\n\nBest regards,\nThe TeavelNTreat Team",
        from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@example.com'),
        recipient_list=[hospital.user.email],
        fail_silently=True,
        html_message=comm_html
    )
    
    from django.contrib import messages
    messages.success(request, f"Cumulative commission link sent to {hospital.name}.")
    return redirect('admin_commission_settlements')

@login_required
def pay_cumulative_commission(request, hospital_id):
    from hospitals.models import Hospital
    hospital = get_object_or_404(Hospital, id=hospital_id)
    
    # Allow the hospital user or an admin to access this
    if request.user.role == 'HOSPITAL' and request.user.hospital != hospital:
        raise PermissionDenied("You can only pay for your own hospital.")
        
    outstanding_inquiries = hospital.inquiry_set.filter(commission_paid=False, treatment_completed=True)
    total_amount = sum([inquiry.commission_amount for inquiry in outstanding_inquiries])
    
    if total_amount <= 0:
        from django.contrib import messages
        messages.info(request, "There are no outstanding commissions to pay.")
        return redirect('hospital_dashboard' if request.user.role == 'HOSPITAL' else 'admin_commission_settlements')
        
    from django.conf import settings
    context = {
        'hospital': hospital,
        'inquiries': outstanding_inquiries,
        'total_amount': total_amount,
        'paypal_client_id': settings.PAYPAL_CLIENT_ID
    }
    
    return render(request, "pay_cumulative_commission.html", context)

@login_required
def create_cumulative_order(request, hospital_id):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid method'}, status=405)
        
    from hospitals.models import Hospital
    hospital = get_object_or_404(Hospital, id=hospital_id)
    
    outstanding_inquiries = hospital.inquiry_set.filter(commission_paid=False, treatment_completed=True)
    total_amount = sum([inquiry.commission_amount for inquiry in outstanding_inquiries])
    
    if total_amount <= 0:
        return JsonResponse({'error': 'No amount due'}, status=400)
        
    from payments.paypal import create_paypal_order
    order = create_paypal_order(
        amount=total_amount,
        currency="USD",
        return_url=request.build_absolute_uri(reverse('cumulative_return', args=[hospital.id])),
        cancel_url=request.build_absolute_uri(reverse('cumulative_return', args=[hospital.id])) + "?cancel=true",
        description=f"Cumulative Commission Payment for {hospital.name}"
    )
    
    if order and 'id' in order:
        return JsonResponse({'orderID': order['id']})
    else:
        return JsonResponse({'error': 'Failed to create PayPal order'}, status=500)

@login_required
def capture_cumulative_order(request, hospital_id):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid method'}, status=405)
        
    try:
        data = json.loads(request.body)
        order_id = data.get('orderID')
    except:
        return JsonResponse({'error': 'Invalid data'}, status=400)
        
    from payments.paypal import capture_paypal_order
    capture_res = capture_paypal_order(order_id)
    
    if capture_res and capture_res.get('status') == 'COMPLETED':
        from hospitals.models import Hospital
        hospital = get_object_or_404(Hospital, id=hospital_id)
        
        outstanding_inquiries = hospital.inquiry_set.filter(commission_paid=False, treatment_completed=True)
        total_amount = sum([inquiry.commission_amount for inquiry in outstanding_inquiries])
        
        from payments.models import Payment
        Payment.objects.create(
            amount=total_amount,
            status="Completed",
            payment_type="COMMISSION",
            paypal_order_id=order_id,
            currency="USD"
        )
        
        from hospitals.models import Transaction
        Transaction.objects.create(
            hospital=hospital,
            amount=-total_amount,
            transaction_type='COMMISSION_FEE',
            description=f"Cumulative Commission payment (PayPal: {order_id})",
            paypal_order_id=order_id
        )
        
        for inquiry in outstanding_inquiries:
            inquiry.commission_paid = True
            inquiry.save()
            from .utils import log_inquiry_event
            log_inquiry_event(inquiry, request.user, "Commission Paid (Bulk)", "Commission was settled in a bulk payment.")
            
        from .utils import send_cumulative_commission_receipt
        send_cumulative_commission_receipt(hospital, total_amount)
        
        from django.contrib import messages
        messages.success(request, f"Cumulative commission of ${total_amount:.2f} paid successfully!")
        
        return JsonResponse({'success': True})
    
    return JsonResponse({'error': 'Capture failed'}, status=400)

@login_required
def cumulative_return(request, hospital_id):
    if request.GET.get('cancel'):
        from django.contrib import messages
        messages.warning(request, "Commission payment was cancelled.")
        return redirect('pay_cumulative_commission', hospital_id=hospital_id)
    return redirect('hospital_dashboard' if request.user.role == 'HOSPITAL' else 'admin_commission_settlements')
