# See LICENSE file for full copyright and licensing details.

from unittest.mock import MagicMock

from odoo.tests import tagged, TransactionCase

from ..prestashop.base_model import BaseModel


@tagged('post_install', '-at_install', 'test_integration_prestashop')
class TestPrestashopShopSpecificFilter(TransactionCase):
    """PrestaShop reads a filter value only inside brackets; other separators are one value."""

    def test_shop_filter_is_sent_as_a_bracketed_list_of_ids(self):
        client = MagicMock()
        client.get.return_value = {'stock_availables': ''}
        client.search.return_value = []
        model = BaseModel(client, shop_ids=['1', '3'])
        model._name = 'stock_available'

        model.search(shop_specific=True)
        model.search_read(shop_specific=True)

        self.assertEqual(client.search.call_args.kwargs['options']['filter[id_shop]'], '[1|3]')
        self.assertEqual(client.get.call_args.kwargs['options']['filter[id_shop]'], '[1|3]')


@tagged('post_install', '-at_install', 'test_integration_prestashop')
class TestPrestashopSearchReadByBlocks(TransactionCase):
    """The shop context and the filters must reach every page of a block read."""

    def test_every_page_keeps_the_shop_context_and_the_filters(self):
        client = MagicMock()
        client.get.side_effect = [
            {'stock_availables': {'stock_available': [{'id': '1'}]}},
            {'stock_availables': {'stock_available': []}},
        ]
        model = BaseModel(client, data_block_size=1)
        model._name = 'stock_available'

        model.search_read_by_blocks(filters={'id_product': '[5]'}, fields=['id'], id_shop='1')

        first_page, second_page = client.get.call_args_list
        self.assertEqual(first_page.kwargs['options']['id_shop'], '1')
        self.assertEqual(second_page.kwargs['options']['id_shop'], '1')
        self.assertEqual(second_page.kwargs['options']['filter[id_product]'], '[5]')
