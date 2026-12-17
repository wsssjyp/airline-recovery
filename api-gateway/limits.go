package main

import (
	"log"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
)

type tokenBucket struct {
	lock        sync.Mutex
	rate, burst float64
	tokens      float64
	lastRefill  time.Time
}

func newTokenBucket(rate float64, burst int) *tokenBucket {
	return &tokenBucket{rate: rate, burst: float64(burst), tokens: float64(burst), lastRefill: time.Now()}
}

func (b *tokenBucket) allow() bool {
	if b == nil {
		return true
	}
	b.lock.Lock()
	defer b.lock.Unlock()
	now := time.Now()
	b.tokens = min(b.burst, b.tokens+now.Sub(b.lastRefill).Seconds()*b.rate)
	b.lastRefill = now
	if b.tokens < 1 {
		return false
	}
	b.tokens--
	return true
}

type ingressLimits struct {
	reads, writes *tokenBucket
}

func configuredLimits() ingressLimits {
	positive := func(name, fallback string) int {
		value, err := strconv.Atoi(setting(name, fallback))
		if err != nil || value < 1 {
			log.Fatalf("%s must be a positive integer", name)
		}
		return value
	}
	return ingressLimits{
		reads: newTokenBucket(float64(positive("AIRLINE_GATEWAY_READ_RATE", "3000")),
			positive("AIRLINE_GATEWAY_READ_BURST", "300")),
		writes: newTokenBucket(float64(positive("AIRLINE_GATEWAY_WRITE_RATE", "8")),
			positive("AIRLINE_GATEWAY_WRITE_BURST", "8")),
	}
}

func (limits ingressLimits) allow(method, path string) bool {
	switch method {
	case http.MethodOptions:
		return true
	case http.MethodGet, http.MethodHead:
		if path == "/" || path == "/index.html" || path == "/actuator/health" || strings.HasPrefix(path, "/assets/") {
			return true
		}
		return limits.reads.allow()
	case http.MethodPost:
		// These endpoints return evidence or a link and do not enqueue work.
		if path == "/api/generate-evaluation-chart" ||
			(strings.HasPrefix(path, "/api/recovery/cases/") && strings.HasSuffix(path, "/explanation")) {
			return limits.reads.allow()
		}
		return limits.writes.allow()
	default:
		return limits.writes.allow()
	}
}
