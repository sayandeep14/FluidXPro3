// fx3 runtime for Go: the core (Syntax/targets.fx3 section 2). Generated programs are package main,
// and this file is copied next to them. Names starting with fx / Fx belong to the runtime.

package main

import (
	"fmt"
	"math"
	"os"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
)

// ---------------------------------------------------------------------------
// Panics, failures, exit (targets.fx3 2g)
// ---------------------------------------------------------------------------

// FxPanic is a bug in the program: it stops the program (exit code 101). `catch` never catches it.
type FxPanic struct {
	Msg   string
	Where string
}

func (p *FxPanic) Error() string { return p.Msg }

type fxExit struct{ code int }

func fxPanicNow(msg string) { panic(&FxPanic{Msg: msg}) }

func fxPanicf(format string, args ...any) { panic(&FxPanic{Msg: fmt.Sprintf(format, args...)}) }

func fxEnsure(cond bool, msg string) {
	if !cond {
		panic(&FxPanic{Msg: msg})
	}
}

func fxExitNow(code int64) { panic(&fxExit{int(code)}) }

// fxFailure: what `catch` can catch: an fx3 error object, or TaskPanicked.
func fxIsFailure(r any) bool {
	switch r.(type) {
	case Error_I, *TaskPanicked:
		return true
	}
	return false
}

// fxWhere: the innermost .fx3 position on the current stack (the generated code carries //line directives).
func fxWhere() string {
	pcs := make([]uintptr, 64)
	n := runtime.Callers(2, pcs)
	frames := runtime.CallersFrames(pcs[:n])
	for {
		f, more := frames.Next()
		if strings.HasSuffix(f.File, ".fx3") {
			return fmt.Sprintf("%s:%d", f.File, f.Line)
		}
		if !more {
			return ""
		}
	}
}

// fxLocate turns whatever was recovered into a located panic (or leaves failures and exits alone).
func fxLocate(r any) any {
	switch v := r.(type) {
	case *FxPanic:
		if v.Where == "" {
			v.Where = fxWhere()
		}
		return v
	case *fxExit:
		return v
	case Error_I, *TaskPanicked:
		return v
	case runtime.Error:
		msg := v.Error()
		switch {
		case strings.Contains(msg, "index out of range"):
			msg = "index out of range"
		case strings.Contains(msg, "divide by zero"):
			msg = "division by zero"
		case strings.Contains(msg, "nil pointer"):
			msg = "a value was used before it was set"
		}
		return &FxPanic{Msg: msg, Where: fxWhere()}
	case error:
		return &FxPanic{Msg: v.Error(), Where: fxWhere()}
	}
	return &FxPanic{Msg: fmt.Sprint(r), Where: fxWhere()}
}

// fxTry runs a try body. A failure is returned for the catches; anything else goes on up.
func fxTry(body func() int) (ctl int, failure any) {
	defer func() {
		if r := recover(); r != nil {
			if fxIsFailure(r) {
				failure = r
				return
			}
			panic(fxLocate(r))
		}
	}()
	return body(), nil
}

func fxFailureText(r any) string {
	switch e := r.(type) {
	case Error_I:
		return fxErrString(e)
	case *TaskPanicked:
		return "a task panicked: " + e.message
	}
	return fmt.Sprint(r)
}

func fxErrString(e Error_I) string {
	if m := e.fxError().message; m != "" {
		return e.fxName() + ": " + m
	}
	return e.fxName()
}

// fxPanicMessage: the text after "panic: " for anything that stops the program.
func fxPanicMessage(r any) string {
	switch v := r.(type) {
	case *FxPanic:
		return v.Msg
	case *TaskPanicked:
		return "a task panicked: " + v.message
	case Error_I:
		return "unhandled failure: " + fxErrString(v)
	}
	return fmt.Sprint(r)
}

func fxWhereOf(r any) string {
	if p, ok := r.(*FxPanic); ok && p.Where != "" {
		return "  (" + p.Where + ")"
	}
	if w := fxWhere(); w != "" {
		return "  (" + w + ")"
	}
	return ""
}

type fxTest struct {
	name string
	fn   func()
}

var fxStdoutLock sync.Mutex

func fxOut(s string) {
	fxStdoutLock.Lock()
	os.Stdout.WriteString(s)
	fxStdoutLock.Unlock()
}

// fxRun: the program's main. Top-level statements, then @entry main (or the tests with --fx3-test).
func fxRun(init func(), entry func(), tests []fxTest) {
	code := fxRunGuarded(func() {
		init()
		for _, a := range os.Args[1:] {
			if a == "--fx3-test" {
				fxRunTests(tests)
				return
			}
		}
		fxStartServices()
		if entry != nil {
			entry()
		}
	})
	os.Exit(code)
}

func fxRunGuarded(fn func()) (code int) {
	defer func() {
		if r := recover(); r != nil {
			r = fxLocate(r)
			if e, ok := r.(*fxExit); ok {
				code = e.code
				return
			}
			os.Stderr.WriteString("panic: " + fxMask(fxPanicMessage(r)) + fxWhereOf(r) + "\n")
			code = 101
		}
	}()
	fn()
	return 0
}

