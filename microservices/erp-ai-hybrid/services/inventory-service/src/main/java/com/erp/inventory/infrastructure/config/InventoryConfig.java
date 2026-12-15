package com.erp.inventory.infrastructure.config;

import com.erp.inventory.application.*;
import com.erp.inventory.domain.model.Celsius;
import com.erp.inventory.domain.model.ColdChainPolicy;
import com.erp.inventory.domain.model.DegreeMinutes;
import com.erp.inventory.domain.model.SourceClass;
import com.erp.inventory.domain.port.*;
import com.erp.inventory.domain.service.ColdChainMonitor;
import com.erp.inventory.domain.service.FefoAllocator;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.time.Clock;
import java.time.Duration;

/** Composition root — wires the framework-light application services. */
@Configuration
public class InventoryConfig {

    private static final Logger log = LoggerFactory.getLogger(InventoryConfig.class);

    @Bean
    Clock clock() { return Clock.systemUTC(); }

    @Bean
    ErpDepth erpDepth(@Value("${inventory.erp-depth:thin}") String depth) {
        ErpDepth resolved = ErpDepth.from(depth);
        log.info("ERP_DEPTH={} — {}", resolved,
                resolved.isFull() ? "stock resolved to plant/bin/batch, changes posted as documents"
                        : "flat stock rows (pre-Phase-5 baselines remain comparable)");
        return resolved;
    }

    @Bean
    StockLocationDefaults stockLocationDefaults(
            @Value("${inventory.default-plant}") String plant,
            @Value("${inventory.default-storage-location}") String storageLocation,
            @Value("${inventory.default-bin}") String bin,
            @Value("${inventory.default-uom}") String uom) {
        return StockLocationDefaults.of(plant, storageLocation, bin, uom);
    }

    @Bean
    PostGoodsMovement postGoodsMovement(MaterialDocuments documents, StockSegments segments,
                                        DocumentNumbers numbers, Clock clock) {
        return new PostGoodsMovement(documents, segments, numbers, clock);
    }

    @Bean
    CountStock countStock(PhysicalInventoryDocuments counts, StockSegments segments,
                          PostGoodsMovement posting, DocumentNumbers numbers, Clock clock) {
        return new CountStock(counts, segments, posting, numbers, clock);
    }

    @Bean
    ReserveFromSegments reserveFromSegments(StockSegments segments, Batches batches) {
        return new ReserveFromSegments(segments, batches);
    }

    @Bean
    FefoAllocator fefoAllocator() { return new FefoAllocator(); }

    @Bean
    ColdChainMonitor coldChainMonitor(
            @Value("${inventory.cold-chain.upper-limit-celsius}") String upperLimit,
            @Value("${inventory.cold-chain.budget-degree-minutes}") String budget,
            @Value("${inventory.cold-chain.window-minutes}") long windowMinutes) {
        return new ColdChainMonitor(new ColdChainPolicy(Celsius.of(upperLimit),
                DegreeMinutes.of(budget), Duration.ofMinutes(windowMinutes)));
    }

    /**
     * The cold-chain arm. {@code C0} is the deterministic exposure budget; {@code C1}
     * reaches the same outcomes through llm-gateway. Configured rather than hardcoded, so
     * the paired comparison is an environment variable exactly like {@code IOT_REQUEST_CLASS}.
     */
    @Bean
    AssessColdChain assessColdChain(Batches batches, TemperatureHistory temperatures, StockSegments segments,
                                    PostGoodsMovement posting, ColdChainMonitor monitor, Clock clock,
                                    @Value("${inventory.cold-chain.request-class:C0}") String requestClass) {
        return new AssessColdChain(batches, temperatures, segments, posting, monitor,
                SourceClass.valueOf(requestClass.trim().toUpperCase()), clock);
    }

    @Bean
    FullDepthStock fullDepthStock(PostGoodsMovement posting, ReserveFromSegments reservations,
                                  SegmentAllocations allocations, StockSegments segments,
                                  StockLocationDefaults defaults, Clock clock) {
        return new FullDepthStock(posting, reservations, allocations, segments, defaults, clock);
    }

    @Bean
    InventoryService inventoryService(StockItems stock, Reservations reservations, Movements ledger,
                                      @Value("${inventory.reservation-ttl-seconds}") long ttlSeconds,
                                      ErpDepth depth, FullDepthStock deep) {
        return new InventoryService(stock, reservations, ledger, Duration.ofSeconds(ttlSeconds),
                depth.isFull() ? deep : null);
    }
}
