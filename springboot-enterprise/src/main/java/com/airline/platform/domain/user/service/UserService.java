package com.airline.platform.domain.user.service;

import com.airline.platform.domain.user.dto.UserCreateRequest;
import com.airline.platform.domain.user.dto.UserResponse;
import com.airline.platform.domain.user.dto.UserUpdateRequest;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;

import java.util.UUID;

public interface UserService {
    UserResponse create(UserCreateRequest request);

    UserResponse getById(UUID id);

    Page<UserResponse> list(Pageable pageable);

    UserResponse update(UUID id, UserUpdateRequest request);

    void delete(UUID id);
}