func fxRunTests(tests []fxTest) {
	passed, failed := 0, 0
	for _, t := range tests {
		msg := ""
		func() {
			defer func() {
				if r := recover(); r != nil {
					r = fxLocate(r)
					if e, ok := r.(*fxExit); ok {
						panic(e)
					}
					msg = fxPanicMessage(r) + fxWhereOf(r)
				}
			}()
			t.fn()
		}()
		if msg == "" {
			passed++
			fxOut("  ok    " + t.name + "\n")
		} else {
			failed++
			fxOut("  FAIL  " + t.name + ": " + fxMask(msg) + "\n")
		}
	}
	fxOut(fmt.Sprintf("%d passed, %d failed\n", passed, failed))
	if failed > 0 {
		panic(&fxExit{1})
	}
}

func fxExpectEqual(actual, expected any, label string) {
	if !fxEq(actual, expected) {
		fxPanicNow(label + "expected " + fxRepr(expected) + ", got " + fxRepr(actual))
	}
}

// ---------------------------------------------------------------------------
// Secrets never print
// ---------------------------------------------------------------------------

var fxSecrets []string

func fxAddSecret(v string) {
	if len(v) >= 6 {
		fxSecrets = append(fxSecrets, v)
		sort.Slice(fxSecrets, func(i, j int) bool { return len(fxSecrets[i]) > len(fxSecrets[j]) })
	}
}

func fxMask(s string) string {
	for _, sec := range fxSecrets {
		s = strings.ReplaceAll(s, sec, "****")
	}
	return s
}

// ---------------------------------------------------------------------------
// Integers: 64-bit, overflow is a panic, floor division (targets.fx3 2a)
// ---------------------------------------------------------------------------

type fxInt interface {
	~int | ~int8 | ~int16 | ~int32 | ~int64 | ~uint8 | ~uint16 | ~uint32 | ~uint64
}

type fxNum interface {
	fxInt | ~float32 | ~float64
}

func fxOverflow(op string, a, b any, kind string) {
	fxPanicf("integer overflow: %v %s %v doesn't fit in %s", a, op, b, kind)
}

func fxAdd(a, b int64) int64 {
	c := a + b
	if (c > a) != (b > 0) {
		fxOverflow("+", a, b, "int (64-bit)")
	}
	return c
}

func fxSub(a, b int64) int64 {
	c := a - b
	if (c < a) != (b > 0) {
		fxOverflow("-", a, b, "int (64-bit)")
	}
	return c
}

func fxMul(a, b int64) int64 {
	if a == 0 || b == 0 {
		return 0
	}
	c := a * b
	if c/b != a || (a == -1 && b == math.MinInt64) || (b == -1 && a == math.MinInt64) {
		fxOverflow("*", a, b, "int (64-bit)")
	}
	return c
}

func fxNeg(a int64) int64 {
	if a == math.MinInt64 {
		fxPanicf("integer overflow: -(%d) doesn't fit in int (64-bit)", a)
	}
	return -a
}

func fxFloorDiv(a, b int64) int64 {
	if b == 0 {
		fxPanicNow("division by zero")
	}
	if a == math.MinInt64 && b == -1 {
		fxOverflow("~/", a, b, "int (64-bit)")
	}
	q := a / b
	if (a%b != 0) && ((a < 0) != (b < 0)) {
		q--
	}
	return q
}

func fxMod(a, b int64) int64 {
	if b == 0 {
		fxPanicNow("division by zero (in %)")
	}
	if b == -1 {
		return 0
	}
	m := a % b
	if m != 0 && ((m < 0) != (b < 0)) {
		m += b
	}
	return m
}

func fxPowInt(a, b int64) int64 {
	if b < 0 {
		fxPanicNow("a negative power of an int: use a float")
	}
	r := int64(1)
	for i := int64(0); i < b; i++ {
		r = fxMul(r, a)
	}
	return r
}

func fxDivInt(a, b int64) float64 {
	if b == 0 {
		fxPanicNow("division by zero")
	}
	return float64(a) / float64(b)
}

func fxDivFloat(a, b float64) float64 {
	if b == 0 {
		if a == 0 || a != a {
			return math.NaN()
		}
		if (a < 0) != math.Signbit(b) {
			return math.Inf(-1)
		}
		return math.Inf(1)
	}
	return a / b
}

func fxFloorDivFloat(a, b float64) float64 {
	if b == 0 {
		if a == 0 {
			return math.NaN()
		}
		return math.Copysign(math.Inf(1), a)
	}
	return math.Floor(a / b)
}

func fxModFloat(a, b float64) float64 {
	if b == 0 {
		return math.NaN()
	}
	m := math.Mod(a, b)
	if m != 0 && ((m < 0) != (b < 0)) {
		m += b
	}
	return m
}

