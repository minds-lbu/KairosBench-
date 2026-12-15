package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.BatchNumber;
import com.erp.inventory.domain.model.TemperatureReading;

import java.time.Instant;
import java.util.List;

/**
 * Outbound port for a batch's probe history.
 *
 * <p>The readings originate in the IoT tier, but the judgement they feed — is this
 * batch still saleable? — is inventory's. The port is the anti-corruption boundary
 * between the two, and it is why the cold-chain rule unit-tests with no probe,
 * no broker and no database.
 */
public interface TemperatureHistory {
    List<TemperatureReading> forBatch(BatchNumber batch, Instant since);
}
