// fx3 runtime for Go: the standard library (Syntax/stdlib.fx3): Math, Random, Time, Env, Log, File, Path, Csv.
// The functions are named <Module>_<name>; they behave like fx3std.py, the reference.

package main

import (
	"encoding/csv"
	"errors"
	"io/fs"
	"math"
	"math/rand"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"sync"
	"time"
)

// ---------------------------------------------------------------------------
// Math
// ---------------------------------------------------------------------------

var (
	Math_pi  = math.Pi
	Math_e   = math.E
	Math_tau = 2 * math.Pi
	Math_inf = math.Inf(1)
)

func Math_sqrt(x float64) float64 {
	if x < 0 {
		fxPanicNow("sqrt of a negative number (" + fxFloat(x) + ")")
	}
	return math.Sqrt(x)
}

func Math_pow(b, e float64) float64 {
	r := math.Pow(b, e)
	if r != r && b == b && e == e {
		fxPanicNow("pow(" + fxFloat(b) + ", " + fxFloat(e) + ") has no real result")
	}
	return r
}

func fxPositive(x float64, name string) {
	if x <= 0 {
		fxPanicNow(name + " of " + fxFloat(x) + " (it must be more than 0)")
	}
}

func Math_log(x float64) float64   { fxPositive(x, "log"); return math.Log(x) }
func Math_log10(x float64) float64 { fxPositive(x, "log10"); return math.Log10(x) }
func Math_log2(x float64) float64  { fxPositive(x, "log2"); return math.Log2(x) }
func Math_exp(x float64) float64   { return math.Exp(x) }
func Math_sin(x float64) float64   { return math.Sin(x) }
func Math_cos(x float64) float64   { return math.Cos(x) }
func Math_tan(x float64) float64   { return math.Tan(x) }
func Math_atan(x float64) float64  { return math.Atan(x) }
func Math_atan2(y, x float64) float64 {
	return math.Atan2(y, x)
}
func Math_hypot(a, b float64) float64 { return math.Hypot(a, b) }

func Math_asin(x float64) float64 {
	if x < -1 || x > 1 {
		fxPanicNow("asin of " + fxFloat(x) + " (it must be between -1 and 1)")
	}
	return math.Asin(x)
}

func Math_acos(x float64) float64 {
	if x < -1 || x > 1 {
		fxPanicNow("acos of " + fxFloat(x) + " (it must be between -1 and 1)")
	}
	return math.Acos(x)
}

func Math_clamp(v, lo, hi any) any {
	if fxCmp(lo, hi) > 0 {
		fxPanicNow("clamp: low (" + fxShow(lo) + ") is more than high (" + fxShow(hi) + ")")
	}
	if fxCmp(v, lo) < 0 {
		return lo
	}
	if fxCmp(v, hi) > 0 {
		return hi
	}
	return v
}

func Math_lerp(a, b, t float64) float64 { return a + (b-a)*t }

func Math_gcd(a, b int64) int64 {
	a, b = fxAbs(a), fxAbs(b)
	for b != 0 {
		a, b = b, a%b
	}
	return a
}

func Math_lcm(a, b int64) int64 {
	if a == 0 || b == 0 {
		return 0
	}
	return fxAbs(fxMul(a, b)) / Math_gcd(a, b)
}

func Math_isPrime(n int64) bool {
	if n < 2 {
		return false
	}
	if n%2 == 0 {
		return n == 2
	}
	for k := int64(3); k*k <= n; k += 2 {
		if n%k == 0 {
			return false
		}
	}
	return true
}

func Math_factorial(n int64) int64 {
	if n < 0 {
		fxPanicNow("factorial of a negative number")
	}
	r := int64(1)
	for k := int64(2); k <= n; k++ {
		r = fxMul(r, k)
	}
	return r
}

// ---------------------------------------------------------------------------
// Random (Random.seed makes it repeatable on this target; the numbers differ between targets)
// ---------------------------------------------------------------------------

var (
	fxRandMu sync.Mutex
	fxRand   = rand.New(rand.NewSource(time.Now().UnixNano()))
)

func Random_seed(n int64) {
	fxRandMu.Lock()
	fxRand = rand.New(rand.NewSource(n))
	fxRandMu.Unlock()
}

func Random_int(lo, hi int64) int64 {
	if lo > hi {
		fxPanicf("Random.int: low (%d) is more than high (%d)", lo, hi)
	}
	fxRandMu.Lock()
	defer fxRandMu.Unlock()
	return lo + fxRand.Int63n(hi-lo+1)
}