// Other int sizes: computed in 64 bits (or unsigned 64), then checked to fit.
func fxIntRange(kind string) (int64, uint64, bool) {
	switch kind {
	case "i8":
		return math.MinInt8, math.MaxInt8, true
	case "i16":
		return math.MinInt16, math.MaxInt16, true
	case "i32":
		return math.MinInt32, math.MaxInt32, true
	case "u8":
		return 0, math.MaxUint8, false
	case "u16":
		return 0, math.MaxUint16, false
	case "u32":
		return 0, math.MaxUint32, false
	case "u64":
		return 0, math.MaxUint64, false
	}
	return math.MinInt64, math.MaxInt64, true
}

func fxFitInt(x int64, kind string) int64 {
	lo, hi, _ := fxIntRange(kind)
	if x < lo || (x >= 0 && uint64(x) > hi) {
		fxPanicf("integer overflow: %d doesn't fit in %s (%d to %d)", x, kind, lo, hi)
	}
	return x
}

func fxArith[T fxInt](op string, a, b T, kind string) T {
	if kind == "u64" {
		x, y := uint64(a), uint64(b)
		var r uint64
		switch op {
		case "+":
			r = x + y
			if r < x {
				fxOverflow(op, x, y, kind)
			}
		case "-":
			if y > x {
				fxOverflow(op, x, y, kind)
			}
			r = x - y
		case "*":
			if x != 0 && (x*y)/x != y {
				fxOverflow(op, x, y, kind)
			}
			r = x * y
		case "~/":
			if y == 0 {
				fxPanicNow("division by zero")
			}
			r = x / y
		case "%":
			if y == 0 {
				fxPanicNow("division by zero (in %)")
			}
			r = x % y
		}
		return T(r)
	}
	x, y := int64(a), int64(b)
	var r int64
	switch op {
	case "+":
		r = fxAdd(x, y)
	case "-":
		r = fxSub(x, y)
	case "*":
		r = fxMul(x, y)
	case "~/":
		r = fxFloorDiv(x, y)
	case "%":
		r = fxMod(x, y)
	case "**":
		r = fxPowInt(x, y)
	}
	return T(fxFitInt(r, kind))
}

// Casts (operators.fx3): `as` checked, `as?` none when it doesn't fit, `as!` wraps.
func fxFloatToInt(f float64, kind string) int64 {
	if f != f || math.IsInf(f, 0) || f >= 9.223372036854775807e18 || f < -9.223372036854775808e18 {
		fxPanicf("can't convert %s to %s", fxFloat(f), kind)
	}
	return fxFitInt(int64(f), kind)
}

func fxTryCast[T any](fn func() T) (out FxMaybe[T]) {
	defer func() {
		if r := recover(); r != nil {
			if _, ok := r.(*FxPanic); ok {
				out = FxMaybe[T]{}
				return
			}
			panic(r)
		}
	}()
	return fxSome(fn())
}

func fxRound(x float64) int64 {
	r := math.Floor(math.Abs(x) + 0.5)
	if x < 0 {
		r = -r
	}
	return fxFloatToInt(r, "int")
}

func fxRoundTo(x float64, digits int64) float64 {
	f := math.Pow(10, float64(digits))
	r := math.Floor(math.Abs(x)*f+0.5) / f
	if x < 0 {
		r = -r
	}
	return r
}

func fxAbs[T fxNum](x T) T {
	if x < 0 {
		var z T
		if any(x) == any(int64(math.MinInt64)) {
			fxPanicNow("integer overflow: abs of the smallest int")
		}
		return z - x
	}
	return x
}

func fxInRange[T fxNum](x, lo, hi T, name string) T {
	if x < lo || x > hi {
		fxPanicf("%s = %s is outside @range(%s, %s)", name, fxShow(x), fxShow(lo), fxShow(hi))
	}
	return x
}

// ---------------------------------------------------------------------------
// Printing (targets.fx3 2b)
// ---------------------------------------------------------------------------

// fxShower: values that print themselves (collections, maybe, tuples, enums, classes).
type fxShower interface{ fxShow() string }

// fxFloat: the shortest text that reads back as the same number, with .0 for whole numbers, and Python's
// switch to exponents (1e+16, 2.5e-07).
func fxFloat(f float64) string {
	if f != f {
		return "nan"
	}
	if math.IsInf(f, 1) {
		return "inf"
	}
	if math.IsInf(f, -1) {
		return "-inf"
	}
	if f == 0 {
		if math.Signbit(f) {
			return "-0.0"
		}
		return "0.0"
	}
	s := strconv.FormatFloat(f, 'e', -1, 64) // d.ddde±XX
	neg := strings.HasPrefix(s, "-")
	s = strings.TrimPrefix(s, "-")
	epos := strings.IndexByte(s, 'e')
	mant, exp := s[:epos], s[epos+1:]
	e, _ := strconv.Atoi(exp)
	digits := strings.Replace(mant, ".", "", 1)
	sign := ""
	if neg {
		sign = "-"
	}
	if e < -4 || e >= 16 {
		m := digits[:1]
		if len(digits) > 1 {
			m += "." + digits[1:]
		}
		es := "+"
		if e < 0 {
			es = "-"
			e = -e
		}
		return fmt.Sprintf("%s%se%s%02d", sign, m, es, e)
	}
	if e < 0 {
		return sign + "0." + strings.Repeat("0", -e-1) + digits
	}
	if len(digits) <= e+1 {
		return sign + digits + strings.Repeat("0", e+1-len(digits)) + ".0"
	}
	return sign + digits[:e+1] + "." + digits[e+1:]
}

