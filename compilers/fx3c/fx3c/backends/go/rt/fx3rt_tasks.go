// fx3 runtime for Go: concurrency (Syntax/concurrency.fx3). Tasks are goroutines; a group waits for the tasks
// started in it. Channels share one condition (as in the Python runtime), so `select` can wait on several and
// skip closed ones with the same rules on every target.

package main

import (
	"sync"
	"time"
)

// ---------------------------------------------------------------------------
// Tasks and groups
// ---------------------------------------------------------------------------

type FxTask[T any] struct {
	done   chan struct{}
	value  T
	failed any // an fx3 error or TaskPanicked, for whoever awaits
}

type fxWaiter interface {
	fxWait()
	fxFailure() any
	fxIsDone() bool
}

type FxGroup struct {
	mu    sync.Mutex
	tasks []fxWaiter
	slots chan struct{}
	first any
}

func fxNewGroup(limit int64) *FxGroup {
	g := &FxGroup{}
	if limit > 0 {
		g.slots = make(chan struct{}, limit)
	}
	return g
}

// fxTaskFailure: what the code waiting for a task sees: its fx3 error as it is, a panic as TaskPanicked.
func fxTaskFailure(r any) any {
	switch v := r.(type) {
	case Error_I, *TaskPanicked:
		return v
	}
	return fxNew_TaskPanicked(fxPanicMessage(fxLocate(r)))
}

func fxSpawn[T any](g *FxGroup, fn func() T) *FxTask[T] {
	t := &FxTask[T]{done: make(chan struct{})}
	if g != nil {
		g.mu.Lock()
		g.tasks = append(g.tasks, t)
		g.mu.Unlock()
	}
	go func() {
		if g != nil && g.slots != nil {
			g.slots <- struct{}{}
			defer func() { <-g.slots }()
		}
		defer close(t.done)
		defer func() {
			if r := recover(); r != nil {
				if e, ok := r.(*fxExit); ok { // exit() in a task ends the program
					fxStdoutLock.Lock()
					fxExitProcess(e.code)
				}
				t.failed = fxTaskFailure(r)
				if g != nil {
					g.mu.Lock()
					if g.first == nil {
						g.first = t.failed
					}
					g.mu.Unlock()
				}
			}
		}()
		t.value = fn()
	}()
	return t
}

func (t *FxTask[T]) fxWait()         { <-t.done }
func (t *FxTask[T]) fxFailure() any  { return t.failed }
func (t *FxTask[T]) fxIsDone() bool {
	select {
	case <-t.done:
		return true
	default:
		return false
	}
}

func (t *FxTask[T]) Await() T {
	<-t.done
	if t.failed != nil {
		panic(t.failed)
	}
	return t.value
}

func (t *FxTask[T]) Cancel()      {}
func (t *FxTask[T]) IsDone() bool { return t.fxIsDone() }

// fxGroupWait: the end of a group block: every task finished; the first failure goes on from here.
func fxGroupWait(g *FxGroup) {
	for i := 0; ; i++ {
		g.mu.Lock()
		if i >= len(g.tasks) {
			g.mu.Unlock()
			break
		}
		t := g.tasks[i]
		g.mu.Unlock()
		t.fxWait()
	}
	if g.first != nil {
		panic(g.first)
	}
}

// fxAll: await all(a, b): every result, in order (here as a list of the shared type, or each awaited).
func fxAwaitAll(ts ...fxWaiter) {
	for _, t := range ts {
		t.fxWait()
		if f := t.fxFailure(); f != nil {
			panic(f)
		}
	}
}

func fxSleep(d FxDuration) {
	if d > 0 {
		time.Sleep(time.Duration(float64(d) * float64(time.Second)))
	}
}

// ---------------------------------------------------------------------------
// Channels
// ---------------------------------------------------------------------------

var (
	fxChanMu   sync.Mutex
	fxChanCond = sync.NewCond(&fxChanMu)
	fxTickOnce sync.Once
)

// fxChanWait: wait for any channel to change (and wake up now and then, for `after` cases).
func fxChanWait() {
	fxTickOnce.Do(func() {
		go func() {
			for {
				time.Sleep(5 * time.Millisecond)
				fxChanCond.Broadcast()
			}
		}()
	})
	fxChanCond.Wait()
}

type FxChan[T any] struct {
	capacity int
	items    []T
	closed   bool
	sent     int
	taken    int
}

func fxNewChan[T any](capacity int64) *FxChan[T] { return &FxChan[T]{capacity: int(capacity)} }

func (c *FxChan[T]) room() int {
	if c.capacity < 1 {
		return 1
	}
	return c.capacity
}

