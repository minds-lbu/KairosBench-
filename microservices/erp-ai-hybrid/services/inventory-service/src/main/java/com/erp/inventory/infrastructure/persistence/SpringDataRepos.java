package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.PhysicalInventoryStatus;
import com.erp.inventory.domain.model.ReservationStatus;
import com.erp.inventory.domain.model.StockType;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

// Top-level (package-private) Spring Data repositories behind the port adapters.

interface StockJpaRepo extends JpaRepository<JpaStockItem, Long> {
    Optional<JpaStockItem> findBySku(String sku);
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    Optional<JpaStockItem> findWithLockBySku(String sku);
}

interface ReservationJpaRepo extends JpaRepository<JpaReservation, Long> {
    List<JpaReservation> findByStatusAndExpiresAtBefore(ReservationStatus status, Instant cutoff);

    /** Units currently sitting in one reservation state. Backs the leak gauges. */
    @Query("select coalesce(sum(r.quantity), 0) from JpaReservation r where r.status = :status")
    long sumQuantityByStatus(@Param("status") ReservationStatus status);
}

interface MovementJpaRepo extends JpaRepository<JpaStockMovement, Long> {
    List<JpaStockMovement> findBySkuOrderByAtDesc(String sku);
}

interface StockSegmentJpaRepo extends JpaRepository<JpaStockSegment, Long> {

    String BY_KEY = """
            select s from JpaStockSegment s
             where s.sku = :sku and s.plant = :plant and s.storageLocation = :sloc
               and s.bin = :bin and s.batch = :batch and s.stockType = :stockType
            """;

    @Query(BY_KEY)
    Optional<JpaStockSegment> findByKey(@Param("sku") String sku, @Param("plant") String plant,
                                        @Param("sloc") String sloc, @Param("bin") String bin,
                                        @Param("batch") String batch, @Param("stockType") StockType stockType);

    /** Pessimistic row lock — concurrent postings against one segment must serialise. */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query(BY_KEY)
    Optional<JpaStockSegment> lockByKey(@Param("sku") String sku, @Param("plant") String plant,
                                        @Param("sloc") String sloc, @Param("bin") String bin,
                                        @Param("batch") String batch, @Param("stockType") StockType stockType);

    List<JpaStockSegment> findByBatch(String batch);

    List<JpaStockSegment> findBySkuAndPlant(String sku, String plant);
}

interface MaterialDocumentJpaRepo extends JpaRepository<JpaMaterialDocument, Long> {
    Optional<JpaMaterialDocument> findByNumber(String number);
}

interface BatchJpaRepo extends JpaRepository<JpaBatch, Long> {
    Optional<JpaBatch> findByNumber(String number);
    List<JpaBatch> findBySku(String sku);
}

interface PhysicalInventoryJpaRepo extends JpaRepository<JpaPhysicalInventory, Long> {
    Optional<JpaPhysicalInventory> findByNumber(String number);

    @Query("""
            select d from JpaPhysicalInventory d
             where d.sku = :sku and d.plant = :plant and d.storageLocation = :sloc
               and d.bin = :bin and d.batch = :batch and d.stockType = :stockType
               and d.status = :status
            """)
    List<JpaPhysicalInventory> findBySegmentAndStatus(@Param("sku") String sku, @Param("plant") String plant,
                                                      @Param("sloc") String sloc, @Param("bin") String bin,
                                                      @Param("batch") String batch,
                                                      @Param("stockType") StockType stockType,
                                                      @Param("status") PhysicalInventoryStatus status);
}

interface DocumentNumberJpaRepo extends JpaRepository<JpaDocumentNumber, Long> {}

interface SegmentAllocationJpaRepo extends JpaRepository<JpaSegmentAllocation, Long> {
    List<JpaSegmentAllocation> findByReservationIdOrderByIdAsc(long reservationId);
    void deleteByReservationId(long reservationId);
}
