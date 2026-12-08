from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
import hashlib
import hmac
import json
import os
import uuid
import requests as http_requests
from decimal import Decimal

from .models import (
    ServiceCategory, ServiceItem, LaptopBrand, LaptopRepairIssue,
    NetworkPackage, ServiceBooking, ContactMessage, Testimonial, FAQ,
    PortfolioProject, SiteMetric, CorePillar,
    ShopCategory, ShopProduct, ShopOrder, OrderItem
)


# ── Page Views ──────────────────────────────────────────────────────────────

def home_view(request):
    """Home page: hero + 4 pillar cards + featured projects + testimonials + CTA."""
    categories = ServiceCategory.objects.all()
    featured_projects = PortfolioProject.objects.filter(is_featured=True)[:3]
    testimonials = Testimonial.objects.all()[:6]
    metrics = SiteMetric.objects.all()
    pillars = CorePillar.objects.all()

    context = {
        'categories': categories,
        'featured_projects': featured_projects,
        'testimonials': testimonials,
        'metrics': metrics,
        'pillars': pillars,
    }
    return render(request, 'services/home.html', context)


def services_view(request):
    """Full services catalog with category filter tabs."""
    categories = ServiceCategory.objects.all()
    services = ServiceItem.objects.select_related('category').all()

    context = {
        'categories': categories,
        'services': services,
    }
    return render(request, 'services/services.html', context)


def cctv_view(request):
    """CCTV packages showcase + project cost estimator widget."""
    return render(request, 'services/cctv.html')


def networking_view(request):
    """Networking equipment packages page."""
    network_packages = NetworkPackage.objects.all()

    context = {
        'network_packages': network_packages,
    }
    return render(request, 'services/networking.html', context)


def repairs_view(request):
    """Laptop repair cost estimator page."""
    laptop_brands = LaptopBrand.objects.all()
    laptop_issues = LaptopRepairIssue.objects.select_related('brand').all()

    context = {
        'laptop_brands': laptop_brands,
        'laptop_issues': laptop_issues,
    }
    return render(request, 'services/repairs.html', context)


def portfolio_view(request):
    """Project portfolio gallery with optional category filtering."""
    category_slug = request.GET.get('category', '')
    categories = ServiceCategory.objects.all()
    projects = PortfolioProject.objects.select_related('category').prefetch_related('technologies').all()

    if category_slug:
        projects = projects.filter(category__slug=category_slug)

    context = {
        'categories': categories,
        'projects': projects,
        'active_category': category_slug,
    }
    return render(request, 'services/portfolio.html', context)


def portfolio_detail_view(request, slug):
    """Single project showcase with gallery, before/after, and story."""
    project = get_object_or_404(
        PortfolioProject.objects.select_related('category').prefetch_related('technologies', 'images'),
        slug=slug
    )
    gallery_images = project.images.all()
    before_images = gallery_images.filter(is_before=True)
    after_images = gallery_images.filter(is_after=True)
    regular_images = gallery_images.filter(is_before=False, is_after=False)
    related_projects = PortfolioProject.objects.filter(
        category=project.category
    ).exclude(id=project.id)[:3]

    context = {
        'project': project,
        'gallery_images': regular_images,
        'before_images': before_images,
        'after_images': after_images,
        'related_projects': related_projects,
    }
    return render(request, 'services/portfolio_detail.html', context)


def contact_view(request):
    """Contact form + FAQ accordion page."""
    faqs = FAQ.objects.all()

    context = {
        'faqs': faqs,
    }
    return render(request, 'services/contact.html', context)


# ── API Endpoints ───────────────────────────────────────────────────────────

def estimate_repair_cost_api(request):
    brand_id = request.GET.get('brand_id')
    issue_id = request.GET.get('issue_id')

    issue = None
    if issue_id:
        issue = LaptopRepairIssue.objects.filter(id=issue_id).first()

    if not issue:
        return JsonResponse({'error': 'Repair issue not found'}, status=404)

    return JsonResponse({
        'issue_id': issue.id,
        'issue_name': issue.issue_name,
        'brand_name': issue.brand.name if issue.brand else "All Laptops",
        'estimated_cost_min': float(issue.estimated_cost_min),
        'estimated_cost_max': float(issue.estimated_cost_max),
        'turnaround_time': issue.turnaround_time,
        'description': issue.description
    })