// fxShow: how print() shows a value.
func fxShow(x any) string {
	switch v := x.(type) {
	case nil:
		return "none"
	case string:
		return v
	case FxChar:
		return string(rune(v))
	}
	return fxShowAny(x, false)
}

// fxRepr: how a value shows inside a collection (strings and chars quoted).
func fxRepr(x any) string {
	switch v := x.(type) {
	case string:
		return fxQuote(v)
	case FxChar:
		return fxQuote(string(rune(v)))
	}
	return fxShowAny(x, true)
}

func fxQuote(s string) string { return `"` + strings.ReplaceAll(s, `"`, `\"`) + `"` }

func fxShowAny(x any, nested bool) string {
	switch v := x.(type) {
	case nil:
		return "none"
	case bool:
		if v {
			return "true"
		}
		return "false"
	case string:
		if nested {
			return fxQuote(v)
		}
		return v
	case FxChar:
		if nested {
			return fxQuote(string(rune(v)))
		}
		return string(rune(v))
	case int:
		return strconv.Itoa(v)
	case int64:
		return strconv.FormatInt(v, 10)
	case int8, int16, int32, uint8, uint16, uint32, uint64:
		return fmt.Sprint(v)
	case float64:
		return fxFloat(v)
	case float32:
		return fxFloat(float64(v))
	case FxDuration:
		return fxShowDuration(float64(v))
	case fxShower:
		return v.fxShow()
	case error:
		return v.Error()
	}
	return fmt.Sprint(x)
}

func fxPrintSep(sep, end string, values ...any) {
	parts := make([]string, len(values))
	for i, v := range values {
		parts[i] = fxShow(v)
	}
	fxOut(fxMask(strings.Join(parts, sep)) + end)
}

func fxPrint(values ...any) {
	parts := make([]string, len(values))
	for i, v := range values {
		parts[i] = fxShow(v)
	}
	fxOut(fxMask(strings.Join(parts, " ")) + "\n")
}

// ---------------------------------------------------------------------------
// f-string format specs: [[fill]align][sign][0][width][,][.precision][type] (strings.fx3)
// ---------------------------------------------------------------------------

func fxFmt(x any, spec string) string {
	if spec == "" {
		return fxShow(x)
	}
	fill, align := " ", byte(0)
	i := 0
	if len(spec) >= 2 && strings.ContainsRune("<>^=", rune(spec[1])) {
		fill, align, i = spec[:1], spec[1], 2
	} else if len(spec) >= 1 && strings.ContainsRune("<>^=", rune(spec[0])) {
		align, i = spec[0], 1
	}
	sign := byte('-')
	if i < len(spec) && (spec[i] == '+' || spec[i] == ' ') {
		sign = spec[i]
		i++
	}
	zero := false
	if i < len(spec) && spec[i] == '0' {
		zero = true
		i++
	}
	width := 0
	for i < len(spec) && spec[i] >= '0' && spec[i] <= '9' {
		width = width*10 + int(spec[i]-'0')
		i++
	}
	comma := false
	if i < len(spec) && (spec[i] == ',' || spec[i] == '_') {
		comma = true
		i++
	}
	prec := -1
	if i < len(spec) && spec[i] == '.' {
		i++
		prec = 0
		for i < len(spec) && spec[i] >= '0' && spec[i] <= '9' {
			prec = prec*10 + int(spec[i]-'0')
			i++
		}
	}
	typ := byte(0)
	if i < len(spec) {
		typ = spec[i]
	}
	var body string
	neg := false
	switch v := fxToNumber(x).(type) {
	case int64:
		if typ == 'f' || typ == 'e' || typ == '%' || typ == 'g' || (prec >= 0 && typ == 0) {
			body, neg = fxFmtFloat(float64(v), typ, prec)
		} else {
			if v < 0 {
				neg = true
				v = -v
			}
			switch typ {
			case 'x':
				body = strconv.FormatInt(v, 16)
			case 'X':
				body = strings.ToUpper(strconv.FormatInt(v, 16))
			case 'b':
				body = strconv.FormatInt(v, 2)
			case 'o':
				body = strconv.FormatInt(v, 8)
			default:
				body = strconv.FormatInt(v, 10)
			}
		}
	case float64:
		body, neg = fxFmtFloat(v, typ, prec)
	default:
		s := fxShow(x)
		if prec >= 0 && len([]rune(s)) > prec {
			s = string([]rune(s)[:prec])
		}
		if align == 0 {
			align = '<'
		}
		return fxPad(s, fill, align, width)
	}
	if comma {
		body = fxGroup(body)
	}
	pre := ""
	if neg {
		pre = "-"
	} else if sign == '+' {
		pre = "+"
	} else if sign == ' ' {
		pre = " "
	}
	if zero && align == 0 {
		for len([]rune(pre+body)) < width {
			body = "0" + body
		}
		return pre + body
	}
	if align == 0 {
		align = '>'
	}
	if align == '=' {
		for len([]rune(pre+body)) < width {
			body = fill + body
		}
		return pre + body
	}
	return fxPad(pre+body, fill, align, width)
}

