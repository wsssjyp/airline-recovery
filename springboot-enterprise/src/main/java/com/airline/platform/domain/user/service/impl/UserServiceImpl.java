package com.airline.platform.domain.user.service.impl;

import com.airline.platform.common.exception.ResourceNotFoundException;
import com.airline.platform.domain.user.dto.UserCreateRequest;
import com.airline.platform.domain.user.dto.UserResponse;
import com.airline.platform.domain.user.dto.UserUpdateRequest;
import com.airline.platform.domain.user.entity.AppUser;
import com.airline.platform.domain.user.repository.AppUserRepository;
import com.airline.platform.domain.user.service.UserService;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.UUID;

@Service
@RequiredArgsConstructor
@Transactional
public class UserServiceImpl implements UserService {

    private final AppUserRepository repository;

    @Override
    public UserResponse create(UserCreateRequest request) {
        if (repository.existsByEmail(request.email())) {
            throw new IllegalArgumentException("Email already exists");
        }

        AppUser entity = AppUser.builder()
                .email(request.email())
                .displayName(request.displayName())
                .status(request.status())
                .build();

        AppUser saved = repository.save(entity);
        return toResponse(saved);
    }

    @Override
    @Transactional(readOnly = true)
    public UserResponse getById(UUID id) {
        AppUser user = repository.findById(id)
                .orElseThrow(() -> new ResourceNotFoundException("User not found: " + id));
        return toResponse(user);
    }

    @Override
    @Transactional(readOnly = true)
    public Page<UserResponse> list(Pageable pageable) {
        return repository.findAll(pageable).map(this::toResponse);
    }

    @Override
    public UserResponse update(UUID id, UserUpdateRequest request) {
        AppUser user = repository.findById(id)
                .orElseThrow(() -> new ResourceNotFoundException("User not found: " + id));

        user.setDisplayName(request.displayName());
        user.setStatus(request.status());

        return toResponse(repository.save(user));
    }

    @Override
    public void delete(UUID id) {
        if (!repository.existsById(id)) {
            throw new ResourceNotFoundException("User not found: " + id);
        }
        repository.deleteById(id);
    }

    private UserResponse toResponse(AppUser user) {
        return new UserResponse(
                user.getId(),
                user.getEmail(),
                user.getDisplayName(),
                user.getStatus(),
                user.getCreatedAt(),
                user.getUpdatedAt()
        );
    }
}
