package com.airline.platform.common.exception;

import java.time.Instant;
import java.util.List;

public record ErrorResponse(
        String code,
        String message,
        List<ErrorDetail> errors,
        Instant timestamp
) {
    public static ErrorResponse of(String code, String message, List<ErrorDetail> errors) {
        return new ErrorResponse(code, message, errors, Instant.now());
    }
}
