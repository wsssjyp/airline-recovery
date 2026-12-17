package com.airline.platform.domain.flight.service;

import com.airline.platform.domain.flight.dto.FlightCreateRequest;
import com.airline.platform.domain.flight.dto.FlightResponse;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;

import java.time.LocalDateTime;
import java.util.List;

public interface FlightService {
    
    // 基础CRUD
    FlightResponse create(FlightCreateRequest request);
    
    FlightResponse getById(String flightNumber);
    
    Page<FlightResponse> list(Pageable pageable);
    
    FlightResponse update(String flightNumber, FlightCreateRequest request);
    
    void delete(String flightNumber);
    
    // 航线查询
    List<FlightResponse> findByRoute(String origin, String destination);
    
    // 按起点查询分页
    Page<FlightResponse> findByOrigin(String origin, Pageable pageable);
    
    // 按终点查询分页
    Page<FlightResponse> findByDestination(String destination, Pageable pageable);
    
    // 查询延误航班
    Page<FlightResponse> findDelayedFlights(Pageable pageable);
    
    // 流量预测：查询时间段内的航班
    List<FlightResponse> queryFlightsInTimeRange(String airport, LocalDateTime start, LocalDateTime end);
}
