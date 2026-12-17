package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"golang.org/x/oauth2"
)

func TestBrowserSessionKeepsTokenAtGateway(t *testing.T) {
	g := &loginGateway{
		origin: "http://127.0.0.1:8088", host: "127.0.0.1:8088",
		sessions: map[string]session{"test-session": {bearer: "access-token", username: "viewer", expires: time.Now().Add(time.Minute)}},
	}
	handler := g.wrap(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Cookie") != "" {
			t.Fatal("gateway cookie reached upstream")
		}
		if r.Header.Get("Authorization") != "Bearer access-token" {
			t.Fatal("upstream request was not authenticated")
		}
		w.WriteHeader(http.StatusOK)
	}))
	request := func(method, path, origin string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(method, g.origin+path, nil)
		r.AddCookie(&http.Cookie{Name: sessionCookie, Value: "test-session"})
		r.Header.Set("Origin", origin)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	if request(http.MethodGet, flightPath, "").Code != http.StatusOK ||
		request(http.MethodPost, flightPath+"/imports", "").Code != http.StatusForbidden ||
		request(http.MethodPost, flightPath+"/imports", g.origin).Code != http.StatusOK ||
		request(http.MethodPost, "/__gateway/logout", g.origin).Code != http.StatusNoContent ||
		g.activeSession("test-session").bearer != "" {
		t.Fatal("unexpected session or origin behavior")
	}
}

func TestLoginUsesPKCEAndRejectsUnboundCallback(t *testing.T) {
	g := &loginGateway{
		origin: "http://127.0.0.1:8088", host: "127.0.0.1:8088",
		requests: make(map[string]loginRequest),
		config:   oauth2.Config{ClientID: "test", Endpoint: oauth2.Endpoint{AuthURL: "https://issuer.example/authorize"}},
	}
	handler := g.wrap(http.NotFoundHandler())
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, httptest.NewRequest(http.MethodGet, g.origin+"/?view=recovery", nil))
	location, err := w.Result().Location()
	if err != nil || w.Code != http.StatusFound {
		t.Fatal("missing authorization redirect")
	}
	query := location.Query()
	if query.Get("code_challenge_method") != "S256" || query.Get("code_challenge") == "" || query.Get("nonce") == "" {
		t.Fatal("missing authorization challenge")
	}
	unbound := httptest.NewRecorder()
	handler.ServeHTTP(unbound, httptest.NewRequest(http.MethodGet, g.origin+callbackPath+"?state="+query.Get("state")+"&code=test", nil))
	if unbound.Code != http.StatusBadRequest {
		t.Fatal("callback should require browser state cookie")
	}
}
