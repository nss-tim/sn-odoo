# See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models, _

from odoo.addons.integration.exceptions import ErrorStore as es


class IntegrationProductPricelistMapping(models.Model):
    _inherit = 'integration.product.pricelist.mapping'

    currency_id = fields.Many2one(
        related='pricelist_id.currency_id',
        string='Currency',
    )

    @api.constrains('pricelist_id', 'external_pricelist_id')
    def _check_prestashop_group_currencies(self):
        """A customer group takes one pricelist per currency: PrestaShop keys a special price on group and currency."""
        for mapping in self.filtered(lambda rec: rec.pricelist_id and rec.integration_id.is_integration_prestashop):
            clash = self.search([
                ('integration_id', '=', mapping.integration_id.id),
                ('external_pricelist_id', '=', mapping.external_pricelist_id.id),
                ('pricelist_id.currency_id', '=', mapping.currency_id.id),
                ('id', '!=', mapping.id),
            ], limit=1)
            if clash:
                es.raise_error(err_code='E601', err_msg=_(
                    'Customer group "%(group)s" already has pricelist "%(other)s" in %(currency)s. PrestaShop keeps '
                    'one special price per customer group and currency, so map one pricelist per currency to a group.'
                ) % {
                    'group': mapping.external_pricelist_id.name,
                    'other': clash.pricelist_id.name,
                    'currency': mapping.currency_id.name,
                }, support_contact=False)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._check_prestashop_currencies()
        return records

    def write(self, vals):
        result = super().write(vals)
        if {'pricelist_id', 'external_pricelist_id'} & set(vals):
            self._check_prestashop_currencies()

        return result

    def _check_prestashop_currencies(self):
        """A group with several pricelists gets special prices per currency, so each must be active in PrestaShop."""
        groups = self.filtered('pricelist_id').external_pricelist_id

        for integration in groups.integration_id.filtered('is_integration_prestashop'):
            mappings = integration._prestashop_multicurrency_mappings()
            mappings = mappings.filtered(lambda rec: rec.external_pricelist_id in groups)
            integration._prestashop_ensure_currencies(mappings)

    def import_special_prices_mapping(self):
        self.ensure_one()
        if not self.integration_id.is_integration_prestashop:
            raise es.UserError(_('This function is not available for this integration.'))

        external = self.external_pricelist_id
        job_kwargs = external._job_kwargs_import_special_prices(self.pricelist_id)

        context = {
            'company_id': self.integration_id.company_id.id,
            'job_integration_id': self.integration_id.id,
            'job_integration_job_type': 'pricelist',
        }
        # A group can have a pricelist per currency, so the line names its pricelist instead of the group.
        external.with_context(**context) \
            .with_delay(**job_kwargs).import_special_prices_external(self.pricelist_id.id)

        return self.display_integration_notification(
            _('%s: Queue Job "Import Special Prices" is created') % external.name,
            title=_('%s: Synchronize') % external.name,
        )
