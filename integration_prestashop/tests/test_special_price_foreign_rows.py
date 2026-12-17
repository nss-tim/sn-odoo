# See LICENSE file for full copyright and licensing details.

from types import SimpleNamespace

from odoo.tests import tagged, TransactionCase

from odoo.addons.integration.tools import PriceList

from .test_special_prices_currency import FakeShop, _make_adapter, _row, _rule


class EmptyFilterShop(FakeShop):
    """PrestaShop reads an empty filter such as `filter[id_group]=[]` as 0 (checked on PrestaShop 9.2)."""

    def model(self, name):
        model = super().model(name)
        search_read = model.search_read

        def search_read_empty_as_zero(filters=None, fields=None, **kw):
            filters = {key: '[0]' if value == '[]' else value for key, value in (filters or {}).items()}
            return search_read(filters, fields, **kw)

        model.__dict__['search_read'] = search_read_empty_as_zero
        return model


def _price_list(rules, force_sync=False, model='product.template', code='55'):
    return PriceList(SimpleNamespace(id=1, env=None), 1, model, code, rules, force_sync)


def _foreign_rows(id_group='3'):
    """Rows PrestaShop writes for one customer, one cart and a catalog price rule."""
    return [
        _row(11, '0', id_group=id_group, id_customer='42'),
        _row(12, '0', id_group=id_group, id_cart='5'),
        _row(13, '0', id_group=id_group, id_specific_price_rule='2'),
    ]


@tagged('post_install', '-at_install', 'test_prestashop_special_price_foreign_rows')
class TestPrestashopSpecialPriceForeignRows(TransactionCase):

    def test_export_replaces_own_rows_only(self):
        shop = FakeShop({'specific_price': [_row(10, '0'), *_foreign_rows()]})

        _make_adapter(shop)._export_specific_price_multi(_price_list([_rule('EUR')]), updating=False)

        self.assertEqual(shop.deleted, [10])
        self.assertEqual(len(shop.created), 1)

    def test_import_reads_own_rows_only(self):
        row = {'price': '-1', 'reduction': '0.1', 'reduction_type': 'percentage', 'from_quantity': '1',
               'reduction_tax': '1', 'id_shop': '0', 'id_shop_group': '0'}
        shop = FakeShop({
            'shop': [{'id': '1', 'id_shop_group': '1'}],
            'specific_price': [{**x, **row} for x in [_row(10, '0'), *_foreign_rows()]],
        })

        data = _make_adapter(shop).get_special_prices([], id_group='3')

        self.assertEqual([x['id'] for x in data[('55', '0')]], [10])

    def test_export_without_rules_leaves_all_groups_rows(self):
        shop = EmptyFilterShop({'specific_price': [_row(20, '0', id_group='0')]})

        _make_adapter(shop)._export_specific_price_multi(_price_list([]), updating=False)

        self.assertFalse(shop.deleted)
        self.assertFalse([name for name, __ in shop.requests if name == 'specific_price'])

    def test_force_sync_without_rules_leaves_unmapped_all_groups_rows(self):
        # "All Groups" is not mapped, so its rows were made in the back office: a force sync does not touch them.
        shop = EmptyFilterShop({'specific_price': [_row(20, '0', id_group='0'), *_foreign_rows(id_group='0')]})

        _make_adapter(shop)._export_specific_price_multi(_price_list([], force_sync=True), updating=True)

        self.assertFalse(shop.deleted)
        self.assertFalse([name for name, __ in shop.requests if name == 'specific_price'])

    def test_force_sync_without_rules_clears_mapped_all_groups_rows(self):
        # "All Groups" is mapped: the rows of its deleted rules are removed, PrestaShop's own rows stay.
        # A plain shop on purpose: the group must be asked for as "[0]", not as an empty filter.
        shop = FakeShop({'specific_price': [_row(20, '0', id_group='0'), *_foreign_rows(id_group='0')]})
        adapter = _make_adapter(shop, mapped_group_codes=('0', '3'))

        adapter._export_specific_price_multi(_price_list([], force_sync=True), updating=True)

        self.assertEqual(shop.deleted, [20])
        self.assertIn(('specific_price', '[0]'), [(name, f.get('id_group')) for name, f in shop.requests])

    def test_force_sync_of_simple_product_keeps_the_exported_template_price(self):
        # The only variant of a simple product has combination 0, like the template, and here no rules of its own
        shop = FakeShop({'specific_price': [_row(20, '0', id_group='0')]})
        template = _price_list([_rule('EUR', id_group='0')], force_sync=True)
        variant = _price_list([], force_sync=True, model='product.product', code='55-0')

        _make_adapter(shop, mapped_group_codes=('0',)).export_pricelists((template, [variant]), updating=True)

        self.assertEqual(len(shop.created), 1)
        self.assertEqual(shop.deleted, [20], 'The second pass must not delete the rows of the first one')

    def test_force_sync_of_simple_product_clears_all_groups_when_only_another_group_has_a_rule(self):
        shop = FakeShop({'specific_price': [_row(20, '0', id_group='0'), _row(30, '0', id_group='3')]})
        template = _price_list([_rule('EUR', id_group='3')], force_sync=True)
        variant = _price_list([], force_sync=True, model='product.product', code='55-0')

        _make_adapter(shop, mapped_group_codes=('0', '3')).export_pricelists((template, [variant]), updating=True)

        self.assertEqual(len(shop.created), 1)
        self.assertEqual(sorted(shop.deleted), [20, 30], 'The row of the deleted "All Groups" rule must not stay')
