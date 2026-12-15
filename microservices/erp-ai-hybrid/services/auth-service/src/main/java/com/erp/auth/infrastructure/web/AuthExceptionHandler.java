package com.erp.auth.infrastructure.web;

import com.erp.auth.domain.model.AuthExceptions.BadCredentials;
import com.erp.auth.domain.model.AuthExceptions.UsernameTaken;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/** Maps auth exceptions to HTTP status (bad credentials → 401, taken → 409). */
@RestControllerAdvice
public class AuthExceptionHandler {

    @ExceptionHandler(BadCredentials.class)
    ProblemDetail onBadCredentials(BadCredentials e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.UNAUTHORIZED, e.getMessage());
    }

    @ExceptionHandler(UsernameTaken.class)
    ProblemDetail onUsernameTaken(UsernameTaken e) {
        return ProblemDetail.forStatusAndDetail(HttpStatus.CONFLICT, e.getMessage());
    }
}
