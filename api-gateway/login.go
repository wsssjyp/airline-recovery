package main

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"sync"
	"time"

	"github.com/coreos/go-oidc/v3/oidc"
	"golang.org/x/oauth2"
)

const (
	loginCookie   = "airline_login"
	sessionCookie = "airline_session"
	callbackPath  = "/__gateway/oidc-callback"
	storeLimit    = 4096
)

type loginRequest struct {
	nonce, verifier, destination string
	expires                      time.Time
}

type session struct {
	bearer, username string
	expires          time.Time
}

type loginGateway struct {
	origin, host string
	client       *http.Client
	config       oauth2.Config
	verifier     *oidc.IDTokenVerifier
	lock         sync.Mutex
	requests     map[string]loginRequest
	sessions     map[string]session
}

func newLogin(issuer, origin, clientID, secret string) (*loginGateway, error) {
	if secret == "" {
		return nil, errors.New("AIRLINE_OIDC_GATEWAY_SECRET is required for OIDC login")
	}
	address, err := url.Parse(origin)
	if err != nil {
		return nil, err
	}
	client := &http.Client{Timeout: 10 * time.Second}
	provider, err := oidc.NewProvider(oidc.ClientContext(context.Background(), client), issuer)
	if err != nil {
		return nil, err
	}
	return &loginGateway{
		origin: origin, host: address.Host, client: client,
		config: oauth2.Config{
			ClientID: clientID, ClientSecret: secret, RedirectURL: origin + callbackPath,
			Endpoint: provider.Endpoint(), Scopes: []string{oidc.ScopeOpenID, "profile"},
		},
		verifier: provider.Verifier(&oidc.Config{ClientID: clientID}),
		requests: make(map[string]loginRequest), sessions: make(map[string]session),
	}, nil
}

func (g *loginGateway) wrap(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != g.host {
			http.Error(w, "Use the configured gateway address", http.StatusBadRequest)
			return
		}
		id := cookieValue(r, sessionCookie)
		current := g.activeSession(id)
		switch {
		case r.Method == http.MethodGet && r.URL.Path == callbackPath:
			g.complete(w, r)
			return
		case r.Method == http.MethodGet && r.URL.Path == "/__gateway/session":
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(map[string]any{"signedIn": current.bearer != "", "username": current.username})
			return
		case r.Method == http.MethodPost && r.URL.Path == "/__gateway/logout":
			if r.Header.Get("Origin") != g.origin {
				http.Error(w, "Cross-origin logout denied", http.StatusForbidden)
				return
			}
			g.lock.Lock()
			delete(g.sessions, id)
			g.lock.Unlock()
			setCookie(w, sessionCookie, "", -1)
			w.WriteHeader(http.StatusNoContent)
			return
		}
		if r.Header.Get("Authorization") == "" {
			if current.bearer != "" {
				if r.Method != http.MethodGet && r.Method != http.MethodHead && r.Method != http.MethodOptions &&
					r.Header.Get("Origin") != g.origin {
					http.Error(w, "Cross-origin write denied", http.StatusForbidden)
					return
				}
				r.Header.Set("Authorization", "Bearer "+current.bearer)
			} else if r.Method == http.MethodGet && (r.URL.Path == "/" || r.URL.Path == "/index.html") {
				g.begin(w, r)
				return
			}
		}
		r.Header.Del("Cookie")
		next.ServeHTTP(w, r)
	})
}

func (g *loginGateway) begin(w http.ResponseWriter, r *http.Request) {
	state, nonce := randomID(), randomID()
	entry := loginRequest{
		nonce: nonce, verifier: oauth2.GenerateVerifier(), destination: r.URL.RequestURI(),
		expires: time.Now().Add(5 * time.Minute),
	}
	g.lock.Lock()
	for id, saved := range g.requests {
		if time.Now().After(saved.expires) {
			delete(g.requests, id)
		}
	}
	if len(g.requests) >= storeLimit {
		g.lock.Unlock()
		http.Error(w, "Login temporarily unavailable", http.StatusServiceUnavailable)
		return
	}
	g.requests[state] = entry
	g.lock.Unlock()
	setCookie(w, loginCookie, state, 300)
	w.Header().Set("Cache-Control", "no-store")
	http.Redirect(w, r, g.config.AuthCodeURL(state, oidc.Nonce(nonce), oauth2.S256ChallengeOption(entry.verifier)), http.StatusFound)
}

func (g *loginGateway) complete(w http.ResponseWriter, r *http.Request) {
	state, code := r.URL.Query().Get("state"), r.URL.Query().Get("code")
	if state == "" || state != cookieValue(r, loginCookie) || code == "" {
		http.Error(w, "Invalid login callback", http.StatusBadRequest)
		return
	}
	g.lock.Lock()
	entry, found := g.requests[state]
	delete(g.requests, state)
	g.lock.Unlock()
	setCookie(w, loginCookie, "", -1)
	if !found || time.Now().After(entry.expires) {
		http.Error(w, "Login request expired", http.StatusBadRequest)
		return
	}
	ctx := oidc.ClientContext(r.Context(), g.client)
	token, err := g.config.Exchange(ctx, code, oauth2.VerifierOption(entry.verifier))
	if err != nil {
		http.Error(w, "Login exchange failed", http.StatusBadGateway)
		return
	}
	rawID, _ := token.Extra("id_token").(string)
	idToken, err := g.verifier.Verify(ctx, rawID)
	if err != nil || idToken.Nonce != entry.nonce || !token.Valid() || token.Expiry.IsZero() {
		http.Error(w, "Invalid login token", http.StatusUnauthorized)
		return
	}
	var claims struct {
		Username string `json:"preferred_username"`
	}
	if err := idToken.Claims(&claims); err != nil || claims.Username == "" {
		claims.Username = idToken.Subject
	}
	id := randomID()
	g.lock.Lock()
	for key, saved := range g.sessions {
		if time.Now().After(saved.expires) {
			delete(g.sessions, key)
		}
	}
	if len(g.sessions) >= storeLimit {
		g.lock.Unlock()
		http.Error(w, "Login temporarily unavailable", http.StatusServiceUnavailable)
		return
	}
	delete(g.sessions, cookieValue(r, sessionCookie))
	g.sessions[id] = session{token.AccessToken, claims.Username, token.Expiry}
	g.lock.Unlock()
	setCookie(w, sessionCookie, id, int(time.Until(token.Expiry).Seconds()))
	w.Header().Set("Cache-Control", "no-store")
	http.Redirect(w, r, entry.destination, http.StatusSeeOther)
}

func (g *loginGateway) activeSession(id string) session {
	g.lock.Lock()
	defer g.lock.Unlock()
	current := g.sessions[id]
	if time.Now().After(current.expires) {
		delete(g.sessions, id)
		return session{}
	}
	return current
}

func cookieValue(r *http.Request, name string) string {
	cookie, err := r.Cookie(name)
	if err != nil {
		return ""
	}
	return cookie.Value
}

func setCookie(w http.ResponseWriter, name, value string, seconds int) {
	http.SetCookie(w, &http.Cookie{Name: name, Value: value, Path: "/", HttpOnly: true,
		SameSite: http.SameSiteLaxMode, MaxAge: seconds})
}

func randomID() string {
	var data [32]byte
	// crypto/rand.Read always fills its buffer or terminates the process on Go 1.24+.
	_, _ = rand.Read(data[:])
	return base64.RawURLEncoding.EncodeToString(data[:])
}