@require_POST
def create_booking_api(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        data = request.POST

    customer_name = data.get('customer_name', '').strip()
    customer_phone = data.get('customer_phone', '').strip()
    customer_email = data.get('customer_email', '').strip()
    service_type = data.get('service_type', 'General Inquiry').strip()
    details = data.get('details', '').strip()
    preferred_date = data.get('preferred_date', None) or None

    if not customer_name or not customer_phone or not details:
        return JsonResponse({
            'success': False,
            'error': 'Please provide your Name, Phone Number, and Service Details.'
        }, status=400)

    booking = ServiceBooking.objects.create(
        customer_name=customer_name,
        customer_phone=customer_phone,
        customer_email=customer_email,
        service_type=service_type,
        details=details,
        preferred_date=preferred_date,
        status='received',
        status_notes='Booking request logged. Our TechStyle specialists will contact you shortly to confirm schedule.'
    )

    return JsonResponse({
        'success': True,
        'booking_ref': booking.booking_ref,
        'message': f'Booking created successfully! Your Reference ID is {booking.booking_ref}.'
    })


def track_repair_api(request):
    ref = request.GET.get('ref', '').strip()
    if not ref:
        return JsonResponse({'error': 'Reference code is required'}, status=400)

    booking = ServiceBooking.objects.filter(booking_ref__iexact=ref).first()
    if not booking:
        return JsonResponse({
            'found': False,
            'message': f'No ticket found matching reference code "{ref}".'
        })

    status_steps = ['received', 'diagnostics', 'in_progress', 'testing', 'ready', 'completed']
    current_index = status_steps.index(booking.status) if booking.status in status_steps else 0
    progress_percentage = int(((current_index + 1) / len(status_steps)) * 100)

    return JsonResponse({
        'found': True,
        'booking_ref': booking.booking_ref,
        'customer_name': booking.customer_name,
        'service_type': booking.service_type,
        'status_code': booking.status,
        'status_display': booking.get_status_display(),
        'status_notes': booking.status_notes or "Ticket processed.",
        'progress_percentage': progress_percentage,
        'created_at': booking.created_at.strftime('%Y-%m-%d %H:%M'),
        'updated_at': booking.updated_at.strftime('%Y-%m-%d %H:%M')
    })


@require_POST
def contact_submit_api(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        data = request.POST

    name = data.get('name', '').strip()
    email = data.get('email', '').strip()
    phone = data.get('phone', '').strip()
    subject = data.get('subject', 'General Inquiry').strip()
    message = data.get('message', '').strip()

    if not name or not email or not message:
        return JsonResponse({
            'success': False,
            'error': 'Please provide your Name, Email address, and Message.'
        }, status=400)

    ContactMessage.objects.create(
        name=name,
        email=email,
        phone=phone,
        subject=subject,
        message=message
    )

    return JsonResponse({
        'success': True,
        'message': 'Thank you! Your message has been received by TechStyle Solutions. We will get back to you shortly.'
    })


# ── Shop Views ──────────────────────────────────────────────────────────────

DELIVERY_FEE_MAP = {
    'pickup': Decimal('0.00'),
    'standard': Decimal('30.00'),
    'express': Decimal('60.00'),
}

SHOP_DELIVERY_OPTIONS = [
    {'key': 'pickup', 'label': 'Store Pickup', 'fee': 0.00, 'eta': 'Ready in 2 hours'},
    {'key': 'standard', 'label': 'Standard Delivery', 'fee': 30.00, 'eta': '1–3 business days'},
    {'key': 'express', 'label': 'Express Same-Day Delivery', 'fee': 60.00, 'eta': 'Same day (Accra)'},
]


def _serialize_order_summary(order):
    """Return a JSON-serializable summary of a ShopOrder and its items."""
    return {
        'order_id': order.id,
        'order_ref': order.order_ref,
        'customer_name': order.customer_name,
        'customer_phone': order.customer_phone,
        'customer_email': order.customer_email,
        'delivery_method': order.delivery_method,
        'delivery_method_display': order.get_delivery_method_display(),
        'delivery_address': order.delivery_address,
        'subtotal_amount': float(order.subtotal_amount),
        'delivery_fee': float(order.delivery_fee),
        'total_amount': float(order.total_amount),
        'paystack_reference': order.paystack_reference,
        'payment_channel': order.payment_channel,
        'payment_verified': order.payment_verified,
        'status_code': order.status,
        'status_display': order.get_status_display(),
        'status_notes': order.status_notes or 'Order logged.',
        'paid_at': order.paid_at.strftime('%Y-%m-%d %H:%M') if order.paid_at else None,
        'created_at': order.created_at.strftime('%Y-%m-%d %H:%M'),
        'updated_at': order.updated_at.strftime('%Y-%m-%d %H:%M'),
        'items': [
            {
                'product_name': item.product_name,
                'quantity': item.quantity,
                'unit_price': float(item.unit_price),
                'line_total': float(item.line_total),
            }
            for item in order.items.all()
        ],
    }


def _complete_paid_order(order, reference, paystack_data):
    """
    Validate Paystack transaction payload against the locked ShopOrder and mark it paid.
    Must be called inside transaction.atomic() with select_for_update() on `order`.
    """
    if order.payment_verified:
        if order.paystack_reference == reference:
            return True, None
        return False, 'This order has already been paid with a different reference.'

    # Prevent replay of a Paystack reference across orders
    duplicate_ref = ShopOrder.objects.filter(
        paystack_reference=reference,
        payment_verified=True,
    ).exclude(id=order.id).exists()
    if duplicate_ref:
        return False, 'This payment reference has already been applied to another order.'

    currency = (paystack_data.get('currency') or '').upper()
    if currency != 'GHS':
        return False, f'Unexpected payment currency: {currency}.'

    expected_pesewas = int(round(order.total_amount * 100))
    try:
        paid_pesewas = int(paystack_data.get('amount', 0))
    except (TypeError, ValueError):
        return False, 'Invalid payment amount returned by Paystack.'

    if paid_pesewas < expected_pesewas:
        return False, (
            f'Paid amount (GHS {paid_pesewas / 100:.2f}) does not match '
            f'order total (GHS {order.total_amount:.2f}).'
        )

    order.paystack_reference = reference
    order.payment_channel = (paystack_data.get('channel') or '')[:50]
    order.payment_verified = True
    order.status = 'paid'
    order.paid_at = timezone.now()
    order.status_notes = 'Payment confirmed via Paystack. Your order is being processed.'
    order.save()

    # Decrement product stock atomically
    for item in order.items.select_related('product'):
        product = item.product
        if product:
            new_qty = max(0, product.stock_quantity - item.quantity)
            product.stock_quantity = new_qty
            if new_qty == 0:
                product.in_stock = False
            product.save(update_fields=['stock_quantity', 'in_stock'])

    return True, None


def shop_view(request):
    """Shop page with product grid, category filters, search, sorting, and cart."""
    category_slug = request.GET.get('category', '').strip()
    search_query = request.GET.get('q', '').strip()
    sort_by = request.GET.get('sort', 'featured').strip()

    categories = ShopCategory.objects.all()
    products = ShopProduct.objects.select_related('category').prefetch_related('gallery_images').all()

    if category_slug:
        products = products.filter(category__slug=category_slug)

    if search_query:
        products = products.filter(
            Q(name__icontains=search_query)
            | Q(brand__icontains=search_query)
            | Q(description__icontains=search_query)
            | Q(specs_list__icontains=search_query)
            | Q(category__name__icontains=search_query)
        )

    sort_map = {
        'featured': ['-in_stock', '-is_featured', '-created_at'],
        'price_asc': ['-in_stock', 'price', '-created_at'],
        'price_desc': ['-in_stock', '-price', '-created_at'],
        'newest': ['-in_stock', '-created_at'],
    }
    products = products.order_by(*sort_map.get(sort_by, sort_map['featured']))

    context = {
        'categories': categories,
        'products': products,
        'active_category': category_slug,
        'search_query': search_query,
        'active_sort': sort_by,
        'paystack_public_key': os.environ.get('PAYSTACK_PUBLIC_KEY', ''),
        'delivery_options': SHOP_DELIVERY_OPTIONS,
    }
    return render(request, 'services/shop.html', context)


def shop_product_detail_view(request, slug):
    """Full product detail page with image gallery, specs table, and direct checkout."""
    product = get_object_or_404(
        ShopProduct.objects.select_related('category').prefetch_related('gallery_images'),
        slug=slug,
    )
    related_products = (
        ShopProduct.objects.filter(category=product.category, in_stock=True)
        .exclude(id=product.id)
        .select_related('category')
        .prefetch_related('gallery_images')[:4]
    )
    context = {
        'product': product,
        'gallery_images': product.get_all_images(),
        'spec_rows': product.get_spec_rows(),
        'related_products': related_products,
        'paystack_public_key': os.environ.get('PAYSTACK_PUBLIC_KEY', ''),
        'delivery_options': SHOP_DELIVERY_OPTIONS,
    }
    return render(request, 'services/shop_product_detail.html', context)


@require_POST
def create_shop_order_api(request):
    """Create an order from cart items. Returns order_ref, paystack_reference + totals."""
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid request data.'}, status=400)

    customer_name = data.get('customer_name', '').strip()
    customer_phone = data.get('customer_phone', '').strip()
    customer_email = data.get('customer_email', '').strip()
    delivery_method = data.get('delivery_method', 'standard').strip()
    delivery_address = data.get('delivery_address', '').strip()
    notes = data.get('notes', '').strip()
    cart_items = data.get('items', [])

    if delivery_method not in DELIVERY_FEE_MAP:
        return JsonResponse({'success': False, 'error': 'Invalid delivery method selected.'}, status=400)

    if not customer_name or not customer_phone or not customer_email:
        return JsonResponse({
            'success': False,
            'error': 'Please provide your Full Name, Phone Number, and Email Address.'
        }, status=400)

    try:
        validate_email(customer_email)
    except ValidationError:
        return JsonResponse({'success': False, 'error': 'Please enter a valid email address.'}, status=400)

    if delivery_method != 'pickup' and not delivery_address:
        return JsonResponse({
            'success': False,
            'error': 'Please provide your delivery address.'
        }, status=400)

    if delivery_method == 'pickup' and not delivery_address:
        delivery_address = 'Store Pickup — TechStyle Solutions'

    if not isinstance(cart_items, list) or not cart_items:
        return JsonResponse({'success': False, 'error': 'Your cart is empty.'}, status=400)

    # Aggregate & validate quantities per product_id
    requested_quantities = {}
    for item in cart_items:
        if not isinstance(item, dict):
            return JsonResponse({'success': False, 'error': 'Invalid cart item format.'}, status=400)
        try:
            product_id = int(item.get('product_id'))
            quantity = int(item.get('quantity', 1))
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'error': 'Invalid product or quantity.'}, status=400)

        if quantity < 1 or quantity > 99:
            return JsonResponse({'success': False, 'error': 'Item quantity must be between 1 and 99.'}, status=400)

        requested_quantities[product_id] = requested_quantities.get(product_id, 0) + quantity

    with transaction.atomic():
        products = {
            p.id: p
            for p in ShopProduct.objects.select_for_update().filter(id__in=requested_quantities.keys())
        }

        if len(products) != len(requested_quantities):
            return JsonResponse({
                'success': False,
                'error': 'One or more products in your cart are no longer available.'
            }, status=400)

        line_items = []
        subtotal = Decimal('0.00')
        for product_id, quantity in requested_quantities.items():
            product = products[product_id]
            if not product.is_available:
                return JsonResponse({
                    'success': False,
                    'error': f'"{product.name}" is currently out of stock.'
                }, status=400)
            if quantity > product.stock_quantity:
                return JsonResponse({
                    'success': False,
                    'error': f'Only {product.stock_quantity} unit(s) of "{product.name}" left in stock.'
                }, status=400)

            line_items.append((product, quantity))
            subtotal += product.price * quantity

        delivery_fee = DELIVERY_FEE_MAP[delivery_method]
        total = subtotal + delivery_fee

        order = ShopOrder.objects.create(
            customer_name=customer_name,
            customer_phone=customer_phone,
            customer_email=customer_email,
            delivery_method=delivery_method,
            delivery_address=delivery_address,
            notes=notes,
            status='pending_payment',
            status_notes='Order created. Awaiting payment confirmation.',
            subtotal_amount=subtotal,
            delivery_fee=delivery_fee,
            total_amount=total,
        )
        order.paystack_reference = f"{order.order_ref}-{uuid.uuid4().hex[:6].upper()}"
        order.save(update_fields=['paystack_reference'])

        for product, quantity in line_items:
            OrderItem.objects.create(
                order=order,
                product=product,
                product_name=product.name,
                quantity=quantity,
                unit_price=product.price,
            )

    return JsonResponse({
        'success': True,
        'order_id': order.id,
        'order_ref': order.order_ref,
        'paystack_reference': order.paystack_reference,
        'subtotal_amount': float(subtotal),
        'delivery_fee': float(delivery_fee),
        'total_amount': float(total),
        'amount_pesewas': int(round(total * 100)),
        'customer_email': customer_email,
    })


