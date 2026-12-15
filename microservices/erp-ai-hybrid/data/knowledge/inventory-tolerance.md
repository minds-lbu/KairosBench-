# Inventory Sensor Tolerance and Discrepancy Policy

Applies to shelves monitored by a weight sensor with an RFID movement gate. The RFID
gate is the authoritative record of stock movement; the shelf weight is an independent
but noisy estimate of what is physically present. A discrepancy is the difference
between the two.

## Why the two figures disagree

The weight-derived count is never exactly a whole number. Four things move it:

- **Load-cell drift.** Temperature changes shift the reading by a few grams over
  minutes. Typical drift is under half a unit of stock.
- **Unit-mass variance.** Items are not identical. Packaging tolerance means the
  per-item mass varies by a small percentage, and the error grows with the count.
- **Picks in flight.** Stock that has been lifted off the shelf but not yet passed over
  the gate has physically left while the ledger still counts it. The books are briefly
  and correctly stale.
- **Shrinkage.** Stock that left without ever being scanned. This is the only cause
  that does not resolve itself.

Only the last one is a real inventory error. The first three resolve on their own.

## Tolerance band

A divergence of **0.75 units or less** is within normal sensor tolerance. Do not adjust
the book figure. Recording an adjustment for sensor noise creates churn in the stock
ledger and destroys the audit trail's usefulness.

## The gate-scan window

A pick reaches the RFID gate within **10 seconds** of leaving the shelf. A divergence
that has been open for **less than 10 seconds is inside the gate-scan window** and is
most likely a pick in flight, not shrinkage.

**Do not adjust stock for a divergence inside the gate-scan window.** Wait for it to
clear. Adjusting inside the window double-counts the movement: the correction lands, the
gate scan follows, and the book figure ends up wrong by the picked quantity.

A divergence that is still open well beyond the window — and that shows a stable, flat
run of recent readings rather than a single step — is not a pick. Treat it as a genuine
inventory error.

## Resolving a genuine discrepancy

Once a divergence is outside tolerance and has persisted beyond the gate-scan window:

| Size of divergence | Correct action |
|---|---|
| 0.75 units or less | **IGNORE** — sensor tolerance |
| Above 0.75, below 3 units | **ADJUST** — correct the book figure to the observed count |
| 3 units or more | **FLAG_FOR_COUNT** — too large to correct from a sensor alone |

A divergence of three units or more must never be silently adjusted. At that size the
cause is more likely a mis-shipment, a mislabelled SKU, or a mechanical fault with the
shelf than a counting error, and a book adjustment would hide it. Raise a physical cycle
count and let a person resolve it.

## Readings that must not be acted on

A sensor node reports the quality of its own readings. A node that reports
`uncalibrated` has lost its tare reference and its absolute count is meaningless; a node
reporting `fault` is not measuring at all. **Never adjust stock from a reading that is
not marked `ok`.** Acting on a reading known to be wrong is worse than not acting: it
converts a sensor problem into a data problem.

## Summary of the decision

1. Reading not `ok` → take no action.
2. Divergence within 0.75 units → **IGNORE**.
3. Divergence open for less than 10 seconds → **IGNORE**, it is probably a pick in flight.
4. Divergence of 3 units or more → **FLAG_FOR_COUNT**.
5. Otherwise → **ADJUST** to the observed count.
