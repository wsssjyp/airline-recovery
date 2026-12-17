package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
)

func TestRoutesAndHeaders(t *testing.T) {
	target := func(name string) *url.URL {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			body, _ := io.ReadAll(r.Body)
			w.Header().Set("X-Upstream", name)
			w.Header().Set("X-Upstream-Request-Id", r.Header.Get("X-Request-Id"))
			w.Header().Set("X-Request-Id", "upstream-id")
			w.Header().Set("X-Upstream-Auth", r.Header.Get("Authorization"))
			w.Header().Set("X-Upstream-Forwarded-Host", r.Header.Get("X-Forwarded-Host"))
			w.WriteHeader(http.StatusAccepted)
			_, _ = io.WriteString(w, r.Method+" "+r.RequestURI+" "+string(body))
		}))
		t.Cleanup(server.Close)
		parsed, _ := url.Parse(server.URL)
		return parsed
	}
	handler := gateway(t.Context(), []*url.URL{target("flights")}, []*url.URL{target("recovery")}, ingressLimits{}, 0)
	for _, test := range []struct{ method, uri, target, body string }{
		{"GET", flightPath + "?operatingDate=2025-05-24", "flights", ""},
		{"PATCH", flightPath + "/instance/status", "flights", `{"status":"DELAYED"}`},
		{"POST", "/upload/flight", "recovery", "multipart body"},
		{"GET", "/assets/index.js", "recovery", ""},
		{"GET", flightPath + "-other", "recovery", ""},
	} {
		request := httptest.NewRequest(test.method, "http://127.0.0.1:8088"+test.uri, strings.NewReader(test.body))
		request.Header.Set("Origin", "http://127.0.0.1:8088")
		request.Header.Set("Authorization", "test-auth")
		request.Header.Set("X-Forwarded-Host", "forged.example")
		request.Header.Set("X-Request-Id", "forged-id")
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		headers := response.Header()
		if response.Code != http.StatusAccepted || headers.Get("X-Upstream") != test.target ||
			response.Body.String() != test.method+" "+test.uri+" "+test.body {
			t.Errorf("%s %s reached %s, got %d %s", test.method, test.uri,
				headers.Get("X-Upstream"), response.Code, response.Body.String())
		}
		id := headers.Get("X-Request-Id")
		if len(id) != 32 || id != headers.Get("X-Upstream-Request-Id") ||
			headers.Get("X-Upstream-Auth") != "test-auth" || headers.Get("X-Upstream-Forwarded-Host") != request.Host {
			t.Errorf("unexpected forwarded or response headers for %s: %v", test.uri, headers)
		}
	}
}

func TestRejectsExternalRequestsAndHandlesUnavailableUpstream(t *testing.T) {
	closed := httptest.NewServer(http.NotFoundHandler())
	target, _ := url.Parse(closed.URL)
	closed.Close()
	handler := gateway(t.Context(), []*url.URL{target}, []*url.URL{target}, ingressLimits{}, 0)
	for _, test := range []struct {
		method, uri, origin string
		status              int
	}{
		{"POST", "http://untrusted.example/upload/flight", "", 400},
		{"POST", "http://localhost:8088/upload/flight", "http://untrusted.example", 403},
		{"POST", "http://localhost:8088/internal/recovery/application-events", "", 404},
		{"GET", "http://localhost:8088/__gateway/health", "", 200},
		{"GET", "http://localhost:8088" + flightPath, "", 502},
	} {
		request := httptest.NewRequest(test.method, test.uri, nil)
		request.Header.Set("Origin", test.origin)
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		if response.Code != test.status {
			t.Errorf("%s %s returned %d, want %d", test.method, test.uri, response.Code, test.status)
		}
	}
}

func TestLimitsIsolateWriteBurstsFromQueries(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))
	defer upstream.Close()
	target, _ := url.Parse(upstream.URL)
	handler := gateway(t.Context(), []*url.URL{target}, []*url.URL{target},
		ingressLimits{reads: newTokenBucket(.001, 1), writes: newTokenBucket(.001, 1)}, 0)
	for _, test := range []struct {
		method, path string
		status       int
	}{
		{"POST", "/api/recovery/cases", 204},
		{"POST", "/api/recovery/cases", 429},
		{"GET", "/api/recovery/cases", 204},
		{"GET", "/api/recovery/cases", 429},
		{"POST", "/api/recovery/cases/test/explanation", 429},
		{"GET", "/assets/index.js", 204},
		{"GET", "/__gateway/health", 200},
	} {
		r := httptest.NewRequest(test.method, "http://127.0.0.1:8088"+test.path, nil)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != test.status {
			t.Errorf("%s %s returned %d, want %d", test.method, test.path, w.Code, test.status)
		}
		if w.Code == 429 && (w.Header().Get("Retry-After") != "1" || w.Header().Get("X-Request-Id") == "" ||
			!strings.Contains(w.Body.String(), "gateway_rate_limited")) {
			t.Fatalf("missing rate-limit metadata: %v %s", w.Header(), w.Body.String())
		}
	}
}
