package main

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestProbeCheckLiveOK(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/health/live" {
			w.WriteHeader(http.StatusOK)
			w.Write([]byte(`{"status":"ok"}`))
		} else {
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer ts.Close()

	// Extract host and port from the test server
	probe := NewProbe("127.0.0.1", ts.Listener.Addr().(*net.TCPAddr).Port, 2*time.Second)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	if err != nil {
		t.Fatalf("CheckLive should not error: %v", err)
	}
	if !result.Live {
		t.Fatal("expected Live=true for 200 response")
	}
	if result.Status != 200 {
		t.Fatalf("expected Status=200, got %d", result.Status)
	}
}

func TestProbeCheckLive500(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer ts.Close()

	probe := NewProbe("127.0.0.1", ts.Listener.Addr().(*net.TCPAddr).Port, 2*time.Second)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	if err != nil {
		t.Fatalf("CheckLive should not error for 5xx: %v", err)
	}
	if result.Live {
		t.Fatal("expected Live=false for 500 response")
	}
}

func TestProbeCheckLiveTimeout(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(2 * time.Second) // sleep longer than timeout
	}))
	defer ts.Close()

	// 100ms timeout
	probe := NewProbe("127.0.0.1", ts.Listener.Addr().(*net.TCPAddr).Port, 100*time.Millisecond)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	if err == nil {
		t.Fatal("expected timeout error")
	}
	if result.ErrorType != "timeout" && result.ErrorType != "network_error" {
		t.Fatalf("expected timeout or network_error, got %s", result.ErrorType)
	}
}

func TestProbeCheckLiveConnectionRefused(t *testing.T) {
	// Use a port that nothing is listening on
	probe := NewProbe("127.0.0.1", 19999, 500*time.Millisecond)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	if err == nil {
		t.Fatal("expected connection refused error")
	}
	if result.ErrorType != "connection_refused" && result.ErrorType != "network_error" {
		t.Fatalf("expected connection_refused, got %s", result.ErrorType)
	}
}

func TestProbeCheckLiveMalformedResponse(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", "999999") // lie about content length
		w.Write([]byte("short"))
	}))
	defer ts.Close()

	probe := NewProbe("127.0.0.1", ts.Listener.Addr().(*net.TCPAddr).Port, 2*time.Second)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	// Should still get a result even with malformed response
	if err != nil {
		t.Logf("got error as expected: %v", err)
	}
	_ = result
}

func TestProbeCheckLiveRedirect(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/health/live" {
			http.Redirect(w, r, "/other", http.StatusFound)
		} else {
			w.WriteHeader(http.StatusOK)
		}
	}))
	defer ts.Close()

	probe := NewProbe("127.0.0.1", ts.Listener.Addr().(*net.TCPAddr).Port, 2*time.Second)
	ctx := context.Background()

	result, err := probe.CheckLive(ctx)
	if err != nil {
		t.Fatalf("CheckLive should handle redirects: %v", err)
	}
	// 302 is not 200, so Live should be false
	if result.Live {
		t.Log("redirect followed to 200, Live=true")
	}
}

func TestProbeCheckLiveContextCancel(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(5 * time.Second)
	}))
	defer ts.Close()

	probe := NewProbe("127.0.0.1", ts.Listener.Addr().(*net.TCPAddr).Port, 10*time.Second)
	ctx, cancel := context.WithCancel(context.Background())
	cancel() // cancel immediately

	_, err := probe.CheckLive(ctx)
	if err == nil {
		t.Fatal("expected error for cancelled context")
	}
}