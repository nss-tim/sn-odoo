# See LICENSE file for full copyright and licensing details.

from unittest.mock import MagicMock

from odoo.tests import tagged

from .patch.prestashop_api_patch import BaseModelPatchTest
from .test_integration_prestashop import TestIntegrationPrestashopCommon
from ..prestashop.base_model import BaseModel
from ..prestashop.webservice import PrestaShopAPIError


@tagged('post_install', '-at_install', 'test_integration_prestashop')
class TestPrestashopCustomerImport(TestIntegrationPrestashopCommon):
    """Customer reads follow the request's shop context and must cover every configured shop or group."""

    def setUp(self):
        super().setUp()
        self.core = self.adapter._Adapter__cache_core

    def _customer_vals(self, customer_id, id_shop, id_shop_group=None):
        return {
            'id': customer_id,
            'firstname': 'Test',
            'lastname': 'Customer',
            'email': 'test_customer@example.com',
            'id_lang': '1',
            'id_default_group': '3',
            'newsletter': '0',
            'newsletter_date_add': '0000-00-00 00:00:00',
            'date_add': '2021-03-23 12:03:05',
            'id_shop': id_shop,
            'id_shop_group': id_shop_group or id_shop,
        }

    def _address_vals(self, customer_id):
        return {
            'id': '6',
            'id_customer': customer_id,
            'company': '',
            'vat_number': '',
            'dni': '',
            'firstname': 'Test',
            'lastname': 'Customer',
            'address1': 'Buitenruststraat 117',
            'address2': '',
            'city': 'Middelburg',
            'id_country': '13',
            'id_state': '0',
            'phone': '1000034563',
            'phone_mobile': '',
            'other': '',
            'postcode': '4337 EL',
            'date_add': '2021-03-23 12:16:39',
        }

    def test_get_customer_ids_reads_every_configured_shop(self):
        """Customers shared between shops are returned once, not once per shop."""
        self.core._client.shop_ids = ['1', '2']
        calls = []

        def _search_read_by_blocks(model_self, filters, fields=None, **kwargs):
            calls.append({'filters': dict(filters), 'kwargs': dict(kwargs)})
            if kwargs.get('id_shop') == '1':
                return [{'id': '10'}, {'id': '11'}]
            return [{'id': '11'}, {'id': '12'}]

        self.patch(BaseModelPatchTest, 'search_read_by_blocks', _search_read_by_blocks)

        customer_ids = self.core.get_customer_ids(date_since='2024-01-01')

        self.assertEqual(customer_ids, ['10', '11', '12'])
        self.assertEqual([call['kwargs']['id_shop'] for call in calls], ['1', '2'])
        # The creation shop still narrows the import to the configured shops.
        self.assertTrue(all(call['filters']['id_shop'] == '[1|2]' for call in calls))
        # The date filter is applied to every shop context.
        self.assertTrue(all(call['filters']['date_upd'] == '>[2024-01-01]' for call in calls))

    def test_get_customer_ids_without_configured_shops_uses_the_default_context(self):
        """Without shop settings PrestaShop reads the shop the API URL points to."""
        self.core._client.shop_ids = []
        self.core._client.id_group_shop = ''
        calls = []

        def _search_read_by_blocks(model_self, filters, fields=None, **kwargs):
            calls.append({'filters': dict(filters), 'kwargs': dict(kwargs)})
            return [{'id': '10'}]

        self.patch(BaseModelPatchTest, 'search_read_by_blocks', _search_read_by_blocks)

        self.assertEqual(self.core.get_customer_ids(), ['10'])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['filters'], {})
        self.assertNotIn('id_shop', calls[0]['kwargs'])

    def test_get_customer_ids_without_configured_shops_reads_the_export_group(self):
        """The group context covers every shop of the group, not only the default one."""
        self.core._client.shop_ids = []
        self.core._client.id_group_shop = '2'
        calls = []

        def _search_read_by_blocks(model_self, filters, fields=None, **kwargs):
            calls.append({'filters': dict(filters), 'kwargs': dict(kwargs)})
            return [{'id': '10'}]

        self.patch(BaseModelPatchTest, 'search_read_by_blocks', _search_read_by_blocks)

        self.assertEqual(self.core.get_customer_ids(), ['10'])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['filters'], {})
        self.assertEqual(calls[0]['kwargs']['id_group_shop'], '2')
        self.assertNotIn('id_shop', calls[0]['kwargs'])

    def test_get_customer_and_addresses_reads_the_customer_directly(self):
        """A direct GET is not shop-narrowed, so the customer is found in any shop."""
        self.core._client.shop_ids = ['1', '2']
        read_calls = []
        address_calls = []

        def _read_by_id(model_self, item_id):
            read_calls.append(item_id)
            return self._customer_vals(item_id, '2')

        def _search_read(model_self, filters=None, with_translation=False, **kwargs):
            address_calls.append({'filters': dict(filters), 'kwargs': dict(kwargs)})
            return [self._address_vals(filters['id_customer'])]

        self.patch(BaseModelPatchTest, 'read_by_id', _read_by_id)
        self.patch(BaseModelPatchTest, 'search_read', _search_read)

        customer, addresses = self.core.get_customer_and_addresses('3')

        self.assertEqual(read_calls, ['3'])
        self.assertEqual(customer['id'], '3')
        self.assertEqual(customer['email'], 'test_customer@example.com')
        self.assertEqual(len(addresses), 1)
        self.assertEqual(addresses[0]['type'], 'invoice')
        # Addresses have no shop association, so no context is passed.
        self.assertEqual(address_calls[0]['kwargs'], {})

    def test_get_customer_and_addresses_skips_a_customer_of_a_shop_outside_the_configured_ones(self):
        """A shared customer created in a disabled shop is not imported by a direct read."""
        self.core._client.shop_ids = ['1']
        address_calls = []

        def _read_by_id(model_self, item_id):
            return self._customer_vals(item_id, '2')

        def _search_read(model_self, filters=None, with_translation=False, **kwargs):
            address_calls.append(dict(kwargs))
            return [self._address_vals(filters['id_customer'])]

        self.patch(BaseModelPatchTest, 'read_by_id', _read_by_id)
        self.patch(BaseModelPatchTest, 'search_read', _search_read)

        customer, addresses = self.core.get_customer_and_addresses('3')

        self.assertEqual((customer, addresses), ({}, []))
        self.assertEqual(address_calls, [])

    def test_get_customer_and_addresses_skips_a_customer_of_another_group(self):
        """The export group narrows a direct read the same way it narrows the customer list."""
        self.core._client.shop_ids = []
        self.core._client.id_group_shop = '2'
        address_calls = []

        def _read_by_id(model_self, item_id):
            return self._customer_vals(item_id, '5', id_shop_group='3')

        def _search_read(model_self, filters=None, with_translation=False, **kwargs):
            address_calls.append(dict(kwargs))
            return [self._address_vals(filters['id_customer'])]

        self.patch(BaseModelPatchTest, 'read_by_id', _read_by_id)
        self.patch(BaseModelPatchTest, 'search_read', _search_read)

        customer, addresses = self.core.get_customer_and_addresses('3')

        self.assertEqual((customer, addresses), ({}, []))
        self.assertEqual(address_calls, [])

    def test_read_by_id_treats_a_missing_record_as_empty(self):
        """A deleted customer keeps the friendly not-found error instead of a traceback."""
        client = MagicMock()
        client.get.side_effect = PrestaShopAPIError('Not Found', error_code=404)
        model = BaseModel(client)
        model._name = 'customer'

        self.assertEqual(model.read_by_id('999'), {})
