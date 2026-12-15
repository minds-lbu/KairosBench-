package com.erp.product.domain.model;

/**
 * Product aggregate root — a catalog entry identified by its sku. It owns the
 * pricing behaviour: {@link #quote} decomposes a line price (volume discount →
 * subtotal → tax → total), so pricing math lives with the catalog rather than
 * being duplicated by every caller. An inactive product cannot be quoted.
 */
public class Product {

    private final String sku;
    private String name;
    private String description;
    private String category;
    private Money price;
    private Rate taxRate;
    private boolean active;

    private Product(String sku, String name, String description, String category,
                    Money price, Rate taxRate, boolean active) {
        if (sku == null || sku.isBlank()) throw new IllegalArgumentException("sku required");
        this.sku = sku;
        this.name = name;
        this.description = description;
        this.category = category;
        this.price = price;
        this.taxRate = taxRate;
        this.active = active;
    }

    public static Product create(String sku, String name, String description, String category,
                                 Money price, Rate taxRate, boolean active) {
        return new Product(sku, name == null ? sku : name, description,
                category == null ? "general" : category,
                price == null ? Money.ZERO : price,
                taxRate == null ? Rate.of("0.08") : taxRate, active);
    }

    public static Product rehydrate(String sku, String name, String description, String category,
                                    Money price, Rate taxRate, boolean active) {
        return new Product(sku, name, description, category, price, taxRate, active);
    }

    /** Decompose a line price for {@code quantity} units. Throws if inactive. */
    public LineQuote quote(int quantity) {
        if (!active) throw new ProductInactive(sku);
        if (quantity <= 0) throw new IllegalArgumentException("quantity must be > 0");
        Rate discount = VolumeDiscount.rateFor(quantity);
        Money gross = price.times(quantity);
        Money lineSubtotal = gross.times(discount.complement());
        Money taxAmount = lineSubtotal.times(taxRate);
        Money lineTotal = lineSubtotal.plus(taxAmount);
        return new LineQuote(sku, quantity, price, discount, lineSubtotal, taxRate, taxAmount, lineTotal);
    }

    public void update(String name, String description, String category, Money price, Rate taxRate, Boolean active) {
        if (name != null) this.name = name;
        if (description != null) this.description = description;
        if (category != null) this.category = category;
        if (price != null) this.price = price;
        if (taxRate != null) this.taxRate = taxRate;
        if (active != null) this.active = active;
    }

    public String sku() { return sku; }
    public String name() { return name; }
    public String description() { return description; }
    public String category() { return category; }
    public Money price() { return price; }
    public Rate taxRate() { return taxRate; }
    public boolean active() { return active; }
}
