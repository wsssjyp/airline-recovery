package com.airline.platform.domain.flight.entity;

public enum FlightStatus {
    SCHEDULED,      // 已排班
    ON_TIME,        // 准时
    DELAYED,        // 延误
    CANCELLED,      // 取消
    DEPARTED,       // 已起飞
    LANDED          // 已降落
}
