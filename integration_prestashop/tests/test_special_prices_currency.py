# See LICENSE file for full copyright and licensing details.

from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged, TransactionCase

from odoo.addons.integration.tools import PriceList

from .patch.prestashop_api_patch import PrestashopAPIClientPatchTest
from .test_integration_prestashop import TestIntegrationPrestashopCommon
from ..prestashop_api import PrestaShopApiClient, NULL_DATETIME


OTHER_PERIOD = '2026-01-01 00:00:00'


def _matches(row_value, filter_value):
    if filter_value.startswith('['):
        return row_value in filter_value[1:-1].split('|')

    return row_value == filter_value


class FakeModel:

    def __init__(self, shop, name):
        self.__dict__.update(_shop=shop, _name=name, _vals={}, _ids=[])

    def __setattr__(self, key, value):
        self._vals[key] = value

    def search_read(self, filters=None, fields=None, **kw):
        filters = filters or {}
        self._shop.requests.append((self._name, dict(filters)))

        rows = [
            row for row in self._shop.tables.get(self._name, [])
            if all(_matches(row.get(key), value) for key, value in filters.items())
        ]
        return [{key: row[key] for key in fields} if fields else dict(row) for row in rows]

    def search_read_by_blocks(self, filters, fields=None, **kw):
        return self.search_read(filters, fields)

    def get(self, ids):
        self.__dict__['_ids'] = list(ids)
        return self

    def delete(self):
        self._shop.deleted.extend(self._ids)
        return True

    def save(self):
        self._shop.created.append(dict(self._vals))
        return {'id': str(1000 + len(self._shop.created))}


class FakeShop:
    """PrestaShop webservice: serves the tables and records requests, deleted ids and created rows."""

    def __init__(self, tables):
        self.tables = tables
        self.requests = []
        self.deleted = []
        self.created = []

    def model(self, name):
        return FakeModel(self, name)


def _make_adapter(shop, multicurrency_group_codes=(), currency_ids=None, mapped_group_codes=('3',)):
    adapter = PrestaShopApiClient.__new__(PrestaShopApiClient)
    adapter._integration_id = None
    adapter._integration_name = 'PrestaShop Currency Test'
    adapter._datetime_format = '%Y-%m-%d %H:%M:%S'
    adapter._settings = {
        'multicurrency_group_codes': list(multicurrency_group_codes),
        'currency_ids': currency_ids or {},
        'mapped_group_codes': list(mapped_group_codes),
    }
    adapter._client = shop
    return adapter


def _row(row_id, id_currency, period=NULL_DATETIME, id_group='3', **owner):
    return {
        'id': str(row_id),
        'id_product': '55',
        'id_product_attribute': '0',
        'id_group': id_group,
        'id_currency': id_currency,
        'from_quantity': '1',
        'from': period,
        'to': period,
        'id_customer': '0',
        'id_cart': '0',
        'id_specific_price_rule': '0',
        **owner,
    }


def _rule(currency_code, external_item_ids=(), id_group='3'):
    return {
        '_item_id': 7,
        '_external_item_ids': list(external_item_ids),
        'external_group_id': id_group,
        'currency_code': currency_code,
        'price': 10.0,
        'reduction': 0,
        'reduction_type': 'amount',
        'min_quantity': 1,
        'date_start': False,
        'date_end': False,
        'reduction_tax_included': False,
    }


def _price_list(rules):
    return PriceList(SimpleNamespace(id=1, env=None), 1, 'product.template', '55', rules, False)


