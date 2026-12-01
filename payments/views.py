from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings
from .paypal import create_paypal_subscription, cancel_paypal_subscription, verify_webhook_signature
from .models import PayPalSubscription, Payment
from hospitals.models import Hospital, Transaction
from dateutil.relativedelta import relativedelta
from datetime import date
import json
import logging

logger = logging.getLogger(__name__)

@login_required
def create_subscription(request):
    """Creates a PayPal subscription and returns the approval URL."""
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid request'}, status=405)
        
    try:
        data = json.loads(request.body)
        plan_type = data.get('plan_type')
        price = data.get('price')
        auto_renew_pref = data.get('auto_renew', True)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
        
    hospital = request.user.hospital
    
    if float(price) <= 0:
        hospital.subscription_plan = plan_type
        hospital.auto_renew = auto_renew_pref
        hospital.subscription_end_date = date.today() + relativedelta(months=+1)
        hospital.save()
        from inquiries.utils import send_subscription_update_email
        send_subscription_update_email(hospital, plan_type, 'Downgraded')
        return JsonResponse({'success': True})
        
    cancel_url = request.build_absolute_uri(reverse('subscription_cancel_url'))
    
    if not auto_renew_pref:
        from .paypal import create_paypal_order
        return_url = request.build_absolute_uri(reverse('subscription_order_return')) + f"?plan_type={plan_type}"
        sub_res = create_paypal_order(price, description=f"TeavelNTreat {plan_type} Plan (1 Month)", return_url=return_url, cancel_url=cancel_url)
        if sub_res and 'id' in sub_res:
            approval_url = next((link['href'] for link in sub_res.get('links', []) if link['rel'] == 'approve'), None)
            if approval_url:
                return JsonResponse({'approval_url': approval_url})
    else:
        return_url = request.build_absolute_uri(reverse('subscription_return')) + f"?plan_type={plan_type}&auto_renew=true"
        sub_res = create_paypal_subscription(plan_type, price, return_url, cancel_url)
        if sub_res and 'id' in sub_res:
            PayPalSubscription.objects.create(hospital=hospital, paypal_subscription_id=sub_res['id'], plan_type=plan_type, status='APPROVAL_PENDING')
            approval_url = next((link['href'] for link in sub_res.get('links', []) if link['rel'] == 'approve'), None)
            if approval_url:
                return JsonResponse({'approval_url': approval_url})
            
    return JsonResponse({'error': 'Failed to create subscription'}, status=500)

@login_required
def subscription_return(request):
    """Callback after user approves subscription on PayPal."""
    subscription_id = request.GET.get('subscription_id')
    plan_type = request.GET.get('plan_type')
    hospital = request.user.hospital
    
    if subscription_id:
        # Update our DB
        sub = PayPalSubscription.objects.filter(paypal_subscription_id=subscription_id).first()
        if sub:
            sub.status = 'ACTIVE'
            sub.current_period_end = date.today() + relativedelta(months=+1)
            sub.save()
            
            # Update hospital
            hospital.paypal_subscription_id = subscription_id
            hospital.subscription_plan = plan_type
            hospital.subscription_end_date = sub.current_period_end
            
            auto_renew_pref = request.GET.get('auto_renew', 'true') == 'true'
            
            # If the user explicitly requested NO auto-renew, instantly cancel the recurring profile
            if not auto_renew_pref:
                from .paypal import cancel_paypal_subscription
                cancel_paypal_subscription(subscription_id)
                sub.status = 'CANCELLED'
                sub.cancelled_at = date.today()
                hospital.auto_renew = False
            else:
                hospital.auto_renew = True
                
            hospital.save()
            
            # Record first payment as a transaction
            from hospitals.models import SubscriptionPlanConfig
            plan_config = SubscriptionPlanConfig.objects.filter(plan_type=plan_type).first()
            if plan_config:
                Transaction.objects.create(
                    hospital=hospital,
                    amount=-plan_config.price,
                    transaction_type='SUBSCRIPTION',
                    description=f"PayPal Subscription Started: {plan_type}",
                    paypal_order_id=subscription_id
                )
                
                # Track in Payment system
                Payment.objects.create(
                    amount=plan_config.price,
                    status='Completed',
                    payment_type='SUBSCRIPTION',
                    paypal_order_id=subscription_id,
                    currency="USD"
                )
                
                # Send email confirmation
                from django.core.mail import send_mail
                from django.template.loader import render_to_string
                
                if plan_type == 'ELITE':
                    features = "<ul><li>Homepage Priority Ranking</li><li>Unlimited Treatment Packages</li><li>5 Commission-Free Leads/mo</li><li>Automatic review dispute resolution</li></ul>"
                elif plan_type == 'PREMIUM':
                    features = "<ul><li>Expanded Profile Visibility</li><li>Up to 25 Treatment Package Slots</li><li>Dedicated Coordinator</li></ul>"
                else:
                    features = "<ul><li>Basic Platform Access</li></ul>"
                    
                html_message = render_to_string('generic_email_html.html', {
                    'title': "Subscription Upgraded Successfully",
                    'message': f"<p>Thank you for upgrading to the <strong>{plan_type}</strong> plan. Your hospital visibility has been boosted!</p><p>Here is what is included in your new subscription:</p>{features}",
                })
                
                send_mail(
                    subject="Subscription Upgraded Successfully",
                    message=f"Thank you for upgrading to the {plan_type} plan. Your hospital visibility has been boosted!",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[hospital.user.email],
                    fail_silently=True,
                    html_message=html_message
                )
                
            from django.contrib import messages
            messages.success(request, f"Successfully upgraded to {plan_type} plan!")
            return redirect('hospital_billing')
            
    return redirect('hospital_billing')