@require_POST
def verify_paystack_payment_api(request):
    """Verify Paystack payment against order total and update order status."""
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid request.'}, status=400)

    reference = data.get('reference', '').strip()
    order_id = data.get('order_id')

    if not reference or not order_id:
        return JsonResponse({'success': False, 'error': 'Missing reference or order.'}, status=400)

    paystack_secret = os.environ.get('PAYSTACK_SECRET_KEY', '').strip()
    if not paystack_secret:
        return JsonResponse({'success': False, 'error': 'Paystack is not configured on the server.'}, status=500)

    headers = {'Authorization': f'Bearer {paystack_secret}'}

    try:
        response = http_requests.get(
            f'https://api.paystack.co/transaction/verify/{reference}',
            headers=headers,
            timeout=15
        )
        result = response.json()
    except Exception:
        return JsonResponse({'success': False, 'error': 'Could not reach Paystack to verify payment.'}, status=502)

    paystack_data = result.get('data') or {}
    if not (result.get('status') and paystack_data.get('status') == 'success'):
        return JsonResponse({
            'success': False,
            'error': result.get('message') or 'Payment verification failed.'
        }, status=400)

    with transaction.atomic():
        order = ShopOrder.objects.select_for_update().filter(id=order_id).first()
        if not order:
            return JsonResponse({'success': False, 'error': 'Order not found.'}, status=404)

        ok, err_msg = _complete_paid_order(order, reference, paystack_data)
        if not ok:
            return JsonResponse({'success': False, 'error': err_msg}, status=400)

    order_summary = _serialize_order_summary(order)
    return JsonResponse({
        'success': True,
        'order_ref': order.order_ref,
        'order': order_summary,
        'message': f'Payment verified! Your order reference is {order.order_ref}.'
    })


