package com.airline.platform.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;

@Configuration
public class DataSourceConfig {
    @Value("${spring.datasource.url}")
    public String db_url;

    @Value("${spring.datasource.username}")
    public String db_username;

    @Value("${spring.datasource.password}")
    public String db_password;
}