@login_required
def process_simulated_subscription(request):
    """Simulates an integrated credit card payment for subscriptions."""
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid request'}, status=405)
        
    try:
        data = json.loads(request.body)
        plan_type = data.get('plan_type')
        price = data.get('price')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
        
    hospital = request.user.hospital
    
    # Simulate processing delay
    import time
    time.sleep(1.5)
    
    # Generate a fake subscription ID
    import uuid
    sub_id = f"sim_sub_{uuid.uuid4().hex[:12]}"
    
    # Create the subscription
    PayPalSubscription.objects.create(
        hospital=hospital,
        paypal_subscription_id=sub_id,
        plan_type=plan_type,
        status='ACTIVE',
        current_period_end=date.today() + relativedelta(months=+1)
    )
    
    # Update hospital
    hospital.paypal_subscription_id = sub_id
    hospital.subscription_plan = plan_type
    hospital.subscription_end_date = date.today() + relativedelta(months=+1)
    hospital.save()
    
    # Record first payment as a transaction
    from hospitals.models import SubscriptionPlanConfig
    plan_config = SubscriptionPlanConfig.objects.filter(plan_type=plan_type).first()
    if plan_config:
        Transaction.objects.create(
            hospital=hospital,
            amount=-plan_config.price,
            transaction_type='SUBSCRIPTION',
            description=f"Integrated Card Subscription: {plan_type}",
            paypal_order_id=sub_id
        )
        
        # Track in Payment system
        Payment.objects.create(
            amount=plan_config.price,
            status='Completed',
            payment_type='SUBSCRIPTION',
            paypal_order_id=sub_id,
            currency="USD"
        )
    
    # Send email confirmation
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    
    if plan_type == 'ELITE':
        features = "<ul><li>Homepage Priority Ranking</li><li>Unlimited Treatment Packages</li><li>5 Commission-Free Leads/mo</li><li>Automatic review dispute resolution</li></ul>"
    elif plan_type == 'PREMIUM':
        features = "<ul><li>Expanded Profile Visibility</li><li>Up to 25 Treatment Package Slots</li><li>Dedicated Coordinator</li></ul>"
    else:
        features = "<ul><li>Basic Platform Access</li></ul>"
        
    html_message = render_to_string('generic_email_html.html', {
        'title': "Subscription Upgraded Successfully",
        'message': f"<p>Thank you for upgrading to the <strong>{plan_type}</strong> plan. Your hospital visibility has been boosted!</p><p>Here is what is included in your new subscription:</p>{features}",
    })
    
    send_mail(
        subject="Subscription Upgraded Successfully",
        message=f"Thank you for upgrading to the {plan_type} plan. Your hospital visibility has been boosted!",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[hospital.user.email],
        fail_silently=True,
        html_message=html_message
    )
    
    return JsonResponse({'success': True, 'subscription_id': sub_id})

