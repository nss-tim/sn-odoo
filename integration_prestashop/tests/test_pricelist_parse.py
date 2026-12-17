# See LICENSE file for full copyright and licensing details.

from odoo.tests import tagged, TransactionCase

from ..prestashop_api import PrestaShopApiClient


@tagged('post_install', '-at_install', 'test_prestashop_pricelist_parse')
class TestPrestashopPricelistParse(TransactionCase):
    """`specific_price` record of PrestaShop to the plain item of the pricelist import.

    PrestaShop stores `price = -1` for "do not override the price" and a real `0.000000` for a free
    price. Both must stay distinguishable after parsing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # The parser only reads the date format from the client, no connection is needed
        cls.client = PrestaShopApiClient.__new__(PrestaShopApiClient)
        cls.client._datetime_format = '%Y-%m-%d %H:%M:%S'

    @staticmethod
    def _record(price):
        return {
            'id': '91389',
            'price': price,
            'reduction': '0.000000',
            'reduction_type': 'amount',
            'from_quantity': '0',
            'from': '0000-00-00 00:00:00',
            'to': '0000-00-00 00:00:00',
            'reduction_tax': '0',
        }

    def test_price_marker_is_not_a_price(self):
        vals = self.client._parse_prices_vals(self._record('-1.000000'))

        self.assertFalse(vals['has_fixed_price'])

    def test_zero_price_is_a_price(self):
        vals = self.client._parse_prices_vals(self._record('0.000000'))

        self.assertTrue(vals['has_fixed_price'])
        self.assertEqual(vals['fixed_price'], 0.0)

    def test_positive_price_is_a_price(self):
        vals = self.client._parse_prices_vals(self._record('12.500000'))

        self.assertTrue(vals['has_fixed_price'])
        self.assertEqual(vals['fixed_price'], 12.5)