func fxToNumber(x any) any {
	switch v := x.(type) {
	case int64:
		return v
	case int:
		return int64(v)
	case int8:
		return int64(v)
	case int16:
		return int64(v)
	case int32:
		return int64(v)
	case uint8:
		return int64(v)
	case uint16:
		return int64(v)
	case uint32:
		return int64(v)
	case uint64:
		return int64(v)
	case float64:
		return v
	case float32:
		return float64(v)
	}
	return x
}

func fxFmtFloat(f float64, typ byte, prec int) (string, bool) {
	neg := f < 0 || (f == 0 && math.Signbit(f))
	f = math.Abs(f)
	if prec < 0 {
		prec = 6
	}
	switch typ {
	case '%':
		return strconv.FormatFloat(f*100, 'f', prec, 64) + "%", neg
	case 'e':
		s := strconv.FormatFloat(f, 'e', prec, 64)
		return s, neg
	case 'g':
		return strconv.FormatFloat(f, 'g', prec, 64), neg
	}
	return strconv.FormatFloat(f, 'f', prec, 64), neg
}

func fxGroup(s string) string {
	intPart, rest := s, ""
	if k := strings.IndexAny(s, ".e%"); k >= 0 {
		intPart, rest = s[:k], s[k:]
	}
	var b strings.Builder
	for i, c := range intPart {
		if i > 0 && (len(intPart)-i)%3 == 0 {
			b.WriteByte(',')
		}
		b.WriteRune(c)
	}
	return b.String() + rest
}

func fxPad(s, fill string, align byte, width int) string {
	n := len([]rune(s))
	if n >= width {
		return s
	}
	gap := width - n
	switch align {
	case '<':
		return s + strings.Repeat(fill, gap)
	case '^':
		left := gap / 2
		return strings.Repeat(fill, left) + s + strings.Repeat(fill, gap-left)
	}
	return strings.Repeat(fill, gap) + s
}

// `{x:%}` without a precision: like Python's {x * 100:g}%
func fxPercent(x float64) string {
	return strconv.FormatFloat(x*100, 'g', -1, 64) + "%"
}

// ---------------------------------------------------------------------------
// Durations: seconds as a float (500ms, 2s, 1m 30s, 1d 12h)
// ---------------------------------------------------------------------------

type FxDuration float64

// FxChar: a character (Unicode code point). Not rune: rune is int32, which is fx3's i32.
type FxChar rune

// fxWrap: `x as! T`, wrapping around (two's complement), at run time.
func fxWrap[T fxInt](x int64) T { return T(x) }

func fxG(f float64) string { return strconv.FormatFloat(f, 'g', -1, 64) }

func fxShowDuration(s float64) string {
	sign := ""
	if s < 0 {
		sign = "-"
		s = -s
	}
	if s < 1 {
		return sign + fxG(s*1000) + "ms"
	}
	if s < 60 {
		return sign + fxG(s) + "s"
	}
	var parts []string
	for _, u := range []struct {
		name string
		size float64
	}{{"d", 86400}, {"h", 3600}, {"m", 60}} {
		if s >= u.size {
			n := math.Floor(s / u.size)
			parts = append(parts, fmt.Sprintf("%d%s", int64(n), u.name))
			s -= n * u.size
		}
	}
	if s != 0 {
		parts = append(parts, fxG(s)+"s")
	}
	return sign + strings.Join(parts, " ")
}

// ---------------------------------------------------------------------------
// Copies, equality, ordering (memory.fx3, operators.fx3)
// ---------------------------------------------------------------------------

type fxCopier interface{ fxCopyAny() any }

// fxCopy: value semantics. Collections and @value objects are copied (deeply); everything else is shared.
func fxCopy[T any](x T) T {
	if c, ok := any(x).(fxCopier); ok {
		if r, ok := c.fxCopyAny().(T); ok {
			return r
		}
	}
	return x
}

type fxEqualer interface{ fxEqual(other any) bool }

func fxEq(a, b any) bool {
	if a == nil || b == nil {
		return fxIsNone(a) && fxIsNone(b)
	}
	if ea, ok := a.(fxEqualer); ok {
		return ea.fxEqual(b)
	}
	if eb, ok := b.(fxEqualer); ok {
		return eb.fxEqual(a)
	}
	na, nb := fxToNumber(a), fxToNumber(b)
	if fa, ok := na.(float64); ok {
		if ib, ok := nb.(int64); ok {
			return fa == float64(ib)
		}
	}
	if ia, ok := na.(int64); ok {
		if fb, ok := nb.(float64); ok {
			return float64(ia) == fb
		}
	}
	defer func() { recover() }() // uncomparable values: not equal
	return na == nb
}

