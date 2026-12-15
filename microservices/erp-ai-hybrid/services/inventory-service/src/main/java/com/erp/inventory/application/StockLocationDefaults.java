package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;

/**
 * Where stock lands when a caller does not say.
 *
 * <p>The unchanged {@code /stock} contract carries a sku and a quantity and nothing
 * about topology, so {@code ERP_DEPTH=full} needs a default plant, storage location and
 * bin to resolve against. Making it explicit configuration rather than a constant keeps
 * the physical rig honest: the shelf a device reports for is a real bin code, and the
 * simulator must use the same one.
 */
public record StockLocationDefaults(Plant plant, StorageLocation storageLocation,
                                    StorageBin bin, UnitOfMeasure uom) {

    public StockLocationDefaults {
        if (plant == null) throw new IllegalArgumentException("default plant required");
        if (storageLocation == null) throw new IllegalArgumentException("default storage location required");
        if (bin == null) throw new IllegalArgumentException("default bin required");
        if (uom == null) throw new IllegalArgumentException("default unit of measure required");
    }

    public static StockLocationDefaults of(String plant, String storageLocation, String bin, String uom) {
        Plant p = new Plant(plant);
        StorageLocation sloc = new StorageLocation(p, storageLocation);
        return new StockLocationDefaults(p, sloc, new StorageBin(sloc, bin), new UnitOfMeasure(uom));
    }

    /** The unbatched, unrestricted segment a bare sku resolves to. */
    public StockSegmentKey defaultSegment(Sku sku) {
        return StockSegmentKey.of(sku, bin, StockType.UNRESTRICTED);
    }

    public Quantity quantity(int units) {
        return new Quantity(java.math.BigDecimal.valueOf(units), uom);
    }
}
