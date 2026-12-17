# See LICENSE file for full copyright and licensing details.

from odoo.tests import tagged

from .test_integration_prestashop import TestIntegrationPrestashopCommon


@tagged('post_install', '-at_install', 'test_prestashop_category_root_flag')
class TestPrestashopCategoryRootFlag(TestIntegrationPrestashopCommon):

    def test_only_the_root_category_is_flagged_root(self):
        # The common setup imports categories 2 (root), 6 and 8 from the test store.
        categories = self.env['integration.ecommerce.product.category.external'].search([
            ('integration_id', '=', self.integration.id),
        ])

        self.assertEqual(sorted(categories.mapped('code')), ['2', '6', '8'])
        self.assertEqual(categories.filtered('is_root_category').mapped('code'), ['2'])
