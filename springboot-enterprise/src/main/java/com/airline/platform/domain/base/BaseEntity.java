package com.airline.platform.domain.base;

import jakarta.persistence.Column;
import jakarta.persistence.EntityListeners;
import jakarta.persistence.MappedSuperclass;
import lombok.Getter;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.annotation.LastModifiedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.Instant;

@Getter
@MappedSuperclass // 表示这个类不是实体表，只是提供通用字段给子类继承。
@EntityListeners(AuditingEntityListener.class) // 监听器，自动填充 createdAt 和 updatedAt 字段。
public abstract class BaseEntity {

    @CreatedDate
    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;

    @LastModifiedDate // 注解，表示这个字段在实体更新时会自动更新为当前时间。
    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;
}
