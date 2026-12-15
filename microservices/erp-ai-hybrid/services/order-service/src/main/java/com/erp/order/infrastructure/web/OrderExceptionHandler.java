package com.erp.order.infrastructure.web;

import com.erp.order.application.OrderNotFound;
import com.erp.order.domain.model.CustomerNotActive;
import com.erp.order.domain.model.IllegalOrderTransition;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/**
 * Maps domain/application exceptions to HTTP status at the web edge, so the
 * domain layer stays free of HTTP concerns. (ACL adapters already translate
 * downstream failures into ResponseStatusException, which Spring handles.)
 */
@RestControllerAdvice
public class OrderExceptionHandler {

    @ExceptionHandler({CustomerNotActive.class, IllegalOrderTransition.class})
    ProblemDetail onConflict(RuntimeException e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.CONFLICT, e.getMessage());
    }

    @ExceptionHandler(OrderNotFound.class)
    ProblemDetail onNotFound(OrderNotFound e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.NOT_FOUND, e.getMessage());
    }
}