func (c *FxChan[T]) Send(v T) {
	fxChanMu.Lock()
	defer fxChanMu.Unlock()
	for !c.closed && len(c.items) >= c.room() {
		fxChanWait()
	}
	if c.closed {
		panic(&FxPanic{Msg: "a value was sent on a closed channel"})
	}
	c.items = append(c.items, v)
	c.sent++
	mine := c.sent
	fxChanCond.Broadcast()
	if c.capacity == 0 { // unbuffered: wait until it's taken
		for c.taken < mine && !c.closed {
			fxChanWait()
		}
	}
}

func (c *FxChan[T]) take() T {
	v := c.items[0]
	c.items = c.items[1:]
	c.taken++
	fxChanCond.Broadcast()
	return v
}

// Recv: the next value; ok is false once the channel is closed and empty.
func (c *FxChan[T]) Recv() (T, bool) {
	fxChanMu.Lock()
	defer fxChanMu.Unlock()
	for len(c.items) == 0 && !c.closed {
		fxChanWait()
	}
	if len(c.items) > 0 {
		return c.take(), true
	}
	var zero T
	return zero, false
}

func (c *FxChan[T]) Receive() FxMaybe[T] {
	v, ok := c.Recv()
	if !ok {
		return FxMaybe[T]{}
	}
	return fxSome(v)
}

func (c *FxChan[T]) Close() {
	fxChanMu.Lock()
	c.closed = true
	fxChanCond.Broadcast()
	fxChanMu.Unlock()
}

func (c *FxChan[T]) IsClosed() bool {
	fxChanMu.Lock()
	defer fxChanMu.Unlock()
	return c.closed
}

// select: each case is tried in order under the channel lock.
type fxSelectCase struct {
	try   func() (bool, bool) // (ready, usable): ready runs the case's channel part
	after float64             // seconds, for `after` cases (-1 otherwise)
}

func fxRecvCase[T any](c *FxChan[T], skipClosed bool, got *FxMaybe[T]) fxSelectCase {
	return fxSelectCase{after: -1, try: func() (bool, bool) {
		if len(c.items) > 0 {
			*got = fxSome(c.take())
			return true, true
		}
		if c.closed {
			if skipClosed {
				return false, false
			}
			*got = FxMaybe[T]{}
			return true, true
		}
		return false, true
	}}
}

func fxSendCase[T any](c *FxChan[T], v T) fxSelectCase {
	return fxSelectCase{after: -1, try: func() (bool, bool) {
		if c.closed {
			panic(&FxPanic{Msg: "a value was sent on a closed channel"})
		}
		if len(c.items) < c.room() {
			c.items = append(c.items, v)
			c.sent++
			fxChanCond.Broadcast()
			return true, true
		}
		return false, true
	}}
}

func fxAfterCase(d FxDuration) fxSelectCase { return fxSelectCase{after: float64(d)} }

// fxSelect: the index of the case that ran, or -1 for default.
func fxSelect(hasDefault bool, cases ...fxSelectCase) int {
	start := time.Now()
	fxChanMu.Lock()
	defer fxChanMu.Unlock()
	for {
		usable := false
		for i, c := range cases {
			if c.after >= 0 {
				if time.Since(start).Seconds() >= c.after {
					return i
				}
				usable = true
				continue
			}
			ready, ok := c.try()
			if ready {
				return i
			}
			usable = usable || ok
		}
		if hasDefault {
			return -1
		}
		if !usable {
			panic(&FxPanic{Msg: "select can never finish: every channel it waits on is closed"})
		}
		fxChanWait()
	}
}

// ---------------------------------------------------------------------------
// atomic<T>, locked<T>
// ---------------------------------------------------------------------------

type FxAtomic[T any] struct {
	mu sync.Mutex
	v  T
}

func fxNewAtomic[T any](v T) *FxAtomic[T] { return &FxAtomic[T]{v: v} }

func (a *FxAtomic[T]) Get() T {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.v
}

func (a *FxAtomic[T]) Set(v T) {
	a.mu.Lock()
	a.v = v
	a.mu.Unlock()
}

func (a *FxAtomic[T]) Update(fn func(T) T) T {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.v = fn(a.v)
	return a.v
}

func (a *FxAtomic[T]) fxShow() string { return fxShow(a.Get()) }

type FxLocked[T any] struct {
	mu sync.Mutex
	v  T
}

func fxNewLocked[T any](v T) *FxLocked[T] { return &FxLocked[T]{v: v} }
func (l *FxLocked[T]) fxShow() string     { return fxShow(l.v) }

// fxFirstDone: the index of the first task to finish (any(...)).
func fxFirstDone(ws ...fxWaiter) int {
	for {
		for i, w := range ws {
			if w.fxIsDone() {
				return i
			}
		}
		time.Sleep(time.Millisecond)
	}
}