@tagged('post_install', '-at_install', 'test_prestashop_special_prices_currency')
class TestPrestashopSpecialPricesCurrencyApi(TransactionCase):

    def test_currency_ids_are_the_active_currencies(self):
        shop = FakeShop({'currency': [
            {'id': '1', 'iso_code': 'EUR', 'active': '1', 'deleted': '0'},
            {'id': '2', 'iso_code': 'USD', 'active': '1', 'deleted': '0'},
            {'id': '3', 'iso_code': 'GBP', 'active': '0', 'deleted': '0'},
            {'id': '4', 'iso_code': 'PLN', 'active': '1', 'deleted': '1'},
        ]})

        self.assertEqual(_make_adapter(shop).get_currency_ids(), {'EUR': '1', 'USD': '2'})

    def test_group_with_one_pricelist_writes_every_currency_and_replaces_any_row(self):
        shop = FakeShop({'specific_price': [_row(10, '0'), _row(11, '2')]})
        adapter = _make_adapter(shop)

        adapter._export_specific_price_multi(_price_list([_rule('EUR')]), updating=False)

        self.assertEqual(sorted(shop.deleted), [10, 11])
        self.assertEqual([(x['id_group'], x['id_currency']) for x in shop.created], [('3', '0')])

    def test_group_with_several_pricelists_keeps_rows_of_other_currencies(self):
        shop = FakeShop({'specific_price': [_row(10, '0'), _row(11, '1'), _row(12, '2')]})
        adapter = _make_adapter(shop, ['3'], {'EUR': '1', 'USD': '2'})

        adapter._export_specific_price_multi(_price_list([_rule('EUR')]), updating=False)

        self.assertEqual(sorted(shop.deleted), [10, 11])
        self.assertEqual([(x['id_group'], x['id_currency']) for x in shop.created], [('3', '1')])

    def test_update_replaces_rows_of_the_rule_currency_and_its_own_rows(self):
        shop = FakeShop({'specific_price': [
            _row(10, '0'),
            _row(11, '1'),
            _row(12, '2'),
            _row(13, '2', period=OTHER_PERIOD),  # written by this item before, in another currency
        ]})
        adapter = _make_adapter(shop, ['3'], {'EUR': '1', 'USD': '2'})
        data_class = _price_list([_rule('EUR', external_item_ids=[13])])

        adapter._export_specific_price_multi(data_class, updating=True)

        self.assertEqual(sorted(shop.deleted), [10, 11, 13])
        self.assertEqual(data_class.unlinked, [10, 11, 13])

    def test_import_reads_the_pricelist_currency_only_for_a_group_with_several_pricelists(self):
        shop = FakeShop({'shop': [{'id': '1', 'id_shop_group': '1'}]})
        adapter = _make_adapter(shop, ['3'], {'EUR': '1', 'USD': '2'})

        adapter.get_special_prices([], currency_code='USD', id_group='3')
        adapter.get_special_prices([], currency_code='USD', id_group='4')

        filters = [x for name, x in shop.requests if name == 'specific_price']
        self.assertEqual(filters[0].get('id_currency'), '2')
        self.assertNotIn('id_currency', filters[1])

    def test_rule_queued_before_the_upgrade_writes_every_currency(self):
        shop = FakeShop({'specific_price': []})
        adapter = _make_adapter(shop, ['3'], {'EUR': '1', 'USD': '2'})
        rule = _rule('EUR')
        del rule['currency_code']

        adapter._export_specific_price_multi(_price_list([rule]), updating=False)

        self.assertEqual([x['id_currency'] for x in shop.created], ['0'])

    def test_full_export_replaces_own_rows_left_in_the_old_pricelist_currency(self):
        shop = FakeShop({'specific_price': [
            _row(10, '2'),  # written by this item when its pricelist was in USD
            _row(11, '1'),  # the EUR pricelist of the group
        ]})
        adapter = _make_adapter(shop, ['3'], {'EUR': '1', 'USD': '2', 'GBP': '4'})

        adapter._export_specific_price_multi(_price_list([_rule('GBP', external_item_ids=[10])]), updating=False)

        self.assertEqual(shop.deleted, [10])
        self.assertEqual([x['id_currency'] for x in shop.created], ['4'])