type fxMaybeLike interface{ fxIsNone() bool }

func fxIsNone(x any) bool {
	if x == nil {
		return true
	}
	if m, ok := x.(fxMaybeLike); ok {
		return m.fxIsNone()
	}
	return false
}

type fxOrderer interface{ fxCompare(other any) int }

// fxCmp orders two values of the same fx3 type: numbers, strings (by code point), chars, bools,
// ordered enums, tuples and lists (element by element), @derive(order) objects.
func fxCmp(a, b any) int {
	if oa, ok := a.(fxOrderer); ok {
		return oa.fxCompare(b)
	}
	na, nb := fxToNumber(a), fxToNumber(b)
	switch x := na.(type) {
	case int64:
		switch y := nb.(type) {
		case int64:
			return fxCmp3(x < y, x > y)
		case float64:
			return fxCmp3(float64(x) < y, float64(x) > y)
		}
	case float64:
		switch y := nb.(type) {
		case int64:
			return fxCmp3(x < float64(y), x > float64(y))
		case float64:
			return fxCmp3(x < y, x > y)
		}
	case string:
		y, _ := nb.(string)
		return strings.Compare(x, y)
	case FxChar:
		y, _ := nb.(FxChar)
		return fxCmp3(x < y, x > y)
	case bool:
		y, _ := nb.(bool)
		return fxCmp3(!x && y, x && !y)
	case FxDuration:
		y, _ := nb.(FxDuration)
		return fxCmp3(x < y, x > y)
	}
	fxPanicf("can't order %s and %s", fxRepr(a), fxRepr(b))
	return 0
}

func fxCmp3(lt, gt bool) int {
	if lt {
		return -1
	}
	if gt {
		return 1
	}
	return 0
}

// fxKey: a comparable stand-in for a value, used by maps and sets (insertion-ordered: targets.fx3 2d).
func fxKey(x any) any {
	switch v := x.(type) {
	case nil, bool, string, FxChar, int64, int, int8, int16, int32, uint8, uint16, uint32, uint64, float64, FxDuration:
		return v
	case fxKeyer:
		return v.fxKey()
	}
	if fxComparable(x) {
		return x
	}
	return "\x00" + fxRepr(x)
}

type fxKeyer interface{ fxKey() any }

func fxComparable(x any) (ok bool) {
	defer func() {
		if recover() != nil {
			ok = false
		}
	}()
	m := map[any]bool{}
	m[x] = true
	return true
}

// ---------------------------------------------------------------------------
// maybe<T>, result<T>, tuples
// ---------------------------------------------------------------------------

type FxMaybe[T any] struct {
	V  T
	Ok bool
}

func fxSome[T any](v T) FxMaybe[T] { return FxMaybe[T]{v, true} }

func (m FxMaybe[T]) fxIsNone() bool { return !m.Ok }

func (m FxMaybe[T]) fxShow() string {
	if !m.Ok {
		return "none"
	}
	return fxShowAny(m.V, false)
}

func (m FxMaybe[T]) fxEqual(o any) bool {
	if fxIsNone(o) {
		return !m.Ok
	}
	if !m.Ok {
		return false
	}
	if om, ok := o.(FxMaybe[T]); ok {
		return fxEq(m.V, om.V)
	}
	return fxEq(m.V, o)
}

func (m FxMaybe[T]) fxKey() any {
	if !m.Ok {
		return nil
	}
	return fxKey(m.V)
}

func (m FxMaybe[T]) fxCopyAny() any {
	if m.Ok {
		m.V = fxCopy(m.V)
	}
	return m
}

func (m FxMaybe[T]) Or(d T) T {
	if m.Ok {
		return m.V
	}
	return d
}

func (m FxMaybe[T]) OrElse(d func() T) T {
	if m.Ok {
		return m.V
	}
	return d()
}

func (m FxMaybe[T]) Unwrap(msg string) T {
	if !m.Ok {
		if msg == "" {
			msg = "unwrap() on none"
		}
		fxPanicNow(msg)
	}
	return m.V
}

// fxMaybeOr: `a ?? b` where b is itself maybe.
func fxMaybeOr[T any](a FxMaybe[T], b func() FxMaybe[T]) FxMaybe[T] {
	if a.Ok {
		return a
	}
	return b()
}

func fxSafe[T, U any](m FxMaybe[T], f func(T) U) FxMaybe[U] {
	if !m.Ok {
		return FxMaybe[U]{}
	}
	return fxSome(f(m.V))
}

func fxSafeFlat[T, U any](m FxMaybe[T], f func(T) FxMaybe[U]) FxMaybe[U] {
	if !m.Ok {
		return FxMaybe[U]{}
	}
	return f(m.V)
}

type FxResult[T any] struct {
	value T
	err   Error_I
}

