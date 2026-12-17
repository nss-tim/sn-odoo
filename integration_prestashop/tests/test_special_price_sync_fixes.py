# See LICENSE file for full copyright and licensing details.

from types import SimpleNamespace

from odoo.tests import tagged, TransactionCase

from odoo.addons.integration.tools import PriceList

from .test_integration_prestashop import TestIntegrationPrestashopCommon
from ..prestashop_api import PrestaShopApiClient, NULL_DATETIME


class FakeRow:

    def __init__(self, **fields):
        self.__dict__['_fields'] = fields
        self.__dict__['id'] = int(fields['id'])

    def __getattr__(self, name):
        return self._fields.get(name)


class FakeRows:
    """What `specific_price.search()` and `get()` return: iterable records with `ids`, `_ids` and `delete()`."""

    def __init__(self, shop, rows):
        self._shop = shop
        self._rows = rows
        self._ids = [row.id for row in rows]

    def __iter__(self):
        return iter(self._rows)

    def __bool__(self):
        return bool(self._ids)

    @property
    def ids(self):
        return self._ids

    def delete(self):
        self._shop.deleted.extend(self._ids)
        return True


class FakeModel:

    def __init__(self, shop):
        self.__dict__.update(_shop=shop, _vals={})

    def __setattr__(self, key, value):
        self._vals[key] = value

    def _matching(self, filters):
        def matches(row, key, value):
            allowed = value[1:-1].split('|') if value.startswith('[') else [value]
            return str(row[key]) in allowed

        return [row for row in self._shop.rows if all(matches(row, key, value) for key, value in filters.items())]

    def search(self, filters):
        return FakeRows(self._shop, [FakeRow(**row) for row in self._matching(filters)])

    def search_read(self, filters=None, fields=None, **kw):
        return [dict(row) for row in self._matching(filters or {})]

    def get(self, ids):
        return FakeRows(self._shop, [FakeRow(id=x) for x in ids])

    def save(self):
        self._shop.created.append(dict(self._vals))
        return {'id': str(1000 + len(self._shop.created))}


class FakeShop:

    def __init__(self, rows):
        self.rows = rows
        self.deleted = []
        self.created = []

    def model(self, name):
        return FakeModel(self)


def _make_adapter(shop):
    adapter = PrestaShopApiClient.__new__(PrestaShopApiClient)
    adapter._integration_id = None
    adapter._integration_name = 'PrestaShop Sync Fixes Test'
    adapter._settings = {'multicurrency_group_codes': [], 'currency_ids': {}}
    adapter._client = shop
    return adapter


def _row(row_id, product='7', attr='0', group='3', qty='0'):
    return {'id': str(row_id), 'id_product': product, 'id_product_attribute': attr, 'id_group': group,
            'from_quantity': qty, 'from': NULL_DATETIME, 'to': NULL_DATETIME,
            'id_customer': '0', 'id_cart': '0', 'id_specific_price_rule': '0'}


def _rule(min_quantity=0, external_item_ids=()):
    return {
        '_item_id': 7, '_external_item_ids': list(external_item_ids), 'external_group_id': '3', 'price': 10.0,
        'reduction': 0, 'reduction_type': 'amount', 'min_quantity': min_quantity, 'date_start': False,
        'date_end': False, 'reduction_tax_included': False,
    }


def _price_list(res_model, ext_id, rules):
    return PriceList(SimpleNamespace(id=1, env=None), 1, res_model, ext_id, rules, False)


@tagged('post_install', '-at_install', 'test_prestashop_special_price_sync_fixes')
class TestPrestashopSpecialPriceSyncFixesApi(TransactionCase):

    def test_update_keeps_rows_of_other_quantities(self):
        shop = FakeShop([_row(10, qty='5'), _row(11, qty='0')])
        adapter = _make_adapter(shop)
        data_class = _price_list('product.template', '7', [_rule(min_quantity=0)])

        self.assertEqual(adapter._find_to_unlink_prices(data_class, shop.rows), [11])

    def test_variant_export_drops_its_old_product_row(self):
        shop = FakeShop([_row(50, attr='0'), _row(51, attr='44')])
        adapter = _make_adapter(shop)
        # Row 50 is the product row 2.4.0 wrote for this variant rule; row 99 is already gone from PrestaShop.
        data_class = _price_list('product.product', '7-44', [_rule(external_item_ids=[50, 99])])

        adapter._export_specific_price_multi(data_class, updating=False)

        self.assertEqual(sorted(shop.deleted), [50, 51])
        self.assertEqual(sorted(data_class.unlinked), [50, 99])
        self.assertEqual([(x['id_product_attribute'], x['id_group']) for x in shop.created], [('44', '3')])