func Random_float() float64 {
	fxRandMu.Lock()
	defer fxRandMu.Unlock()
	return fxRand.Float64()
}

func Random_chance(p float64) bool { return Random_float() < p }

func Random_pick(items any) any {
	var pool []any
	switch v := items.(type) {
	case fxAnyEntrieser:
		pool, _ = v.fxAnyEntries()
	case fxAnyItemser:
		pool = v.fxAnyItems()
	}
	if len(pool) == 0 {
		fxPanicNow("Random.pick from an empty collection")
	}
	fxRandMu.Lock()
	defer fxRandMu.Unlock()
	return pool[fxRand.Intn(len(pool))]
}

type fxShuffler interface{ fxShuffle(r *rand.Rand) }

func (l *FxList[T]) fxShuffle(r *rand.Rand) {
	r.Shuffle(len(l.a), func(i, j int) { l.a[i], l.a[j] = l.a[j], l.a[i] })
}

func Random_shuffle(items any) {
	if s, ok := items.(fxShuffler); ok {
		fxRandMu.Lock()
		s.fxShuffle(fxRand)
		fxRandMu.Unlock()
	}
}

// ---------------------------------------------------------------------------
// Time: a date and time without a time zone (like Python's naive datetime)
// ---------------------------------------------------------------------------

type FxTime struct{ t time.Time }

func fxNaive(t time.Time) FxTime {
	return FxTime{time.Date(t.Year(), t.Month(), t.Day(), t.Hour(), t.Minute(), t.Second(),
		t.Nanosecond()/1e6*1e6, time.UTC)}
}

func Time_now() FxTime   { return fxNaive(time.Now()) }
func Time_today() FxTime { return Time_date(Time_now()) }

func Time_of(y, mo, d, h, mi, s int64) FxTime {
	t := time.Date(int(y), time.Month(mo), int(d), int(h), int(mi), int(s), 0, time.UTC)
	if int64(t.Year()) != y || int64(t.Month()) != mo || int64(t.Day()) != d || int64(t.Hour()) != h ||
		int64(t.Minute()) != mi || int64(t.Second()) != s {
		panic(fxNew_ValueError("not a real date/time: " + fxShow(y) + "-" + fxShow(mo) + "-" + fxShow(d)))
	}
	return FxTime{t}
}

var fxTimeTokens = regexp.MustCompile(`YYYY|MMMM|MMM|MM|DD|dddd|ddd|HH|mm|ss`)

var fxGoLayout = map[string]string{"YYYY": "2006", "MMMM": "January", "MMM": "Jan", "MM": "01", "DD": "02",
	"dddd": "Monday", "ddd": "Mon", "HH": "15", "mm": "04", "ss": "05"}

func Time_format(t FxTime, pattern string) string {
	if pattern == "" {
		pattern = "YYYY-MM-DD HH:mm:ss"
	}
	return fxTimeTokens.ReplaceAllStringFunc(pattern, func(tok string) string { return t.t.Format(fxGoLayout[tok]) })
}

func Time_parse(text, format string) FxTime {
	if format == "" {
		format = "YYYY-MM-DD"
	}
	layout := fxTimeTokens.ReplaceAllStringFunc(format, func(tok string) string { return fxGoLayout[tok] })
	t, err := time.Parse(layout, strings.TrimSpace(text))
	if err != nil {
		panic(fxNew_ParseError("'" + text + "' doesn't match the format " + format))
	}
	return FxTime{t}
}

func Time_since(start FxTime) FxDuration     { return FxDuration(Time_now().t.Sub(start.t).Seconds()) }
func Time_year(t FxTime) int64               { return int64(t.t.Year()) }
func Time_month(t FxTime) int64              { return int64(t.t.Month()) }
func Time_day(t FxTime) int64                { return int64(t.t.Day()) }
func Time_hour(t FxTime) int64               { return int64(t.t.Hour()) }
func Time_minute(t FxTime) int64             { return int64(t.t.Minute()) }
func Time_second(t FxTime) int64             { return int64(t.t.Second()) }
func Time_weekdayName(t FxTime) string       { return t.t.Weekday().String() }
func Time_monthName(t FxTime) string         { return t.t.Month().String() }
func Time_isBefore(t, o FxTime) bool         { return t.t.Before(o.t) }
func Time_isAfter(t, o FxTime) bool          { return t.t.After(o.t) }
func Time_diff(t, o FxTime) FxDuration       { return FxDuration(t.t.Sub(o.t).Seconds()) }
func Time_toString(t FxTime) string          { return t.String() }
func Time_plus(t FxTime, d FxDuration) FxTime {
	return FxTime{t.t.Add(time.Duration(float64(d) * float64(time.Second)))}
}
func Time_minus(t FxTime, d FxDuration) FxTime { return Time_plus(t, -d) }

