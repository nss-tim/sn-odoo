# See LICENSE file for full copyright and licensing details.

from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from .patch.prestashop_api_patch import PrestashopClientPatchTest
from .test_integration_prestashop import TestIntegrationPrestashopCommon


class FakeModel:

    def __init__(self, requests, name):
        self._requests = requests
        self._name = name

    def read_by_id(self, item_id):
        self._requests.append(self._name)
        return {}


@tagged('post_install', '-at_install', 'test_prestashop_import_missing_customer')
class TestPrestashopImportMissingCustomer(TestIntegrationPrestashopCommon):

    def test_missing_customer_gives_the_not_found_error(self):
        requests = []
        model = patch.object(PrestashopClientPatchTest, 'model', lambda client, name: FakeModel(requests, name))

        with model, self.assertRaisesRegex(UserError, 'Customer with ID "999" not found'):
            self.integration.import_single_customer('999')

        self.assertEqual(requests, ['customer'])
