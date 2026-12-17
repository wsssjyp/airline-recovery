package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"sync/atomic"
	"time"
)

var errNoReadyUpstream = errors.New("no ready upstream")

type upstreamReplica struct {
	target *url.URL
	ready  atomic.Bool
}

type upstreamPool struct {
	replicas  []*upstreamReplica
	transport http.RoundTripper
	next      atomic.Uint64
}

func newUpstreamPool(ctx context.Context, targets []*url.URL, transport http.RoundTripper, interval time.Duration) *upstreamPool {
	pool := &upstreamPool{transport: transport}
	probes := &http.Client{Transport: transport, Timeout: 900 * time.Millisecond,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	for _, target := range targets {
		replica := &upstreamReplica{target: target}
		pool.replicas = append(pool.replicas, replica)
		if interval > 0 {
			go replica.check(ctx, probes, interval)
		} else {
			replica.ready.Store(true)
		}
	}
	return pool
}

func (replica *upstreamReplica) check(ctx context.Context, client *http.Client, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	health := replica.target.JoinPath("/actuator/health/readiness").String()
	for {
		request, err := http.NewRequestWithContext(ctx, http.MethodGet, health, nil)
		if err != nil {
			return
		}
		response, err := client.Do(request)
		ready := false
		if err == nil {
			data, readError := io.ReadAll(io.LimitReader(response.Body, 4096))
			_ = response.Body.Close()
			var status struct{ Status string }
			ready = response.StatusCode == http.StatusOK && readError == nil &&
				json.Unmarshal(data, &status) == nil && status.Status == "UP"
		}
		replica.ready.Store(ready)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

func (pool *upstreamPool) RoundTrip(request *http.Request) (*http.Response, error) {
	count := uint64(len(pool.replicas))
	start := pool.next.Add(1) - 1
	read := (request.Method == http.MethodGet || request.Method == http.MethodHead) &&
		(request.Body == nil || request.Body == http.NoBody)
	lastError := errNoReadyUpstream
	for offset := uint64(0); offset < count; offset++ {
		replica := pool.replicas[(start+offset)%count]
		if !replica.ready.Load() {
			continue
		}
		outbound := request.Clone(request.Context())
		outbound.URL.Scheme, outbound.URL.Host = replica.target.Scheme, replica.target.Host
		response, err := pool.transport.RoundTrip(outbound)
		if err == nil {
			return response, nil
		}
		if request.Context().Err() != nil {
			return nil, err
		}
		replica.ready.Store(false)
		lastError = err
		if !read {
			break
		}
	}
	return nil, lastError
}

type poolHealth struct {
	Ready    int `json:"ready"`
	Replicas int `json:"replicas"`
}

func (pool *upstreamPool) health() poolHealth {
	health := poolHealth{Replicas: len(pool.replicas)}
	for _, replica := range pool.replicas {
		if replica.ready.Load() {
			health.Ready++
		}
	}
	return health
}
