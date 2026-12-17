ALTER TABLE recovery_case ADD COLUMN minimum_departure_spacing_minutes INTEGER
    CHECK (minimum_departure_spacing_minutes BETWEEN 1 AND 60);
