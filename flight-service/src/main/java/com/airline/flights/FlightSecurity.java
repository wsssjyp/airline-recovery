package com.airline.flights;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator;
import org.springframework.security.oauth2.jwt.JwtClaimValidator;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationConverter;
import org.springframework.security.oauth2.server.resource.authentication.JwtGrantedAuthoritiesConverter;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CsrfFilter;

import java.util.List;

@Configuration
class FlightSecurity {
    private static final String FLIGHTS = "/api/v1/flight-instances";

    @Bean
    SecurityFilterChain flightSecurityChain(HttpSecurity http, @Value("${AIRLINE_OIDC_ISSUER:}") String issuer,
                                       @Value("${AIRLINE_OIDC_AUDIENCE:airline-api}") String audience) throws Exception {
        http.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS));
        if (issuer.isBlank()) {
            return http.authorizeHttpRequests(requests -> requests
                            .requestMatchers(HttpMethod.GET, "/actuator/health", "/actuator/health/readiness",
                                    "/actuator/health/liveness").permitAll()
                            .anyRequest().authenticated())
                    .httpBasic(Customizer.withDefaults())
                    .csrf(csrf -> csrf.requireCsrfProtectionMatcher(request ->
                            CsrfFilter.DEFAULT_CSRF_MATCHER.matches(request)
                                    && !"XMLHttpRequest".equals(request.getHeader("X-Requested-With"))))
                    .build();
        }
        var decoder = NimbusJwtDecoder.withIssuerLocation(issuer).build();
        decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(JwtValidators.createDefaultWithIssuer(issuer),
                new JwtClaimValidator<List<String>>("aud", claim -> claim != null && claim.contains(audience))));
        var roles = new JwtGrantedAuthoritiesConverter();
        roles.setAuthoritiesClaimName("airline_roles");
        roles.setAuthorityPrefix("ROLE_");
        var authentication = new JwtAuthenticationConverter();
        authentication.setJwtGrantedAuthoritiesConverter(roles);

        return http.csrf(AbstractHttpConfigurer::disable)
                .authorizeHttpRequests(requests -> requests
                        .requestMatchers(HttpMethod.GET, "/actuator/health", "/actuator/health/readiness",
                                "/actuator/health/liveness").permitAll()
                        .requestMatchers(HttpMethod.GET, FLIGHTS, FLIGHTS + "/**").hasAnyRole("VIEWER", "OPERATOR", "REVIEWER")
                        .requestMatchers(HttpMethod.POST, FLIGHTS + "/imports").hasRole("OPERATOR")
                        .requestMatchers(HttpMethod.PATCH, FLIGHTS + "/*/status").hasRole("OPERATOR")
                        .requestMatchers(HttpMethod.POST, FLIGHTS + "/source-lookup", FLIGHTS + "/recovery-applications")
                        .hasRole("RECOVERY_SERVICE")
                        .anyRequest().denyAll())
                .oauth2ResourceServer(resource -> resource.jwt(jwt ->
                        jwt.decoder(decoder).jwtAuthenticationConverter(authentication)))
                .build();
    }
}
