package com.erp.iot.application;

import com.erp.iot.domain.model.Calibration;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.Divergence;
import com.erp.iot.domain.model.ObservationWindow;
import com.erp.iot.domain.model.Reading;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.model.TelemetryEnvelope;
import com.erp.iot.domain.port.DiscrepancyPublisher;
import com.erp.iot.domain.port.StockBelief;

import java.time.Clock;
import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Stage 2 — turn a weight reading plus the ERP's belief into an open discrepancy.
 *
 * The detection floor is not the decision threshold. Below the floor a divergence is
 * indistinguishable from sensor noise and no decision is raised at all; above it, the
 * resolver decides. Keeping the two separate matters: if the floor equalled the C0
 * rule's tolerance, every raised discrepancy would already be out of tolerance and C0
 * would degenerate into "always adjust", which is not a policy anyone would deploy and
 * would make the comparison a straw man.
 */
public class DetectDiscrepancy {

    private final StockBelief belief;
    private final Calibration calibration;
    private final DiscrepancyPublisher publisher;
    private final double detectionFloorUnits;
    private final int historySize;
    private final Clock clock;
    private final Map<Sku, ObservationWindow> windows = new ConcurrentHashMap<>();

    public DetectDiscrepancy(StockBelief belief, Calibration calibration, DiscrepancyPublisher publisher,
                             double detectionFloorUnits, int historySize, Clock clock) {
        this.belief = belief;
        this.calibration = calibration;
        this.publisher = publisher;
        this.detectionFloorUnits = detectionFloorUnits;
        this.historySize = historySize;
        this.clock = clock;
    }

    public Optional<Discrepancy> detect(TelemetryEnvelope envelope) {
        Sku sku = envelope.sku();
        if (sku == null) return Optional.empty();

        Reading weight = envelope.reading("weight").orElse(null);
        // An uncalibrated or faulted node must not drive an ERP write. Acting on a
        // reading known to be wrong is worse than not acting.
        if (weight == null || !weight.quality().trustworthy()) return Optional.empty();

        Integer onHand = belief.onHand(sku).orElse(null);
        if (onHand == null) return Optional.empty();

        double observedUnits = calibration.unitsFrom(weight.value());
        ObservationWindow window = windows.computeIfAbsent(sku, s -> new ObservationWindow(historySize));
        window.observe(observedUnits);

        Divergence divergence = new Divergence(sku, onHand, observedUnits);
        if (divergence.withinTolerance(detectionFloorUnits)) {
            window.markClear();
            return Optional.empty();
        }

        Instant now = clock.instant();
        window.markOpen(now);
        Discrepancy discrepancy = Discrepancy.of(sku, envelope.deviceId(), divergence, envelope.seq(),
                now, window.recent(), window.persistedMillis(now));
        publisher.publish(discrepancy);
        return Optional.of(discrepancy);
    }
}
