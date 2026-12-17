package com.airline.platform.analytics;

import org.postgresql.PGConnection;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.jdbc.DataSourceProperties;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.UUID;
import java.util.function.BiConsumer;

import static com.airline.platform.analytics.AnalyticsJob.WorkerPool;

/** Notifications are hints. Job state and ownership always come from the database. */
@Component
final class AnalyticsSignals {
    private static final Logger log = LoggerFactory.getLogger(AnalyticsSignals.class);
    private static final String CHANNEL = "airline_analytics_ready";
    private final String instance = UUID.randomUUID().toString();
    private final JdbcTemplate jdbc;
    private final DataSourceProperties db;
    private final boolean postgres;
    private volatile BiConsumer<WorkerPool, Long> receiver;
    private Thread listener;

    AnalyticsSignals(JdbcTemplate jdbc, DataSourceProperties db) {
        this.jdbc = jdbc;
        this.db = db;
        this.postgres = db.determineUrl().startsWith("jdbc:postgresql:");
    }

    void publish(WorkerPool pool, long delayMillis) {
        if (postgres) {
            // PostgreSQL delivers NOTIFY only on commit, including an outer case transaction.
            jdbc.queryForObject("SELECT pg_notify(?, ?)", String.class, CHANNEL,
                    instance + ":" + pool.name() + ":" + delayMillis);
        }
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override public void afterCommit() {
                var target = receiver;
                if (target != null) target.accept(pool, delayMillis);
            }
        });
    }

    void start(BiConsumer<WorkerPool, Long> target) {
        receiver = target;
        if (postgres) {
            listener = new Thread(this::listen, "analytics-notifications");
            listener.setDaemon(true);
            listener.start();
        }
    }

    private void listen() {
        while (receiver != null) {
            // A dedicated session avoids pinning a pooled transaction connection.
            try (var connection = DriverManager.getConnection(db.determineUrl(),
                    db.determineUsername(), db.determinePassword());
                 var statement = connection.createStatement()) {
                statement.execute("LISTEN " + CHANNEL);
                var pg = connection.unwrap(PGConnection.class);
                // Close the gap between the last claim and LISTEN becoming active.
                for (WorkerPool pool : WorkerPool.values()) deliver(pool, 0);
                while (receiver != null) {
                    for (var notification : pg.getNotifications(1000)) {
                        String[] fields = notification.getParameter().split(":", -1);
                        if (fields.length != 3 || instance.equals(fields[0])) continue;
                        try {
                            long delay = Long.parseLong(fields[2]);
                            if (delay >= 0) deliver(WorkerPool.valueOf(fields[1]), delay);
                        } catch (IllegalArgumentException invalid) {
                            log.warn("Ignoring malformed analytics notification");
                        }
                    }
                }
            } catch (SQLException | RuntimeException failure) {
                if (receiver == null) return;
                log.warn("Analytics notification connection lost; reconnecting", failure);
                try {
                    Thread.sleep(2000);
                } catch (InterruptedException shutdown) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
        }
    }

    private void deliver(WorkerPool pool, long delay) {
        var target = receiver;
        if (target != null) target.accept(pool, delay);
    }

    void stop() {
        receiver = null;
        if (listener != null) {
            listener.interrupt();
            try {
                listener.join(1500);
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
            }
        }
    }
}
