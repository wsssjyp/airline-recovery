package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"log"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"path"
	"strings"
	"time"
)

const flightPath = "/api/v1/flight-instances"

func main() {
	flights := upstreams("AIRLINE_FLIGHT_UPSTREAM", "http://127.0.0.1:8081")
	recovery := upstreams("AIRLINE_RECOVERY_UPSTREAM", "http://127.0.0.1:5000")
	port := setting("AIRLINE_GATEWAY_PORT", "8088")
	handler := gateway(context.Background(), flights, recovery, configuredLimits(), time.Second)
	if issuer := os.Getenv("AIRLINE_OIDC_ISSUER"); issuer != "" {
		login, err := newLogin(issuer, "http://127.0.0.1:"+port,
			setting("AIRLINE_OIDC_GATEWAY_CLIENT_ID", "airline-gateway"), os.Getenv("AIRLINE_OIDC_GATEWAY_SECRET"))
		if err != nil {
			log.Fatal(err)
		}
		handler = login.wrap(handler)
	}
	server := &http.Server{
		Addr:              net.JoinHostPort("127.0.0.1", port),
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	log.Printf("gateway listening at http://%s", server.Addr)
	log.Fatal(server.ListenAndServe())
}

func setting(key, fallback string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return fallback
}

func upstreams(key, fallback string) []*url.URL {
	var targets []*url.URL
	seen := make(map[string]bool)
	for _, value := range strings.Split(setting(key, fallback), ",") {
		target, err := url.Parse(strings.TrimSpace(value))
		if err != nil || target.Hostname() == "" || (target.Scheme != "http" && target.Scheme != "https") ||
			target.User != nil || (target.Path != "" && target.Path != "/") || target.RawQuery != "" || target.Fragment != "" {
			log.Fatalf("%s must contain comma-separated HTTP origins", key)
		}
		target.Path = ""
		if seen[target.String()] {
			log.Fatalf("%s contains a duplicate origin", key)
		}
		seen[target.String()] = true
		targets = append(targets, target)
	}
	return targets
}

func gateway(ctx context.Context, flights, recovery []*url.URL, limits ingressLimits, healthInterval time.Duration) http.Handler {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	transport.MaxIdleConns = 128
	transport.MaxIdleConnsPerHost = 64
	// Recovery uploads can wait for Python preprocessing before the first response byte.
	transport.ResponseHeaderTimeout = 16 * time.Minute
	flightPool := newUpstreamPool(ctx, flights, transport, healthInterval)
	recoveryPool := newUpstreamPool(ctx, recovery, transport, healthInterval)
	flightProxy := proxy("flight", flightPool)
	recoveryProxy := proxy("recovery", recoveryPool)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		host := r.Host
		if name, _, err := net.SplitHostPort(host); err == nil {
			host = name
		}
		if host != "127.0.0.1" && !strings.EqualFold(host, "localhost") {
			http.Error(w, "Invalid local host", http.StatusBadRequest)
			return
		}
		cleanPath := path.Clean(r.URL.Path)
		if cleanPath == "/internal" || strings.HasPrefix(cleanPath, "/internal/") {
			http.NotFound(w, r)
			return
		}
		if r.Method != http.MethodGet && r.Method != http.MethodHead && r.Method != http.MethodOptions {
			origin := r.Header.Get("Origin")
			if (origin != "" && origin != "http://"+r.Host) || r.Header.Get("Sec-Fetch-Site") == "cross-site" {
				http.Error(w, "Cross-origin write denied", http.StatusForbidden)
				return
			}
		}
		id := make([]byte, 16)
		if _, err := rand.Read(id); err != nil {
			http.Error(w, "Unable to assign request identifier", http.StatusInternalServerError)
			return
		}
		requestID := hex.EncodeToString(id)
		r.Header.Set("X-Request-Id", requestID)
		w.Header().Set("X-Request-Id", requestID)
		if r.Method == http.MethodGet && r.URL.Path == "/__gateway/health" {
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte("{\"status\":\"UP\"}\n"))
			return
		}
		if r.Method == http.MethodGet && r.URL.Path == "/__gateway/ready" {
			w.Header().Set("Content-Type", "application/json")
			flights, recovery := flightPool.health(), recoveryPool.health()
			status := "UP"
			if flights.Ready == 0 || recovery.Ready == 0 {
				status = "DOWN"
				w.WriteHeader(http.StatusServiceUnavailable)
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"status": status, "flight": flights, "recovery": recovery})
			return
		}
		if !limits.allow(r.Method, cleanPath) {
			w.Header().Set("Retry-After", "1")
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusTooManyRequests)
			_, _ = w.Write([]byte(`{"code":"gateway_rate_limited","message":"请求过于频繁，请稍后重试"}`))
			return
		}
		if r.URL.Path == flightPath || strings.HasPrefix(r.URL.Path, flightPath+"/") {
			flightProxy.ServeHTTP(w, r)
			return
		}
		recoveryProxy.ServeHTTP(w, r)
	})
}

func proxy(service string, transport http.RoundTripper) *httputil.ReverseProxy {
	return &httputil.ReverseProxy{
		Transport: transport,
		Rewrite: func(request *httputil.ProxyRequest) {
			request.Out.Host = request.In.Host
			request.SetXForwarded()
		},
		ModifyResponse: func(response *http.Response) error {
			response.Header.Del("X-Request-Id")
			return nil
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			if errors.Is(err, r.Context().Err()) {
				return
			}
			if errors.Is(err, errNoReadyUpstream) {
				w.Header().Set("Retry-After", "1")
				http.Error(w, "No ready upstream", http.StatusServiceUnavailable)
				return
			}
			log.Printf("request %s upstream %s: %v", r.Header.Get("X-Request-Id"), service, err)
			http.Error(w, "Upstream unavailable", http.StatusBadGateway)
		},
	}
}
