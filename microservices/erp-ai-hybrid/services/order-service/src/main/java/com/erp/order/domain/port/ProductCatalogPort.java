package com.erp.order.domain.port;

import com.erp.order.domain.model.LineQuote;

/**
 * Outbound port to the product bounded context (ACL). Returns a priced
 * {@link LineQuote} for a sku/quantity — the adapter applies the catalog's
 * volume-discount + tax rules and translates the response into the value object.
 */
public interface ProductCatalogPort {
    LineQuote quote(String sku, int quantity);
}