func Time_weekday(t FxTime) int64 {
	w := int64(t.t.Weekday())
	if w == 0 {
		return 7
	}
	return w
}

func Time_date(t FxTime) FxTime {
	return FxTime{time.Date(t.t.Year(), t.t.Month(), t.t.Day(), 0, 0, 0, 0, time.UTC)}
}

func (t FxTime) String() string {
	if t.t.Hour() == 0 && t.t.Minute() == 0 && t.t.Second() == 0 && t.t.Nanosecond() == 0 {
		return t.t.Format("2006-01-02")
	}
	return t.t.Format("2006-01-02 15:04:05")
}

func (t FxTime) fxShow() string        { return t.String() }
func (t FxTime) fxEqual(o any) bool    { ot, ok := o.(FxTime); return ok && t.t.Equal(ot.t) }
func (t FxTime) fxCompare(o any) int   { ot := o.(FxTime); return fxCmp3(t.t.Before(ot.t), t.t.After(ot.t)) }
func (t FxTime) fxKey() any            { return t.t.UnixNano() }

// ---------------------------------------------------------------------------
// Env and Log
// ---------------------------------------------------------------------------

var fxSecretName = regexp.MustCompile(`(?i)KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASS\b|PWD|CREDENTIAL|PRIVATE|AUTH|COOKIE|SESSION`)

func Env_get(name string) FxMaybe[string] {
	v := os.Getenv(name)
	if v == "" {
		return FxMaybe[string]{}
	}
	if fxSecretName.MatchString(name) {
		fxAddSecret(v)
	}
	return fxSome(v)
}

func Env_require(name string) string {
	v := Env_get(name)
	if !v.Ok {
		panic(fxNew_ValueError("the environment variable " + name + " is not set (add it to secrets.env)"))
	}
	return v.V
}

func Env_has(name string) bool { return Env_get(name).Ok }

func Env_args() *FxList[string] {
	out := fxListOf[string]()
	for _, a := range os.Args[1:] {
		if a != "--fx3-test" {
			out.Add(a)
		}
	}
	return out
}

func Env_platform() string {
	switch runtime.GOOS {
	case "darwin":
		return "macos"
	}
	return runtime.GOOS
}

var (
	fxLogLevels = map[string]int{"debug": 10, "info": 20, "warn": 30, "error": 40}
	fxLogLevel  = 20
	fxLogMu     sync.Mutex
)

func fxLog(level, msg string) {
	if fxLogLevels[level] < fxLogLevel {
		return
	}
	stamp := time.Now().Format("2006-01-02 15:04:05")
	fxLogMu.Lock()
	os.Stderr.WriteString(stamp + " " + fxPad(strings.ToUpper(level), " ", '<', 5) + " " + fxMask(msg) + "\n")
	fxLogMu.Unlock()
}

func Log_debug(m string) { fxLog("debug", m) }
func Log_info(m string)  { fxLog("info", m) }
func Log_warn(m string)  { fxLog("warn", m) }
func Log_error(m string) { fxLog("error", m) }
func Log_level(name string) {
	n, ok := fxLogLevels[name]
	if !ok {
		fxPanicNow("Log.level: unknown level '" + name + "' (use debug, info, warn or error)")
	}
	fxLogLevel = n
}

// ---------------------------------------------------------------------------
// File and Path
// ---------------------------------------------------------------------------

func fxIOError(err error, path string) any {
	switch {
	case errors.Is(err, fs.ErrNotExist):
		return fxNew_FileNotFound("no such file or folder: " + path)
	case errors.Is(err, fs.ErrPermission):
		return fxNew_PermissionDenied("not allowed to use " + path)
	}
	if st, e := os.Stat(path); e == nil && st.IsDir() {
		return fxNew_IOError(path + " is a folder, not a file")
	}
	return fxNew_IOError(path + ": " + err.Error())
}

func File_read(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		panic(fxIOError(err, path))
	}
	return string(b)
}

func File_readLines(path string) *FxList[string] { return fx_string_lines(File_read(path)) }

func File_write(path, text string) {
	if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
		panic(fxIOError(err, path))
	}
}

