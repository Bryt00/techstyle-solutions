import hashlib
import hmac
import json
import os
from decimal import Decimal
from unittest.mock import patch, MagicMock
from django.test import TestCase, Client
from django.urls import reverse
from services.models import (
    ServiceBooking, ServiceCategory, ServiceItem,
    ShopCategory, ShopProduct, ShopProductImage, ShopOrder, OrderItem
)


class TechStyleSolutionsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.category_web = ServiceCategory.objects.create(
            name="Web Solutions & Software", slug="web-solutions", description="Custom Web Apps"
        )
        self.category_cctv = ServiceCategory.objects.create(
            name="CCTV & Security Systems", slug="cctv-security", description="HD CCTV Kits"
        )
        self.service_web = ServiceItem.objects.create(
            category=self.category_web, title="Custom Web Application", slug="custom-web-application",
            description="Django & React App", starting_price=1500.00
        )

    def test_home_page_status(self):
        response = self.client.get(reverse('services:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TECHSTYLE")

    def test_services_page_status(self):
        response = self.client.get(reverse('services:services'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Services Catalog")

    def test_cctv_page_status(self):
        response = self.client.get(reverse('services:cctv'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "CCTV")

    def test_networking_page_status(self):
        response = self.client.get(reverse('services:networking'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Networking")

    def test_repairs_page_status(self):
        response = self.client.get(reverse('services:repairs'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Repair")

    def test_portfolio_page_status(self):
        response = self.client.get(reverse('services:portfolio'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Portfolio")

    def test_contact_page_status(self):
        response = self.client.get(reverse('services:contact'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Contact")

    def test_create_booking_api(self):
        payload = {
            'customer_name': 'Test Client',
            'customer_phone': '0240001122',
            'customer_email': 'test@example.com',
            'service_type': 'Web Application Development',
            'details': 'Need Django portal built'
        }
        response = self.client.post(
            reverse('services:api_create_booking'),
            data=payload,
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertTrue('TS-' in data['booking_ref'])

    def test_track_repair_api(self):
        booking = ServiceBooking.objects.create(
            customer_name="Alice",
            customer_phone="0241112233",
            service_type="CCTV Installation",
            details="8-Cam IP System",
            status="in_progress"
        )
        response = self.client.get(reverse('services:api_track_repair'), {'ref': booking.booking_ref})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['found'])
        self.assertEqual(data['booking_ref'], booking.booking_ref)


class ShopCommerceTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.shop_cat = ShopCategory.objects.create(
            name="Laptops", slug="laptops", icon_name="laptop", order=1
        )
        self.product = ShopProduct.objects.create(
            category=self.shop_cat,
            name="ThinkPad X1 Carbon",
            slug="thinkpad-x1-carbon",
            description="Ultralight business laptop",
            image="shop/products/test.jpg",
            price=Decimal("4500.00"),
            old_price=Decimal("5000.00"),
            in_stock=True,
            stock_quantity=5,
            specs_list="Intel Core i7\n16GB RAM\n512GB NVMe SSD",
        )
        self.out_of_stock_product = ShopProduct.objects.create(
            category=self.shop_cat,
            name="Outdated Dock",
            slug="outdated-dock",
            description="No longer available",
            image="shop/products/test2.jpg",
            price=Decimal("300.00"),
            in_stock=False,
            stock_quantity=0,
        )

    def test_shop_page_filters_and_search(self):
        res = self.client.get(reverse('services:shop'), {'q': 'ThinkPad', 'sort': 'price_asc'})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "ThinkPad X1 Carbon")

    def test_create_order_validates_stock_and_delivery(self):
        # Quantity exceeding stock should fail
        res = self.client.post(
            reverse('services:api_shop_order'),
            data={
                'customer_name': 'Kwame Mensah',
                'customer_phone': '0241234567',
                'customer_email': 'kwame@example.com',
                'delivery_method': 'standard',
                'delivery_address': 'East Legon, Accra',
                'items': [{'product_id': self.product.id, 'quantity': 10}],
            },
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 400)
        self.assertFalse(res.json()['success'])

        # Valid order with standard delivery (GHS 30.00)
        res = self.client.post(
            reverse('services:api_shop_order'),
            data={
                'customer_name': 'Kwame Mensah',
                'customer_phone': '0241234567',
                'customer_email': 'kwame@example.com',
                'delivery_method': 'standard',
                'delivery_address': 'East Legon, Accra',
                'items': [{'product_id': self.product.id, 'quantity': 2}],
            },
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['subtotal_amount'], 9000.0)
        self.assertEqual(data['delivery_fee'], 30.0)
        self.assertEqual(data['total_amount'], 9030.0)
        self.assertEqual(data['amount_pesewas'], 903000)

    def test_create_order_pickup_allows_empty_address(self):
        res = self.client.post(
            reverse('services:api_shop_order'),
            data={
                'customer_name': 'Ama Boateng',
                'customer_phone': '0551234567',
                'customer_email': 'ama@example.com',
                'delivery_method': 'pickup',
                'delivery_address': '',
                'items': [{'product_id': self.product.id, 'quantity': 1}],
            },
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data['delivery_fee'], 0.0)
        self.assertEqual(data['total_amount'], 4500.0)

    @patch.dict(os.environ, {'PAYSTACK_SECRET_KEY': 'sk_test_dummy_secret'})
    @patch('services.views.http_requests.get')
    def test_verify_paystack_payment_checks_amount_and_decrements_stock(self, mock_get):
        order = ShopOrder.objects.create(
            customer_name='Kwame',
            customer_phone='0241234567',
            customer_email='kwame@example.com',
            delivery_method='pickup',
            delivery_address='Store Pickup',
            subtotal_amount=Decimal('4500.00'),
            delivery_fee=Decimal('0.00'),
            total_amount=Decimal('4500.00'),
            paystack_reference='TS-TEST01-ABCDEF',
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            quantity=2,
            unit_price=self.product.price,
        )

        # Underpaid response should be rejected
        underpaid_resp = MagicMock()
        underpaid_resp.json.return_value = {
            'status': True,
            'data': {
                'status': 'success',
                'reference': 'TS-TEST01-ABCDEF',
                'amount': 10000,  # GHS 100 instead of 4500
                'currency': 'GHS',
                'channel': 'mobile_money',
            }
        }
        mock_get.return_value = underpaid_resp

        res = self.client.post(
            reverse('services:api_verify_payment'),
            data={'reference': 'TS-TEST01-ABCDEF', 'order_id': order.id},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 400)
        order.refresh_from_db()
        self.assertFalse(order.payment_verified)

        # Exact amount should succeed & decrement stock
        valid_resp = MagicMock()
        valid_resp.json.return_value = {
            'status': True,
            'data': {
                'status': 'success',
                'reference': 'TS-TEST01-ABCDEF',
                'amount': 450000,
                'currency': 'GHS',
                'channel': 'mobile_money',
            }
        }
        mock_get.return_value = valid_resp

        res = self.client.post(
            reverse('services:api_verify_payment'),
            data={'reference': 'TS-TEST01-ABCDEF', 'order_id': order.id},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['success'])
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertTrue(order.payment_verified)
        self.assertEqual(order.status, 'paid')
        self.assertEqual(order.payment_channel, 'mobile_money')
        self.assertEqual(self.product.stock_quantity, 3)

    @patch.dict(os.environ, {'PAYSTACK_SECRET_KEY': 'sk_test_dummy_secret'})
    def test_paystack_webhook_signature_and_completion(self):
        order = ShopOrder.objects.create(
            customer_name='Esi',
            customer_phone='0201112233',
            customer_email='esi@example.com',
            delivery_method='pickup',
            delivery_address='Store Pickup',
            subtotal_amount=Decimal('4500.00'),
            delivery_fee=Decimal('0.00'),
            total_amount=Decimal('4500.00'),
            paystack_reference='TS-HOOK01-123456',
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            quantity=1,
            unit_price=self.product.price,
        )

        payload = json.dumps({
            'event': 'charge.success',
            'data': {
                'reference': 'TS-HOOK01-123456',
                'amount': 450000,
                'currency': 'GHS',
                'channel': 'card',
                'metadata': {'order_ref': order.order_ref},
            }
        }).encode('utf-8')

        # Invalid signature
        bad_res = self.client.post(
            reverse('services:api_paystack_webhook'),
            data=payload,
            content_type='application/json',
            HTTP_X_PAYSTACK_SIGNATURE='invalid_sig'
        )
        self.assertEqual(bad_res.status_code, 401)

        # Valid signature
        sig = hmac.new(b'sk_test_dummy_secret', payload, hashlib.sha512).hexdigest()
        good_res = self.client.post(
            reverse('services:api_paystack_webhook'),
            data=payload,
            content_type='application/json',
            HTTP_X_PAYSTACK_SIGNATURE=sig
        )
        self.assertEqual(good_res.status_code, 200)
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertTrue(order.payment_verified)
        self.assertEqual(order.status, 'paid')
        self.assertEqual(self.product.stock_quantity, 4)

    def test_track_shop_order_api(self):
        order = ShopOrder.objects.create(
            customer_name='Kojo',
            customer_phone='0249998877',
            customer_email='kojo@example.com',
            delivery_method='standard',
            delivery_address='Kumasi',
            subtotal_amount=Decimal('4500.00'),
            delivery_fee=Decimal('30.00'),
            total_amount=Decimal('4530.00'),
            status='dispatched',
        )
        res = self.client.get(reverse('services:api_track_shop_order'), {'ref': order.order_ref})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['found'])
        self.assertEqual(data['order']['status_code'], 'dispatched')
        self.assertGreater(data['progress_percentage'], 50)

    def test_product_detail_page_specs_and_gallery(self):
        self.product.brand = "Lenovo"
        self.product.specs_list = "Processor: Intel Core i7\nRAM: 16GB DDR5\nSSD: 512GB NVMe"
        self.product.save()
        ShopProductImage.objects.create(
            product=self.product,
            image="shop/products/gallery/side_view.jpg",
            caption="Side Ports View",
            order=1,
        )

        res = self.client.get(reverse('services:shop_product_detail', args=[self.product.slug]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "ThinkPad X1 Carbon")
        self.assertContains(res, "Lenovo")
        self.assertContains(res, "Technical Specifications")
        self.assertContains(res, "Intel Core i7")
        self.assertContains(res, "1 / 2")
        self.assertEqual(len(self.product.get_all_images()), 2)
        self.assertEqual(self.product.get_spec_rows()[0], {'label': 'Processor', 'value': 'Intel Core i7'})
