# See LICENSE file for full copyright and licensing details.

from odoo import models, _

from odoo.addons.integration.exceptions import ErrorStore as es


class IntegrationProductPricelistExternal(models.Model):
    _inherit = 'integration.product.pricelist.external'

    def import_special_prices_external(self, pricelist_id=None):
        integration = self.integration_id
        if not integration.is_integration_prestashop:
            raise es.UserError(_('This function is not implemented.'))

        mappings = integration._prestashop_multicurrency_mappings()
        integration._prestashop_ensure_currencies(mappings.filtered(lambda rec: rec.external_pricelist_id == self))

        adapter = integration.adapter
        external_codes_read = self.env['integration.product.template.external'].search_read(
            domain=[('integration_id', '=', integration.id)],
            fields=['code'],
        )
        external_codes = {x['code'] for x in external_codes_read}

        if pricelist_id:
            pricelist = self.env['product.pricelist'].browse(pricelist_id)
        else:
            pricelist = self.mapping_model.to_odoo(integration, self.code)

        params = dict(
            id_group=self.code,
            currency_code=pricelist.currency_id.name,
        )
        external_data = adapter.get_special_prices(external_codes, **params)
        if not external_data:
            return _('Special prices for External Group "%s" not found.') % self.name

        pricelist = pricelist.with_context(
            company_id=integration.company_id.id,
            default_integration_id=integration.id,
        )

        result = list()
        for (template_id, variant_id), item_list in external_data.items():
            job_kwargs = pricelist._job_kwargs_create_pricelist_items(
                integration,
                f'{template_id}-{variant_id}',
            )
            context = {
                'company_id': integration.company_id.id,
                'job_integration_id': integration.id,
                'job_integration_job_type': 'pricelist',
            }
            job = pricelist\
                .with_context(**context) \
                .with_delay(**job_kwargs) \
                ._create_integration_items(
                    integration,
                    (template_id, variant_id),
                    item_list,
                )

            result.append(job)

        return result

    def import_special_prices_external_product(self, external_product_id, **kw):  # Just for Debug
        integration = self.integration_id
        if not integration.is_integration_prestashop:
            raise es.UserError(_('This function is not implemented.'))

        adapter = integration.adapter

        params = dict(id_group=self.code, id_product=external_product_id)
        params.update(kw)

        external_data = adapter.get_special_prices([], **params)
        if not external_data:
            return _('Special prices for External Group "%s" not found.') % self.name

        pricelist = self.mapping_model.to_odoo(integration, self.code)

        result = list()
        for (template_id, variant_id), item_list in external_data.items():
            items = pricelist._create_integration_items(
                integration,
                (template_id, variant_id),
                item_list,
            )

            result.append(
                (f'{template_id}-{variant_id}', items.ids)
            )

        return result

    def _job_kwargs_import_special_prices(self, pricelist_id):
        complex_id = f'{self.integration_id.id}-{self.id}-{pricelist_id.id}'
        complex_name = f'{self.name} → {pricelist_id.name}'
        return {
            'identity_key': f'import_special_prices-{complex_id}',
            'description': f'{self.integration_id.name}: Import Specific prices "{complex_name}"',
        }
