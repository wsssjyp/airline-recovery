package com.airline.platform.analytics;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.time.ZoneId;
import java.util.List;

@ConfigurationProperties("airline.recovery")
record RecoveryAirports(String defaultAirport, List<Airport> airports) {
    RecoveryAirports {
        airports = List.copyOf(airports);
        if (airports.stream().noneMatch(airport -> airport.code().equals(defaultAirport))
                || airports.stream().map(Airport::code).distinct().count() != airports.size()) {
            throw new IllegalArgumentException("Recovery airports require a listed default and unique codes");
        }
    }

    record Airport(String code, String name, String timezone) {
        Airport {
            if (code == null || !code.matches("[A-Z][A-Z0-9]{3}") || name == null || name.isBlank()
                    || timezone == null || !ZoneId.getAvailableZoneIds().contains(timezone) || timezone.length() > 32) {
                throw new IllegalArgumentException("Recovery airports require a valid code, name and IANA time zone");
            }
        }
    }

    Airport resolve(String code, String timezone) {
        String requested = code == null ? defaultAirport : code;
        Airport airport = airports.stream().filter(entry -> requested.equals(entry.code())).findFirst()
                .orElseThrow(() -> new IllegalArgumentException("未配置该回放机场"));
        if (timezone != null && !airport.timezone().equals(timezone)) {
            throw new IllegalArgumentException("时区必须与所选机场配置一致");
        }
        return airport;
    }
}
