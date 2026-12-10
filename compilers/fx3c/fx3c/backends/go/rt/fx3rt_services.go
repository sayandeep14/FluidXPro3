// fx3 runtime for Go: services (Syntax/classes.fx3 7b). The program's one object of each service class,
// made on first use with what its fields need.

package main

import "sync"

var (
	fxServiceMu      sync.Mutex
	fxServices       = map[string]any{}
	fxServiceMakers  = map[string]func() any{}
	fxServiceOrder   []string
	fxServiceMaking  []string
)

func fxRegisterService(name string, make func() any) {
	fxServiceMakers[name] = make
	fxServiceOrder = append(fxServiceOrder, name)
}

func fxGetService(name string) any {
	fxServiceMu.Lock()
	if s, ok := fxServices[name]; ok {
		fxServiceMu.Unlock()
		return s
	}
	for i, n := range fxServiceMaking {
		if n == name {
			loop := append(append([]string{}, fxServiceMaking[i:]...), name)
			fxServiceMu.Unlock()
			fxPanicf("services need each other in a circle: %s", joinArrow(loop))
		}
	}
	make, ok := fxServiceMakers[name]
	if !ok {
		fxServiceMu.Unlock()
		fxPanicf("nothing makes %s: it needs @service or a @provides function", name)
	}
	fxServiceMaking = append(fxServiceMaking, name)
	fxServiceMu.Unlock()
	obj := make()
	fxServiceMu.Lock()
	fxServiceMaking = fxServiceMaking[:len(fxServiceMaking)-1]
	fxServices[name] = obj
	fxServiceMu.Unlock()
	return obj
}

func joinArrow(xs []string) string {
	out := ""
	for i, x := range xs {
		if i > 0 {
			out += " -> "
		}
		out += x
	}
	return out
}

// fxStartServices: before main, every service, so one that can't start stops the program first.
func fxStartServices() {
	for _, n := range fxServiceOrder {
		fxGetService(n)
	}
}
