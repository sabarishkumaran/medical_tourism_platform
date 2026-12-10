from django.contrib import admin
from .models import Payment, PayPalSubscription


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'payment_type',
        'amount',
        'currency',
        'status',
        'paypal_order_id',
        'paypal_payer_id',
        'inquiry',
        'payment_date',
    )
    list_filter = ('payment_type', 'status', 'currency')
    search_fields = (
        'paypal_order_id',
        'paypal_payer_id',
        'inquiry__patient__email',
        'inquiry__hospital__name',
    )
    readonly_fields = ('payment_date',)


@admin.register(PayPalSubscription)
class PayPalSubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'hospital',
        'plan_type',
        'status',
        'paypal_subscription_id',
        'current_period_end',
        'created_at',
    )
    list_filter = ('plan_type', 'status')
    search_fields = ('paypal_subscription_id', 'hospital__name')
    readonly_fields = ('created_at',)
