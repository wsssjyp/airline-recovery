CREATE TABLE IF NOT EXISTS flight (
    flight_number VARCHAR(128) PRIMARY KEY,
    aircraft_type VARCHAR(5) NOT NULL,
    flight_type VARCHAR(3) NOT NULL,
    scheduled_departure_code4 VARCHAR(4) NOT NULL,
    scheduled_departure_code3 VARCHAR(3) NOT NULL,
    actual_departure_code4 VARCHAR(4),
    scheduled_arrival_code4 VARCHAR(4) NOT NULL,
    actual_arrival_code4 VARCHAR(4),
    origin VARCHAR(64) NOT NULL,
    destination VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'SCHEDULED',
    flow_forecast_id VARCHAR(32),
    simulation_id VARCHAR(32),
    recovery_plan_id VARCHAR(32),
    delay_minutes INT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_flight_origin ON flight(origin);
CREATE INDEX IF NOT EXISTS idx_flight_destination ON flight(destination);
CREATE INDEX IF NOT EXISTS idx_flight_status ON flight(status);
CREATE INDEX IF NOT EXISTS idx_flight_created_at ON flight(created_at);

COMMENT ON TABLE flight IS '航班管理表';
COMMENT ON COLUMN flight.flight_number IS '航班号';
COMMENT ON COLUMN flight.aircraft_type IS '飞机机型';
COMMENT ON COLUMN flight.flight_type IS '航班类型';
COMMENT ON COLUMN flight.scheduled_departure_code4 IS '计划出发地4字代码';
COMMENT ON COLUMN flight.scheduled_departure_code3 IS '计划出发地3字代码';
COMMENT ON COLUMN flight.actual_departure_code4 IS '实际出发地4字代码';
COMMENT ON COLUMN flight.scheduled_arrival_code4 IS '计划到达地4字代码';
COMMENT ON COLUMN flight.actual_arrival_code4 IS '实际到达地4字代码';
COMMENT ON COLUMN flight.origin IS '出发地';
COMMENT ON COLUMN flight.destination IS '目的地';
COMMENT ON COLUMN flight.status IS '航班状态';
COMMENT ON COLUMN flight.flow_forecast_id IS '流量预测ID';
COMMENT ON COLUMN flight.simulation_id IS '态势推演ID';
COMMENT ON COLUMN flight.recovery_plan_id IS '恢复方案ID';
COMMENT ON COLUMN flight.delay_minutes IS '延误分钟数';
COMMENT ON COLUMN flight.created_at IS '创建时间';
COMMENT ON COLUMN flight.updated_at IS '更新时间';