@csrf_exempt
@require_POST
def paystack_webhook_api(request):
    """Handle Paystack webhook events (charge.success) with HMAC-SHA512 verification."""
    paystack_secret = os.environ.get('PAYSTACK_SECRET_KEY', '').strip()
    signature = request.headers.get('X-Paystack-Signature', '')

    if not paystack_secret or not signature:
        return HttpResponse(status=401)

    expected_sig = hmac.new(
        paystack_secret.encode('utf-8'),
        request.body,
        hashlib.sha512,
    ).hexdigest()

    if not hmac.compare_digest(expected_sig, signature):
        return HttpResponse(status=401)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return HttpResponse(status=400)

    if payload.get('event') == 'charge.success':
        paystack_data = payload.get('data') or {}
        reference = (paystack_data.get('reference') or '').strip()
        metadata = paystack_data.get('metadata') or {}
        order_ref = (metadata.get('order_ref') or '').strip()

        if reference:
            with transaction.atomic():
                order = ShopOrder.objects.select_for_update().filter(paystack_reference=reference).first()
                if not order and order_ref:
                    order = ShopOrder.objects.select_for_update().filter(order_ref=order_ref).first()
                if order:
                    _complete_paid_order(order, reference, paystack_data)

    return HttpResponse(status=200)


def track_shop_order_api(request):
    """Look up a ShopOrder by order_ref for customer order tracking."""
    ref = request.GET.get('ref', '').strip()
    if not ref:
        return JsonResponse({'error': 'Order reference is required.'}, status=400)

    order = ShopOrder.objects.prefetch_related('items').filter(order_ref__iexact=ref).first()
    if not order:
        return JsonResponse({
            'found': False,
            'message': f'No order found matching reference "{ref}".'
        })

    status_steps = ['pending_payment', 'paid', 'confirmed', 'processing', 'dispatched', 'delivered']
    if order.status == 'cancelled':
        progress_percentage = 0
    elif order.status in status_steps:
        progress_percentage = int(((status_steps.index(order.status) + 1) / len(status_steps)) * 100)
    else:
        progress_percentage = 0

    return JsonResponse({
        'found': True,
        'progress_percentage': progress_percentage,
        'order': _serialize_order_summary(order),
    })