func (r *FxResult[T]) isOk() bool    { return r.err == nil }
func (r *FxResult[T]) isError() bool { return r.err != nil }
func (r *FxResult[T]) Value() T {
	if r.err != nil {
		fxPanicNow("the value of a failed result: " + fxErrString(r.err))
	}
	return r.value
}
func (r *FxResult[T]) Err() Error_I {
	if r.err == nil {
		fxPanicNow("the error of a result that succeeded")
	}
	return r.err
}
func (r *FxResult[T]) Or(d T) T {
	if r.err == nil {
		return r.value
	}
	return d
}
func (r *FxResult[T]) Unwrap(msg string) T {
	if r.err != nil {
		if msg == "" {
			msg = "unwrap() on a failed result: " + fxErrString(r.err)
		}
		fxPanicNow(msg)
	}
	return r.value
}
func (r *FxResult[T]) fxShow() string {
	if r.err == nil {
		return "ok(" + fxShow(r.value) + ")"
	}
	return "error(" + fxErrString(r.err) + ")"
}

// fxCapture: `result<T> r = call;`
func fxCapture[T any](fn func() T) (out *FxResult[T]) {
	defer func() {
		if r := recover(); r != nil {
			if e, ok := r.(Error_I); ok {
				out = &FxResult[T]{err: e}
				return
			}
			panic(r)
		}
	}()
	return &FxResult[T]{value: fn()}
}

// fxOrElse: `call ?? default` on a call that can fail.
func fxOrElse[T any](fn func() T, d func() T) (out T) {
	failed := false
	func() {
		defer func() {
			if r := recover(); r != nil {
				if _, ok := r.(Error_I); ok {
					failed = true
					return
				}
				panic(r)
			}
		}()
		out = fn()
	}()
	if failed {
		return d()
	}
	return out
}

type FxTuple1[A any] struct{ A A }

func (t FxTuple1[A]) fxItems() []any          { return []any{t.A} }
func (t FxTuple1[A]) fxShow() string          { return fxShowTuple(t.fxItems()) }
func (t FxTuple1[A]) fxEqual(o any) bool      { return fxItemsEqual(t.fxItems(), o) }
func (t FxTuple1[A]) fxCompare(o any) int     { return fxItemsCompare(t.fxItems(), o) }
func (t FxTuple1[A]) fxCopyAny() any          { return FxTuple1[A]{fxCopy(t.A)} }

type FxTuple2[A, B any] struct {
	A A
	B B
}
type FxTuple3[A, B, C any] struct {
	A A
	B B
	C C
}
type FxTuple4[A, B, C, D any] struct {
	A A
	B B
	C C
	D D
}
type FxTuple5[A, B, C, D, E any] struct {
	A A
	B B
	C C
	D D
	E E
}

func (t FxTuple2[A, B]) fxItems() []any          { return []any{t.A, t.B} }
func (t FxTuple3[A, B, C]) fxItems() []any       { return []any{t.A, t.B, t.C} }
func (t FxTuple4[A, B, C, D]) fxItems() []any    { return []any{t.A, t.B, t.C, t.D} }
func (t FxTuple5[A, B, C, D, E]) fxItems() []any { return []any{t.A, t.B, t.C, t.D, t.E} }
func (t FxTuple2[A, B]) fxShow() string          { return fxShowTuple(t.fxItems()) }
func (t FxTuple3[A, B, C]) fxShow() string       { return fxShowTuple(t.fxItems()) }
func (t FxTuple4[A, B, C, D]) fxShow() string    { return fxShowTuple(t.fxItems()) }
func (t FxTuple5[A, B, C, D, E]) fxShow() string { return fxShowTuple(t.fxItems()) }
func (t FxTuple2[A, B]) fxEqual(o any) bool       { return fxItemsEqual(t.fxItems(), o) }
func (t FxTuple3[A, B, C]) fxEqual(o any) bool    { return fxItemsEqual(t.fxItems(), o) }
func (t FxTuple4[A, B, C, D]) fxEqual(o any) bool { return fxItemsEqual(t.fxItems(), o) }
func (t FxTuple5[A, B, C, D, E]) fxEqual(o any) bool {
	return fxItemsEqual(t.fxItems(), o)
}
func (t FxTuple2[A, B]) fxCompare(o any) int       { return fxItemsCompare(t.fxItems(), o) }
func (t FxTuple3[A, B, C]) fxCompare(o any) int    { return fxItemsCompare(t.fxItems(), o) }
func (t FxTuple4[A, B, C, D]) fxCompare(o any) int { return fxItemsCompare(t.fxItems(), o) }
func (t FxTuple5[A, B, C, D, E]) fxCompare(o any) int {
	return fxItemsCompare(t.fxItems(), o)
}
func (t FxTuple2[A, B]) fxKey() any { return "\x00" + fxShowTuple(t.fxItems()) }
func (t FxTuple3[A, B, C]) fxKey() any {
	return "\x00" + fxShowTuple(t.fxItems())
}
func (t FxTuple2[A, B]) fxCopyAny() any { return FxTuple2[A, B]{fxCopy(t.A), fxCopy(t.B)} }
func (t FxTuple3[A, B, C]) fxCopyAny() any {
	return FxTuple3[A, B, C]{fxCopy(t.A), fxCopy(t.B), fxCopy(t.C)}
}

