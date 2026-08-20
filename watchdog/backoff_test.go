package main

import (
	"testing"
	"time"
)

func TestBackoffRecordRestart(t *testing.T) {
	b := NewBackoff(1*time.Second, 60*time.Second, 3, 5*time.Minute)

	// First restart: ok
	if !b.RecordRestart() {
		t.Fatal("first restart should be allowed")
	}
	if b.Remaining() != 2 {
		t.Fatalf("expected 2 remaining, got %d", b.Remaining())
	}

	// Second restart: ok
	if !b.RecordRestart() {
		t.Fatal("second restart should be allowed")
	}
	if b.Remaining() != 1 {
		t.Fatalf("expected 1 remaining, got %d", b.Remaining())
	}

	// Third restart: ok
	if !b.RecordRestart() {
		t.Fatal("third restart should be allowed")
	}
	if b.Remaining() != 0 {
		t.Fatalf("expected 0 remaining, got %d", b.Remaining())
	}

	// Fourth restart: budget exhausted
	if b.RecordRestart() {
		t.Fatal("fourth restart should exhaust budget")
	}
	if !b.BudgetExhausted() {
		t.Fatal("budget should be exhausted")
	}
}

func TestBackoffExponentialCurve(t *testing.T) {
	b := NewBackoff(1*time.Second, 60*time.Second, 10, 5*time.Minute)

	// cur doubles each RecordRestart (after first call: 1*2=2s)
	expectedCur := []time.Duration{
		2 * time.Second,
		4 * time.Second,
		8 * time.Second,
		16 * time.Second,
		32 * time.Second,
		60 * time.Second, // capped at max
		60 * time.Second, // stays at max
	}

	for i, expected := range expectedCur {
		b.RecordRestart()
		if b.cur != expected {
			t.Fatalf("attempt %d: expected cur=%v, got %v", i, expected, b.cur)
		}
	}
}

func TestBackoffReset(t *testing.T) {
	b := NewBackoff(1*time.Second, 60*time.Second, 10, 5*time.Minute)

	b.RecordRestart()
	b.RecordRestart()
	if b.cur != 4*time.Second {
		t.Fatalf("expected cur=4s, got %v", b.cur)
	}

	b.Reset()
	if b.cur != 1*time.Second {
		t.Fatalf("after reset, expected cur=1s, got %v", b.cur)
	}
	if b.restarts != 0 {
		t.Fatalf("after reset, expected restarts=0, got %d", b.restarts)
	}
}

func TestBackoffWindowReset(t *testing.T) {
	// Use a very short window to test window expiry
	b := NewBackoff(1*time.Second, 60*time.Second, 3, 1*time.Millisecond)

	b.RecordRestart()
	b.RecordRestart()
	if b.restarts != 2 {
		t.Fatalf("expected restarts=2, got %d", b.restarts)
	}

	// Wait for window to expire
	time.Sleep(10 * time.Millisecond)

	// Next restart should reset the window
	b.RecordRestart()
	if b.restarts != 1 {
		t.Fatalf("after window expiry, expected restarts=1, got %d", b.restarts)
	}
}

func TestBackoffBudgetExhausted(t *testing.T) {
	b := NewBackoff(1*time.Second, 60*time.Second, 2, 5*time.Minute)

	if b.BudgetExhausted() {
		t.Fatal("fresh backoff should not be exhausted")
	}

	b.RecordRestart()
	b.RecordRestart()
	if b.BudgetExhausted() {
		t.Fatal("at budget limit should not be exhausted")
	}

	b.RecordRestart()
	if !b.BudgetExhausted() {
		t.Fatal("after exceeding budget should be exhausted")
	}
}