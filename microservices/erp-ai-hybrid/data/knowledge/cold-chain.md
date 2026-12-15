# Cold-Chain Monitoring Policy

Applies to temperature-controlled stock monitored by a probe sensor reporting on the
`temp_c` stream. Unlike a stock discrepancy, a cold-chain decision is not about the
size of a single reading — it is about **cumulative exposure over time**. A brief
excursion during a door opening is normal; the same temperature sustained is not.

## Storage bands

| Class | Target range | Excursion threshold |
|---|---|---|
| Chilled | 2 °C to 8 °C | above 8 °C |
| Frozen | −18 °C or below | above −15 °C |
| Ambient controlled | 15 °C to 25 °C | above 30 °C |

## Cumulative exposure

An excursion is scored by how long it lasts, not by its peak alone.

- **Under 15 minutes above the threshold** — normal operation. Door openings,
  replenishment, and defrost cycles all produce short excursions. Take no action.
- **15 to 60 minutes** — record the excursion against the affected stock and continue.
  The stock remains sellable; the record matters if a later excursion compounds it.
- **Over 60 minutes, or any reading above 15 °C for chilled stock** — place the affected
  stock on **quality hold**. It must not ship until a quality check clears it.

Exposure accumulates across a rolling 24-hour window. Three separate 30-minute
excursions in one day are treated as a single 90-minute exposure, not as three
acceptable ones.

## Stock already allocated to an order

If stock placed on quality hold is already reserved against an open order, the order
line must be held rather than cancelled. Reservations are released only after a
replacement is allocated, so the customer's position in the queue is not lost.

## Sensor trust

The same rule as for weight sensors applies: a probe reporting `uncalibrated` or `fault`
must not trigger a hold. Escalate the sensor fault instead. A hold placed on a bad
reading strands sellable stock, and repeated false holds are the fastest way to have
the whole monitoring system ignored.