@tagged('post_install', '-at_install', 'test_prestashop_special_prices_currency')
class TestPrestashopSpecialPricesCurrency(TestIntegrationPrestashopCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.eur = cls.env.ref('base.EUR')
        cls.usd = cls.env.ref('base.USD')
        cls.usd.active = True

        cls.group = cls.env['integration.product.pricelist.external'].create({
            'integration_id': cls.integration.id,
            'code': '91',
            'name': 'Wholesale',
        })
        cls.pricelist_eur, cls.pricelist_eur_2, cls.pricelist_usd = cls.env['product.pricelist'].create([
            {'name': 'Wholesale EUR', 'currency_id': cls.eur.id, 'company_id': cls.company.id},
            {'name': 'Wholesale EUR 2', 'currency_id': cls.eur.id, 'company_id': cls.company.id},
            {'name': 'Wholesale USD', 'currency_id': cls.usd.id, 'company_id': cls.company.id},
        ])

    def _map(self, pricelist):
        return self.env['integration.product.pricelist.mapping'].create({
            'integration_id': self.integration.id,
            'external_pricelist_id': self.group.id,
            'pricelist_id': pricelist.id,
        })

    def _patch_currencies(self, currency_ids):
        return patch.object(PrestashopAPIClientPatchTest, 'get_currency_ids', return_value=currency_ids)

    def test_group_takes_one_pricelist_per_currency(self):
        self._map(self.pricelist_eur)

        with self.assertRaises(ValidationError):
            self._map(self.pricelist_eur_2)

    def test_line_added_on_the_store_form_belongs_to_the_store(self):
        self.integration.write({'pricelist_mapping_ids': [(0, 0, {
            'external_pricelist_id': self.group.id,
            'pricelist_id': self.pricelist_eur.id,
        })]})
        line = self.integration.pricelist_mapping_ids.filtered(lambda rec: rec.pricelist_id == self.pricelist_eur)

        self.assertEqual(line.integration_id, self.integration)

        self.integration.write({'pricelist_mapping_ids': [(2, line.id)]})

        self.assertFalse(line.exists())

    def test_pricelist_currency_change_into_a_currency_the_group_has_is_refused(self):
        with self._patch_currencies({'EUR': '1', 'USD': '2'}):
            self._map(self.pricelist_eur)
            self._map(self.pricelist_usd)

        with self.assertRaisesRegex(ValidationError, 'E601'):
            self.pricelist_usd.currency_id = self.eur

    def test_pricelist_currency_change_into_a_currency_missing_in_prestashop_is_refused(self):
        gbp = self.env.ref('base.GBP')
        gbp.active = True
        with self._patch_currencies({'EUR': '1', 'USD': '2'}):
            self._map(self.pricelist_eur)
            self._map(self.pricelist_usd)

            with self.assertRaisesRegex(UserError, 'E602'):
                self.pricelist_usd.currency_id = gbp

    def test_second_pricelist_loads_the_currencies_into_the_settings(self):
        with self._patch_currencies({'EUR': '1', 'USD': '2'}) as get_currency_ids:
            self._map(self.pricelist_eur)
            self.assertFalse(get_currency_ids.called)

            self._map(self.pricelist_usd)
            self.assertEqual(get_currency_ids.call_count, 1)

        settings = self.integration.to_dictionary()
        self.assertIn('91', settings['multicurrency_group_codes'])
        self.assertEqual(settings['currency_ids'], {'EUR': '1', 'USD': '2'})

    def test_known_currencies_are_not_read_again(self):
        self.integration.prestashop_currency_ids = {'EUR': '1', 'USD': '2'}

        with self._patch_currencies({}) as get_currency_ids:
            self._map(self.pricelist_eur)
            self._map(self.pricelist_usd)

        self.assertFalse(get_currency_ids.called)

    def test_pricelist_in_a_currency_missing_in_prestashop_is_refused(self):
        self._map(self.pricelist_eur)

        with self._patch_currencies({'EUR': '1'}), self.assertRaises(UserError):
            self._map(self.pricelist_usd)

    def test_export_reads_currencies_again_and_fails_when_one_is_missing(self):
        with self._patch_currencies({'EUR': '1', 'USD': '2'}):
            self._map(self.pricelist_eur)
            self._map(self.pricelist_usd)

        self.integration.prestashop_currency_ids = {'EUR': '1'}

        with self._patch_currencies({'EUR': '1'}) as get_currency_ids, self.assertRaises(UserError):
            self.integration._export_pricelist_data([])

        self.assertEqual(get_currency_ids.call_count, 1)

    def test_export_format_carries_the_pricelist_currency(self):
        self._map(self.pricelist_usd)
        item = self.env['product.pricelist.item'].create({
            'pricelist_id': self.pricelist_usd.id,
            'applied_on': '3_global',
            'compute_price': 'fixed',
            'fixed_price': 10,
        })

        vals = item.to_export_format(self.integration, 'product.template')

        self.assertEqual(vals['currency_code'], 'USD')
        self.assertEqual(vals['external_group_id'], '91')

    def test_same_rule_in_two_currencies_is_not_a_duplicate(self):
        price = {
            'external_group_id': '91',
            'min_quantity': 1,
            'reduction': 10,
            'reduction_type': 'percentage',
        }

        self.assertFalse(self.integration._find_duplicated_specific_prices([
            {**price, 'currency_code': 'EUR'},
            {**price, 'currency_code': 'USD'},
        ]))
        self.assertTrue(self.integration._find_duplicated_specific_prices([
            {**price, 'currency_code': 'EUR'},
            {**price, 'currency_code': 'EUR'},
        ]))
