package com.erp.customer.infrastructure.web;

import com.erp.customer.application.CustomerNotFound;
import com.erp.customer.domain.model.CustomerSuspended;
import com.erp.customer.domain.model.InsufficientCredit;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/**
 * Maps domain/application exceptions to HTTP status, preserving the original
 * semantics: suspended → 409, insufficient credit → 402, not found → 404.
 */
@RestControllerAdvice
public class CustomerExceptionHandler {

    @ExceptionHandler(CustomerSuspended.class)
    ProblemDetail onSuspended(CustomerSuspended e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.CONFLICT, e.getMessage());
    }

    @ExceptionHandler(InsufficientCredit.class)
    ProblemDetail onInsufficientCredit(InsufficientCredit e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.PAYMENT_REQUIRED, e.getMessage());
    }

    @ExceptionHandler(CustomerNotFound.class)
    ProblemDetail onNotFound(CustomerNotFound e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.NOT_FOUND, e.getMessage());
    }
}