func File_writeLines(path string, lines *FxList[string]) {
	var b strings.Builder
	for _, l := range lines.a {
		b.WriteString(l + "\n")
	}
	File_write(path, b.String())
}

func File_append(path, text string) {
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		panic(fxIOError(err, path))
	}
	defer f.Close()
	if _, err := f.WriteString(text); err != nil {
		panic(fxIOError(err, path))
	}
}

func File_exists(path string) bool { _, err := os.Stat(path); return err == nil }

func File_delete(path string) {
	if err := os.Remove(path); err != nil {
		panic(fxIOError(err, path))
	}
}

func File_copy(src, dst string) { File_write(dst, File_read(src)) }

func File_move(src, dst string) {
	if err := os.Rename(src, dst); err != nil {
		panic(fxIOError(err, src))
	}
}

func File_size(path string) int64 {
	st, err := os.Stat(path)
	if err != nil {
		panic(fxIOError(err, path))
	}
	return st.Size()
}

func Path_join(parts *FxList[string]) string {
	if parts.Len() == 0 {
		return ""
	}
	return filepath.Join(parts.a...)
}

func Path_name(p string) string { return filepath.Base(p) }
func Path_ext(p string) string  { return strings.TrimPrefix(filepath.Ext(p), ".") }
func Path_stem(p string) string { b := filepath.Base(p); return strings.TrimSuffix(b, filepath.Ext(b)) }
func Path_parent(p string) string {
	return filepath.Dir(p)
}
func Path_absolute(p string) string { a, _ := filepath.Abs(p); return a }
func Path_cwd() string              { d, _ := os.Getwd(); return d }
func Path_isDir(p string) bool      { st, err := os.Stat(p); return err == nil && st.IsDir() }
func Path_isFile(p string) bool     { st, err := os.Stat(p); return err == nil && st.Mode().IsRegular() }

func Path_listDir(dir string) *FxList[string] {
	if dir == "" {
		dir = "."
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		panic(fxIOError(err, dir))
	}
	names := []string{}
	for _, e := range entries {
		names = append(names, e.Name())
	}
	sort.Strings(names)
	return fxListFrom(names)
}

func Path_walk(dir string) *FxList[string] {
	if dir == "" {
		dir = "."
	}
	if !Path_isDir(dir) {
		panic(fxNew_FileNotFound("no such folder: " + dir))
	}
	out := []string{}
	filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
		if err == nil && !d.IsDir() {
			rel, _ := filepath.Rel(dir, p)
			out = append(out, rel)
		}
		return nil
	})
	sort.Strings(out)
	return fxListFrom(out)
}

func Path_makeDir(p string) {
	if err := os.MkdirAll(p, 0o755); err != nil {
		panic(fxIOError(err, p))
	}
}

// ---------------------------------------------------------------------------
// Csv: a header row, then one map per row
// ---------------------------------------------------------------------------

func Csv_parse(text string) *FxList[*FxMap[string, string]] {
	r := csv.NewReader(strings.NewReader(text))
	r.FieldsPerRecord = -1
	records, err := r.ReadAll()
	if err != nil {
		panic(fxNew_FormatError("not valid CSV: " + err.Error()))
	}
	out := fxListOf[*FxMap[string, string]]()
	if len(records) == 0 {
		return out
	}
	head := records[0]
	for n, rec := range records[1:] {
		if len(rec) > len(head) {
			panic(fxNew_FormatError("row " + fxShow(int64(n+2)) + " has more values than there are columns"))
		}
		m := fxEmptyMap[string, string]()
		for i, h := range head {
			v := ""
			if i < len(rec) {
				v = rec[i]
			}
			m.Put(h, v)
		}
		out.Add(m)
	}
	return out
}

func Csv_read(path string) *FxList[*FxMap[string, string]] { return Csv_parse(File_read(path)) }

func Csv_stringify(rows *FxList[*FxMap[string, string]]) string {
	cols := []string{}
	seen := map[string]bool{}
	for _, r := range rows.a {
		for _, k := range r.ks {
			if !seen[k] {
				seen[k] = true
				cols = append(cols, k)
			}
		}
	}
	var b strings.Builder
	w := csv.NewWriter(&b)
	w.Write(cols)
	for _, r := range rows.a {
		rec := make([]string, len(cols))
		for i, c := range cols {
			rec[i] = r.GetOr(c, "")
		}
		w.Write(rec)
	}
	w.Flush()
	return b.String()
}

func Csv_write(path string, rows *FxList[*FxMap[string, string]]) { File_write(path, Csv_stringify(rows)) }
