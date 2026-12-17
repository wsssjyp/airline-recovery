package com.airline.platform.domain.flight.entity;

import com.airline.platform.domain.base.BaseEntity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor    
@AllArgsConstructor      
@Entity
@Table(name = "flight")
public class Flight extends BaseEntity {
    
    @Id
    @Column(nullable = false, length = 128)
    private String flightNumber;
    
    @Column(nullable = false, length = 5)
    private String aircraftType;
    
    @Column(nullable = false, length = 3)
    private String flightType;
    
    @Column(nullable = false, length = 4)
    private String scheduledDepartureCode4;
    
    @Column(nullable = false, length = 3)
    private String scheduledDepartureCode3;
    
    @Column(length = 4)
    private String actualDepartureCode4;
    
    @Column(nullable = false, length = 4)
    private String scheduledArrivalCode4;
    
    @Column(length = 4)
    private String actualArrivalCode4;
    
    @Column(nullable = false, length = 64)
    private String origin;
    
    @Column(nullable = false, length = 64)
    private String destination;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 32)
    private FlightStatus status;
    
    // 额外字段：流量预测相关
    @Column(length = 32)
    private String flowForecastId;
    
    // 额外字段：态势推演相关
    @Column(length = 32)
    private String simulationId;
    
    // 额外字段：恢复方案相关
    @Column(length = 32)
    private String recoveryPlanId;
    
    // 额外字段：延误分钟数
    @Column
    private Integer delayMinutes;
}

