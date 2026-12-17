package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestGatewayRoutesAroundUnreadyReplica(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var firstDown atomic.Bool
	replica := func(name string, down *atomic.Bool) *httptest.Server {
		return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path == "/actuator/health/readiness" {
				if down != nil && down.Load() {
					w.WriteHeader(http.StatusServiceUnavailable)
					_, _ = w.Write([]byte(`{"status":"DOWN"}`))
					return
				}
				_, _ = w.Write([]byte(`{"status":"UP"}`))
				return
			}
			_, _ = w.Write([]byte(name))
		}))
	}
	first, second := replica("first", &firstDown), replica("second", nil)
	defer first.Close()
	defer second.Close()
	firstURL, _ := url.Parse(first.URL)
	secondURL, _ := url.Parse(second.URL)
	handler := gateway(ctx, []*url.URL{firstURL}, []*url.URL{firstURL, secondURL}, ingressLimits{}, 10*time.Millisecond)
	request := func(path string) *httptest.ResponseRecorder {
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "http://localhost"+path, nil))
		return response
	}
	waitFor := func(code int, counts string) {
		t.Helper()
		deadline := time.Now().Add(3 * time.Second)
		for time.Now().Before(deadline) {
			response := request("/__gateway/ready")
			if response.Code == code && strings.Contains(response.Body.String(), counts) {
				return
			}
			time.Sleep(10 * time.Millisecond)
		}
		t.Fatalf("readiness never reached HTTP %d with %s", code, counts)
	}
	waitFor(200, `"recovery":{"ready":2,"replicas":2}`)
	if response := request("/case"); response.Body.String() != "first" {
		t.Fatalf("first request: %s", response.Body)
	}
	if response := request("/case"); response.Body.String() != "second" {
		t.Fatalf("second request: %s", response.Body)
	}
	firstDown.Store(true)
	waitFor(503, `"recovery":{"ready":1,"replicas":2}`)
	for range 3 {
		if response := request("/case"); response.Code != 200 || response.Body.String() != "second" {
			t.Fatalf("healthy recovery: %d %s", response.Code, response.Body)
		}
	}
	if response := request(flightPath); response.Code != 503 || response.Header().Get("Retry-After") != "1" {
		t.Fatalf("unavailable flight: %d, headers %v", response.Code, response.Header())
	}
	firstDown.Store(false)
	waitFor(200, `"recovery":{"ready":2,"replicas":2}`)
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (roundTrip roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) {
	return roundTrip(r)
}

func TestUpstreamPoolRetriesReadsOnly(t *testing.T) {
	first, _ := url.Parse("http://first")
	second, _ := url.Parse("http://second")
	disconnected := errors.New("connection lost")
	for _, method := range []string{http.MethodGet, http.MethodPost} {
		t.Run(method, func(t *testing.T) {
			attempts := 0
			pool := newUpstreamPool(context.Background(), []*url.URL{first, second}, roundTripFunc(
				func(r *http.Request) (*http.Response, error) {
					attempts++
					if r.URL.Host == "first" {
						return nil, disconnected
					}
					return &http.Response{StatusCode: 200, Body: http.NoBody}, nil
				},
			), 0)
			response, err := pool.RoundTrip(httptest.NewRequest(method, "http://localhost/case", nil))
			if method == http.MethodGet {
				if err != nil || response.StatusCode != 200 || attempts != 2 {
					t.Fatalf("GET fallback: response %v, error %v, attempts %d", response, err, attempts)
				}
			} else if !errors.Is(err, disconnected) || attempts != 1 {
				t.Fatalf("POST: error %v, attempts %d", err, attempts)
			}
			if pool.health().Ready != 1 {
				t.Fatalf("connection loss was not recorded: %+v", pool.health())
			}
		})
	}
}
