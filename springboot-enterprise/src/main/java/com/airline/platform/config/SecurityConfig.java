package com.airline.platform.config;

import jakarta.servlet.DispatcherType;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.crypto.factory.PasswordEncoderFactories;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.provisioning.InMemoryUserDetailsManager;
import org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator;
import org.springframework.security.oauth2.jwt.JwtClaimValidator;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationConverter;
import org.springframework.security.oauth2.server.resource.authentication.JwtGrantedAuthoritiesConverter;
import org.springframework.security.oauth2.server.resource.web.DefaultBearerTokenResolver;
import org.springframework.security.web.SecurityFilterChain;

import java.util.List;

@Configuration
public class SecurityConfig {

    @Bean
    @org.springframework.core.annotation.Order(1)
    @org.springframework.boot.autoconfigure.condition.ConditionalOnProperty(name = "airline.monitoring.password")
    SecurityFilterChain monitoring(HttpSecurity http, PasswordEncoder encoder,
                                   @Value("${airline.monitoring.password}") String password) throws Exception {
        if (password.isBlank()) throw new IllegalArgumentException("Monitoring password must not be blank");
        var user = User.withUsername("prometheus").password(encoder.encode(password)).roles("METRICS").build();
        var provider = new org.springframework.security.authentication.dao.DaoAuthenticationProvider();
        provider.setUserDetailsService(new InMemoryUserDetailsManager(user));
        provider.setPasswordEncoder(encoder);
        return http.securityMatcher("/actuator/prometheus")
                .authenticationManager(new org.springframework.security.authentication.ProviderManager(provider))
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(auth -> auth.requestMatchers(HttpMethod.GET, "/actuator/prometheus")
                        .hasRole("METRICS").anyRequest().denyAll())
                .httpBasic(Customizer.withDefaults()).build();
    }

    @Bean
    public SecurityFilterChain securityFilterChain(HttpSecurity http, Environment environment,
                                                   @Value("${AIRLINE_OIDC_ISSUER:}") String issuer,
                                                   @Value("${AIRLINE_OIDC_AUDIENCE:airline-api}") String audience) throws Exception {
        if (!issuer.isBlank()) {
            return oidcSecurity(http, issuer, audience);
        }
        http
                .csrf(AbstractHttpConfigurer::disable)
                .authorizeHttpRequests(auth -> {
                    auth.dispatcherTypeMatchers(DispatcherType.ERROR).permitAll();
                    auth.requestMatchers(HttpMethod.POST, "/internal/recovery/application-events").permitAll();
                    auth.requestMatchers(
                                "/actuator/health",
                                "/actuator/health/readiness",
                                "/actuator/health/liveness",
                                "/actuator/info",
                                "/v3/api-docs/**",
                                "/swagger-ui/**",
                                "/swagger-ui.html"
                        ).permitAll();
                    if (environment.acceptsProfiles(Profiles.of("airline-local"))) {
                        auth.requestMatchers(HttpMethod.GET, "/", "/index.html", "/assets/**",
                                "/flight.json", "/weather.json", "/date_list.json", "/time_span.json",
                                "/STGMAGNet/**", "/DQN/**", "/backlog/**", "/evaluation/**",
                                "/api/analytics/jobs/**", "/api/analytics/results/**", "/api/analytics/queue",
                                "/api/analytics/artifacts/**", "/api/recovery/**").permitAll();
                        auth.requestMatchers(HttpMethod.POST, "/upload/flight", "/upload/weather",
                                "/apply_stops_form", "/api/apply-stops", "/api/generate-evaluation-chart",
                                "/api/recovery/cases", "/api/recovery/cases/*/reviews", "/api/recovery/cases/*/explanation",
                                "/api/recovery/cases/*/replay", "/api/recovery/cases/*/department-replay").permitAll();
                    }
                    auth.anyRequest().authenticated();
                })
                .httpBasic(Customizer.withDefaults());

        return http.build();
    }

    private SecurityFilterChain oidcSecurity(HttpSecurity http, String issuer, String audience) throws Exception {
        var decoder = NimbusJwtDecoder.withIssuerLocation(issuer).build();
        decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(JwtValidators.createDefaultWithIssuer(issuer),
                new JwtClaimValidator<List<String>>("aud", claim -> claim != null && claim.contains(audience))));
        var roles = new JwtGrantedAuthoritiesConverter();
        roles.setAuthoritiesClaimName("airline_roles");
        roles.setAuthorityPrefix("ROLE_");
        var authentication = new JwtAuthenticationConverter();
        authentication.setJwtGrantedAuthoritiesConverter(roles);
        var bearer = new DefaultBearerTokenResolver();
        String internalEvent = "/internal/recovery/application-events";
        return http.csrf(AbstractHttpConfigurer::disable)
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(auth -> auth
                        .dispatcherTypeMatchers(DispatcherType.ERROR).permitAll()
                        .requestMatchers(HttpMethod.POST, internalEvent).permitAll()
                        .requestMatchers(HttpMethod.GET, "/", "/index.html", "/assets/**", "/actuator/health",
                                "/actuator/health/readiness", "/actuator/health/liveness").permitAll()
                        .requestMatchers(HttpMethod.GET, "/api/recovery/**", "/api/analytics/**",
                                "/flight.json", "/weather.json", "/date_list.json", "/time_span.json",
                                "/STGMAGNet/**", "/DQN/**", "/backlog/**", "/evaluation/**")
                        .hasAnyRole("VIEWER", "OPERATOR", "REVIEWER")
                        .requestMatchers(HttpMethod.POST, "/api/recovery/cases/*/explanation", "/api/generate-evaluation-chart")
                        .hasAnyRole("VIEWER", "OPERATOR", "REVIEWER")
                        .requestMatchers(HttpMethod.POST, "/api/recovery/cases/*/reviews").hasRole("REVIEWER")
                        .requestMatchers(HttpMethod.POST, "/upload/**", "/apply_stops_form", "/api/apply-stops",
                                "/api/recovery/cases", "/api/recovery/cases/*/replay",
                                "/api/recovery/cases/*/department-replay", "/api/recovery/cases/*/application")
                        .hasRole("OPERATOR")
                        .anyRequest().denyAll())
                .oauth2ResourceServer(resource -> resource
                        .bearerTokenResolver(request -> request.getMethod().equals("POST")
                                && request.getRequestURI().equals(request.getContextPath() + internalEvent) ? null : bearer.resolve(request))
                        .jwt(jwt -> jwt.decoder(decoder).jwtAuthenticationConverter(authentication)))
                .build();
    }

    @Bean
    public UserDetailsService userDetailsService(AppSecurityProperties properties, PasswordEncoder passwordEncoder) {
        UserDetails user = User.withUsername(properties.username())
                .password(passwordEncoder.encode(properties.password()))
                .roles("ADMIN")
                .build();
        return new InMemoryUserDetailsManager(user);
    }

    @Bean
    public PasswordEncoder passwordEncoder() {
        return PasswordEncoderFactories.createDelegatingPasswordEncoder();
    }
}
