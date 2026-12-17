package com.airline.platform.domain.flight.repository;

import com.airline.platform.domain.flight.entity.Flight;
import com.airline.platform.domain.flight.entity.FlightStatus;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

public interface FlightRepository extends JpaRepository<Flight, String> {
    
    // 按航线查询
    List<Flight> findByOriginAndDestination(String origin, String destination);
    
    // 按起点查询
    Page<Flight> findByOrigin(String origin, Pageable pageable);
    
    // 按终点查询
    Page<Flight> findByDestination(String destination, Pageable pageable);
    
    // 按状态查询
    Page<Flight> findByStatus(FlightStatus status, Pageable pageable);
    
    // 查询特定时间段的航班
    @Query("SELECT f FROM Flight f WHERE f.scheduledDepartureCode4 = :code AND " +
           "f.createdAt BETWEEN :startTime AND :endTime")
    List<Flight> findFlightsByAirportAndTimeRange(
        @Param("code") String code,
        @Param("startTime") LocalDateTime startTime,
        @Param("endTime") LocalDateTime endTime
    );
    
    // 查询延误的航班
    @Query("SELECT f FROM Flight f WHERE f.status = :status AND f.actualDepartureCode4 IS NOT NULL")
    Page<Flight> findDelayedFlights(@Param("status") FlightStatus status, Pageable pageable);
}
