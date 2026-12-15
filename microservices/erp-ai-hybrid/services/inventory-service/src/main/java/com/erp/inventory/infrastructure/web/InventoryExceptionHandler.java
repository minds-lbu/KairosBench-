package com.erp.inventory.infrastructure.web;

import com.erp.inventory.application.BatchNotFound;
import com.erp.inventory.application.MaterialDocumentNotFound;
import com.erp.inventory.application.PhysicalInventoryNotFound;
import com.erp.inventory.application.ReservationNotFound;
import com.erp.inventory.application.StockNotFound;
import com.erp.inventory.application.StockSegmentNotFound;
import com.erp.inventory.domain.model.IllegalBatchState;
import com.erp.inventory.domain.model.IllegalCountState;
import com.erp.inventory.domain.model.IllegalReservationState;
import com.erp.inventory.domain.model.InsufficientStock;
import com.erp.inventory.domain.model.InvalidMaterialDocument;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/** Maps domain/application exceptions to HTTP status at the web edge. */
@RestControllerAdvice
public class InventoryExceptionHandler {

    @ExceptionHandler({InsufficientStock.class, IllegalReservationState.class,
            IllegalBatchState.class, IllegalCountState.class})
    ProblemDetail onConflict(RuntimeException e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.CONFLICT, e.getMessage());
    }

    @ExceptionHandler({StockNotFound.class, ReservationNotFound.class, StockSegmentNotFound.class,
            BatchNotFound.class, MaterialDocumentNotFound.class, PhysicalInventoryNotFound.class})
    ProblemDetail onNotFound(RuntimeException e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.NOT_FOUND, e.getMessage());
    }

    /** A document that would break a posting invariant is a bad request, not a server fault. */
    @ExceptionHandler(InvalidMaterialDocument.class)
    ProblemDetail onInvalidDocument(InvalidMaterialDocument e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.UNPROCESSABLE_ENTITY, e.getMessage());
    }

    /**
     * The domain validates in its constructors and factories — an unknown movement type, a
     * negative quantity, a malformed SKU all surface as IllegalArgumentException. That is the
     * caller sending something the model refuses to represent, so it is a 400. Without this
     * the same condition escaped as a 500 and read as a server fault in the logs.
     */
    @ExceptionHandler(IllegalArgumentException.class)
    ProblemDetail onIllegalArgument(IllegalArgumentException e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.BAD_REQUEST, e.getMessage());
    }
}