type fxItemser interface{ fxItems() []any }

func fxShowTuple(items []any) string {
	parts := make([]string, len(items))
	for i, v := range items {
		parts[i] = fxRepr(v)
	}
	if len(items) == 1 {
		return "(" + parts[0] + ",)"
	}
	return "(" + strings.Join(parts, ", ") + ")"
}

func fxItemsEqual(a []any, o any) bool {
	ot, ok := o.(fxItemser)
	if !ok {
		return false
	}
	b := ot.fxItems()
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if !fxEq(a[i], b[i]) {
			return false
		}
	}
	return true
}

func fxItemsCompare(a []any, o any) int {
	ot, ok := o.(fxItemser)
	if !ok {
		fxPanicNow("can't order these values")
	}
	b := ot.fxItems()
	for i := 0; i < len(a) && i < len(b); i++ {
		if c := fxCmp(a[i], b[i]); c != 0 {
			return c
		}
	}
	return fxCmp3(len(a) < len(b), len(a) > len(b))
}

// ---------------------------------------------------------------------------
// Ranges
// ---------------------------------------------------------------------------

type FxRange struct {
	Start, End, Step int64
	Inclusive        bool
}

func fxRangeOf(start, end int64, inclusive bool, step int64) FxRange {
	if step == 0 {
		fxPanicNow("a range step can't be 0")
	}
	return FxRange{start, end, step, inclusive}
}

func (r FxRange) Values() []int64 {
	var out []int64
	if r.Step > 0 {
		for i := r.Start; i < r.End || (r.Inclusive && i == r.End); i += r.Step {
			out = append(out, i)
		}
	} else {
		for i := r.Start; i > r.End || (r.Inclusive && i == r.End); i += r.Step {
			out = append(out, i)
		}
	}
	return out
}

func (r FxRange) Contains(x int64) bool {
	for _, v := range r.Values() {
		if v == x {
			return true
		}
	}
	return false
}

func (r FxRange) fxShow() string {
	op := ".."
	if r.Inclusive {
		op = "..="
	}
	return fmt.Sprintf("%d%s%d", r.Start, op, r.End)
}

// fxIf: a conditional expression whose branches are already values (no side effects to order).
func fxIf[T any](c bool, a, b T) T {
	if c {
		return a
	}
	return b
}

func fxFloor(x float64) int64       { return fxFloatToInt(math.Floor(x), "int") }
func fxCeil(x float64) int64        { return fxFloatToInt(math.Ceil(x), "int") }
func fxPow(a, b float64) float64    { return math.Pow(a, b) }
func fxNaN() float64                { return math.NaN() }
func fxInf(sign int) float64        { return math.Inf(sign) }

func fxInput(prompt string) string {
	fxOut(prompt)
	var b []byte
	one := make([]byte, 1)
	for {
		n, err := os.Stdin.Read(one)
		if n == 0 || err != nil || one[0] == '\n' {
			break
		}
		b = append(b, one[0])
	}
	return strings.TrimRight(string(b), "\r")
}

// fxArithAny: arithmetic on a generic number (T in function[<T>|<T>] @generic(T: number)), decided at run time.
func fxArithAny[T any](op string, a, b T) T {
	switch x := any(a).(type) {
	case int64:
		y := any(b).(int64)
		switch op {
		case "+":
			return any(fxAdd(x, y)).(T)
		case "-":
			return any(fxSub(x, y)).(T)
		case "*":
			return any(fxMul(x, y)).(T)
		case "~/":
			return any(fxFloorDiv(x, y)).(T)
		case "%":
			return any(fxMod(x, y)).(T)
		case "**":
			return any(fxPowInt(x, y)).(T)
		}
	case float64:
		y := any(b).(float64)
		switch op {
		case "+":
			return any(x + y).(T)
		case "-":
			return any(x - y).(T)
		case "*":
			return any(x * y).(T)
		case "~/":
			return any(fxFloorDivFloat(x, y)).(T)
		case "%":
			return any(fxModFloat(x, y)).(T)
		case "**":
			return any(math.Pow(x, y)).(T)
		}
	case string:
		if op == "+" {
			return any(x + any(b).(string)).(T)
		}
	}
	fxPanicf("can't use %s on %s", op, fxRepr(a))
	return a
}

func fxExitProcess(code int) { os.Exit(code) }

// FxMemo: the cache of a @memo function (its results, by arguments).
type FxMemo struct {
	mu sync.Mutex
	m  map[any]any
}

func fxMemoKey(args ...any) any {
	if len(args) == 1 {
		return fxKey(args[0])
	}
	parts := make([]string, len(args))
	for i, a := range args {
		parts[i] = fxRepr(a)
	}
	return "\x00" + strings.Join(parts, "\x00")
}

func fxMemoGet(c *FxMemo, key any) (any, bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	v, ok := c.m[key]
	return v, ok
}

func fxMemoPut(c *FxMemo, key any, v any) {
	c.mu.Lock()
	if c.m == nil {
		c.m = map[any]any{}
	}
	c.m[key] = v
	c.mu.Unlock()
}
