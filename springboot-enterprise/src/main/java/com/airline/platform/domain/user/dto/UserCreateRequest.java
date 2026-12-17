package com.airline.platform.domain.user.dto;

import com.airline.platform.domain.user.entity.UserStatus;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record UserCreateRequest(
        @NotBlank @Email @Size(max = 128) String email,
        @NotBlank @Size(max = 64) String displayName,
        @NotNull UserStatus status
) {
}