@tagged('post_install', '-at_install', 'test_prestashop_special_price_sync_fixes')
class TestPrestashopSpecialPriceSyncFixes(TestIntegrationPrestashopCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        integration = cls.integration
        cls.group = cls.env['integration.product.pricelist.external'].create({
            'integration_id': integration.id, 'code': '92', 'name': 'Sync Fixes Group',
        })
        cls.pricelist = cls.env['product.pricelist'].create({
            'name': 'Sync Fixes', 'currency_id': cls.env.ref('base.EUR').id, 'company_id': cls.company.id,
        })
        cls.env['integration.product.pricelist.mapping'].create({
            'integration_id': integration.id, 'external_pricelist_id': cls.group.id, 'pricelist_id': cls.pricelist.id,
        })

        attribute = cls.env['product.attribute'].create({
            'name': 'Sync Fixes Size', 'value_ids': [(0, 0, {'name': 'S'}), (0, 0, {'name': 'M'})],
        })
        attribute_line = {'attribute_id': attribute.id, 'value_ids': [(6, 0, attribute.value_ids.ids)]}
        cls.template = cls.env['product.template'].create({
            'name': 'Sync Fixes Product', 'type': 'consu', 'attribute_line_ids': [(0, 0, attribute_line)],
        })
        cls.template.write({'integration_ids': [(4, integration.id)]})
        cls.template.product_variant_ids.write({'integration_ids': [(4, integration.id)]})

        template_external = cls.env['integration.product.template.external'].create_or_update({
            'integration_id': integration.id, 'code': '9200', 'name': 'Sync Fixes Product',
        })
        template_external.create_or_update_mapping(cls.template.id)
        for index, variant in enumerate(cls.template.product_variant_ids, start=1):
            variant_external = cls.env['integration.product.product.external'].create_or_update({
                'integration_id': integration.id, 'code': f'9200-{index}', 'name': variant.display_name,
                'external_product_template_id': template_external.id,
            })
            variant_external.create_or_update_mapping(variant.id)

        cls.variant = cls.template.product_variant_ids[0]
        cls.item = cls.env['product.pricelist.item'].with_context(skip_product_export=True).create({
            'pricelist_id': cls.pricelist.id, 'applied_on': '0_product_variant', 'product_id': cls.variant.id,
            'compute_price': 'fixed', 'fixed_price': 9.0,
        })

    def test_variant_rule_is_exported_for_its_variant_with_the_old_template_row(self):
        # The row 2.4.0 wrote for this variant rule, tracked under the template.
        self.env['integration.product.pricelist.item.external'].create({
            'item_id': self.item.id, 'integration_id': self.integration.id, 'template_id': self.template.id,
            'external_item_id': 777,
        })

        __, variants = self.template.convert_pricelists(self.integration.id)
        variant_data = [x for x in variants if x[3]]

        self.assertEqual(len(variant_data), 1)
        res_id, res_model, code, prices, __ = variant_data[0]
        self.assertEqual((res_id, res_model), (self.variant.id, 'product.product'))
        self.assertEqual(code, self.variant.to_external_record(self.integration).code)
        self.assertEqual(prices[0]['_external_item_ids'], [777])

    def test_fixed_price_of_zero_is_exported_as_a_price(self):
        def exported_price(**values):
            self.item.with_context(skip_product_export=True).write(values)
            rule = self.item.to_export_format(self.integration, 'product.product')
            return float(_make_adapter(FakeShop([]))._prepare_specific_price_vals('9200', '1', rule)['price'])

        self.assertEqual(exported_price(fixed_price=0), 0, 'The product is free for the group')
        self.assertEqual(exported_price(fixed_price=9), 9)
        self.assertEqual(
            exported_price(compute_price='formula', price_discount=10), -1, 'A discount keeps the initial price',
        )

    def test_discount_queued_before_the_update_keeps_the_initial_price(self):
        # 2.4 put the price 0 and no `has_fixed_price` into the job of a discount rule
        self.item.with_context(skip_product_export=True).write({'compute_price': 'formula', 'price_discount': 10})
        rule = self.item.to_export_format(self.integration, 'product.product')
        rule.pop('has_fixed_price', None)
        rule['price'] = 0

        vals = _make_adapter(FakeShop([]))._prepare_specific_price_vals('9200', '1', rule)

        self.assertEqual(float(vals['price']), -1, 'The product must not become free')
        self.assertEqual(float(vals['reduction']), 0.1)

    def test_settings_list_mapped_customer_groups(self):
        all_groups = self.env['integration.product.pricelist.external'].create({
            'integration_id': self.integration.id, 'code': '0', 'name': 'All Groups',
        })
        mapping = self.env['integration.product.pricelist.mapping'].create({
            'integration_id': self.integration.id, 'external_pricelist_id': all_groups.id,
        })
        self.assertNotIn('0', self.integration.to_dictionary()['mapped_group_codes'])

        mapping.pricelist_id = self.pricelist
        self.assertIn('0', self.integration.to_dictionary()['mapped_group_codes'])

        # An archived pricelist stays mapped: its rules are no longer exported, so its rows are cleared
        self.pricelist.active = False
        self.assertIn('0', self.integration.to_dictionary()['mapped_group_codes'])

    def test_force_sync_counts_products_without_exclusion_flag(self):
        Pricelist = self.env['product.pricelist']
        before = Pricelist._prepare_prestashop_force_sync_pricelist(self.integration)
        self.env.flush_all()
        self.env.cr.execute(
            'UPDATE product_template SET to_force_sync_pricelist = true, exclude_from_synchronization = NULL '
            'WHERE id = %s', (self.template.id,),
        )

        self.assertEqual(Pricelist._prepare_prestashop_force_sync_pricelist(self.integration), before + 1)
