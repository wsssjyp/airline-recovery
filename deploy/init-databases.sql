\getenv flight_password AIRLINE_FLIGHT_DB_PASSWORD
\getenv recovery_password AIRLINE_RECOVERY_DB_PASSWORD

CREATE ROLE flight LOGIN PASSWORD :'flight_password';
CREATE ROLE recovery LOGIN PASSWORD :'recovery_password';

CREATE DATABASE flight OWNER flight;
CREATE DATABASE recovery OWNER recovery;

REVOKE CONNECT ON DATABASE flight FROM PUBLIC;
REVOKE CONNECT ON DATABASE recovery FROM PUBLIC;
