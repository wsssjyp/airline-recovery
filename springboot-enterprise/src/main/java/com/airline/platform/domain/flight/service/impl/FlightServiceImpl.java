package com.airline.platform.domain.flight.service.impl;

import com.airline.platform.common.exception.ResourceNotFoundException;
import com.airline.platform.domain.flight.dto.FlightCreateRequest;
import com.airline.platform.domain.flight.dto.FlightResponse;
import com.airline.platform.domain.flight.entity.Flight;
import com.airline.platform.domain.flight.entity.FlightStatus;
import com.airline.platform.domain.flight.repository.FlightRepository;
import com.airline.platform.domain.flight.service.FlightService;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.List;

@Service
@RequiredArgsConstructor
@Transactional
public class FlightServiceImpl implements FlightService {
    
    private final FlightRepository repository;
    
    @Override
    public FlightResponse create(FlightCreateRequest request) {
        if (repository.existsById(request.flightNumber())) {
            throw new IllegalArgumentException("Flight number already exists: " + request.flightNumber());
        }
        
        Flight flight = Flight.builder()
                .flightNumber(request.flightNumber())
                .aircraftType(request.aircraftType())
                .flightType(request.flightType())
                .scheduledDepartureCode4(request.scheduledDepartureCode4())
                .scheduledDepartureCode3(request.scheduledDepartureCode3())
                .scheduledArrivalCode4(request.scheduledArrivalCode4())
                .origin(request.origin())
                .destination(request.destination())
                .status(request.status())
                .build();
        
        Flight saved = repository.save(flight);
        return toResponse(saved);
    }
    
    @Override
    @Transactional(readOnly = true)
    public FlightResponse getById(String flightNumber) {
        Flight flight = repository.findById(flightNumber)
                .orElseThrow(() -> new ResourceNotFoundException("Flight not found: " + flightNumber));
        return toResponse(flight);
    }
    
    @Override
    @Transactional(readOnly = true)
    public Page<FlightResponse> list(Pageable pageable) {
        return repository.findAll(pageable).map(this::toResponse);
    }
    
    @Override
    public FlightResponse update(String flightNumber, FlightCreateRequest request) {
        Flight flight = repository.findById(flightNumber)
                .orElseThrow(() -> new ResourceNotFoundException("Flight not found: " + flightNumber));
        
        flight.setAircraftType(request.aircraftType());
        flight.setFlightType(request.flightType());
        flight.setScheduledDepartureCode4(request.scheduledDepartureCode4());
        flight.setScheduledDepartureCode3(request.scheduledDepartureCode3());
        flight.setScheduledArrivalCode4(request.scheduledArrivalCode4());
        flight.setOrigin(request.origin());
        flight.setDestination(request.destination());
        flight.setStatus(request.status());
        
        Flight updated = repository.save(flight);
        return toResponse(updated);
    }
    
    @Override
    public void delete(String flightNumber) {
        if (!repository.existsById(flightNumber)) {
            throw new ResourceNotFoundException("Flight not found: " + flightNumber);
        }
        repository.deleteById(flightNumber);
    }
    
    @Override
    @Transactional(readOnly = true)
    public List<FlightResponse> findByRoute(String origin, String destination) {
        return repository.findByOriginAndDestination(origin, destination)
                .stream()
                .map(this::toResponse)
                .toList();
    }
    
    @Override
    @Transactional(readOnly = true)
    public Page<FlightResponse> findByOrigin(String origin, Pageable pageable) {
        return repository.findByOrigin(origin, pageable).map(this::toResponse);
    }
    
    @Override
    @Transactional(readOnly = true)
    public Page<FlightResponse> findByDestination(String destination, Pageable pageable) {
        return repository.findByDestination(destination, pageable).map(this::toResponse);
    }
    
    @Override
    @Transactional(readOnly = true)
    public Page<FlightResponse> findDelayedFlights(Pageable pageable) {
        return repository.findDelayedFlights(FlightStatus.DELAYED, pageable).map(this::toResponse);
    }
    
    @Override
    @Transactional(readOnly = true)
    public List<FlightResponse> queryFlightsInTimeRange(String airport, LocalDateTime start, LocalDateTime end) {
        return repository.findFlightsByAirportAndTimeRange(airport, start, end)
                .stream()
                .map(this::toResponse)
                .toList();
    }
    
    private FlightResponse toResponse(Flight flight) {
        return new FlightResponse(
                flight.getFlightNumber(),
                flight.getAircraftType(),
                flight.getFlightType(),
                flight.getScheduledDepartureCode4(),
                flight.getScheduledDepartureCode3(),
                flight.getActualDepartureCode4(),
                flight.getScheduledArrivalCode4(),
                flight.getActualArrivalCode4(),
                flight.getOrigin(),
                flight.getDestination(),
                flight.getStatus(),
                flight.getCreatedAt(),
                flight.getUpdatedAt()
        );
    }
}