@login_required
def subscription_cancel_url(request):
    from django.contrib import messages
    messages.warning(request, "Subscription upgrade cancelled.")
    return redirect('hospital_billing')

@login_required
def cancel_subscription(request):
    if request.method != "POST":
        return JsonResponse({'error': 'Invalid request'}, status=405)
        
    hospital = request.user.hospital
    sub_id = hospital.paypal_subscription_id
    
    if sub_id:
        if cancel_paypal_subscription(sub_id):
            sub = PayPalSubscription.objects.filter(paypal_subscription_id=sub_id).first()
            if sub:
                sub.status = 'CANCELLED'
                sub.cancelled_at = date.today()
                sub.save()
            
            # They get to keep their plan until the end date, but auto_renew is off
            hospital.auto_renew = False
            hospital.save()
            
            return JsonResponse({'success': True})
            
    return JsonResponse({'error': 'Failed to cancel'}, status=400)

@csrf_exempt
def paypal_webhook(request):
    """Handle PayPal webhooks for recurring payments."""
    # Note: Signature verification is mocked in paypal.py for now
    try:
        event = json.loads(request.body)
        event_type = event.get('event_type')
        resource = event.get('resource', {})
        
        if event_type == 'BILLING.SUBSCRIPTION.ACTIVATED':
            sub_id = resource.get('id')
            sub = PayPalSubscription.objects.filter(paypal_subscription_id=sub_id).first()
            if sub:
                sub.status = 'ACTIVE'
                sub.save()
                
        elif event_type == 'BILLING.SUBSCRIPTION.CANCELLED':
            sub_id = resource.get('id')
            sub = PayPalSubscription.objects.filter(paypal_subscription_id=sub_id).first()
            if sub:
                sub.status = 'CANCELLED'
                sub.cancelled_at = date.today()
                sub.save()
                sub.hospital.auto_renew = False
                sub.hospital.save()
                
        elif event_type == 'PAYMENT.SALE.COMPLETED':
            # This triggers when a recurring payment is successfully charged
            billing_agreement_id = resource.get('billing_agreement_id')
            amount = resource.get('amount', {}).get('total')
            
            sub = PayPalSubscription.objects.filter(paypal_subscription_id=billing_agreement_id).first()
            if sub:
                # Extend subscription by 1 month
                new_end_date = date.today() + relativedelta(months=+1)
                sub.current_period_end = new_end_date
                sub.save()
                
                sub.hospital.subscription_end_date = new_end_date
                sub.hospital.save()
                
                Transaction.objects.create(
                    hospital=sub.hospital,
                    amount=-float(amount),
                    transaction_type='SUBSCRIPTION',
                    description=f"Automated PayPal Renewal: {sub.plan_type}",
                    paypal_order_id=resource.get('id')
                )
                
                # Track in Payment system
                Payment.objects.create(
                    amount=float(amount),
                    status='Completed',
                    payment_type='SUBSCRIPTION',
                    paypal_order_id=resource.get('id'),
                    currency=resource.get('amount', {}).get('currency', 'USD')
                )
                
        return HttpResponse(status=200)
    except Exception as e:
        logger.error(f"Webhook error: {str(e)}")
        return HttpResponse(status=400)


@login_required
def subscription_order_return(request):
    token = request.GET.get('token')
    plan_type = request.GET.get('plan_type')
    hospital = request.user.hospital
    
    if token:
        from .paypal import capture_paypal_order
        result = capture_paypal_order(token)
        if result and result.get('status') == 'COMPLETED':
            hospital.subscription_plan = plan_type
            hospital.subscription_end_date = date.today() + relativedelta(months=+1)
            hospital.auto_renew = False
            hospital.save()
            
            from inquiries.utils import send_subscription_update_email
            send_subscription_update_email(hospital, plan_type, 'Upgraded')
            from django.contrib import messages
            messages.success(request, 'Payment successful! Your plan is activated for 1 month.')
            return redirect('hospital_billing')
            
    from django.contrib import messages
    messages.error(request, 'Payment failed or was cancelled.')
    return redirect('hospital_billing')
