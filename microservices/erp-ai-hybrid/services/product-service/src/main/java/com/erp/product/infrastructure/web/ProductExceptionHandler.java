package com.erp.product.infrastructure.web;

import com.erp.product.application.ProductNotFound;
import com.erp.product.domain.model.ProductInactive;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/** Maps domain/application exceptions to HTTP status (inactive → 409, missing → 404). */
@RestControllerAdvice
public class ProductExceptionHandler {

    @ExceptionHandler(ProductInactive.class)
    ProblemDetail onInactive(ProductInactive e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.CONFLICT, e.getMessage());
    }

    @ExceptionHandler(ProductNotFound.class)
    ProblemDetail onNotFound(ProductNotFound e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.NOT_FOUND, e.getMessage());
    }
}
