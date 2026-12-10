// fx3 runtime for Go: Json, @derive(json) and field constraints (Syntax/stdlib.fx3, classes.fx3 7c).
// A Json value holds plain values: nil, bool, int64, float64, string, []any, *fxJObj (keys in order).

package main

import (
	"fmt"
	"math"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"unicode/utf8"
)

type fxJObj struct {
	keys []string
	vals map[string]any
}

func (o *fxJObj) set(k string, v any) {
	if _, ok := o.vals[k]; !ok {
		o.keys = append(o.keys, k)
	}
	o.vals[k] = v
}

type FxJson struct{ v any }

func (j *FxJson) fxShow() string      { return fxJsonEncode(j.v, false) }
func (j *FxJson) fxEqual(o any) bool  { oj, ok := o.(*FxJson); return ok && j.fxShow() == oj.fxShow() }
func (j *FxJson) fxKey() any          { return "\x00json" + j.fxShow() }

// ---------------------------------------------------------------------------
// fx3 values -> plain JSON values
// ---------------------------------------------------------------------------

type fxAnyItemser interface{ fxAnyItems() []any }
type fxAnyEntrieser interface{ fxAnyEntries() ([]any, []any) }
type fxJsonFielder interface{ fxJsonFields() ([]string, []any) }
type fxMaybeValue interface{ fxAny() any }
type fxEnumNamer interface{ fxEnumName() string }

func (l *FxList[T]) fxAnyItems() []any {
	out := make([]any, len(l.a))
	for i, v := range l.a {
		out[i] = v
	}
	return out
}

func (s *FxSet[T]) fxAnyItems() []any {
	items := s.a
	if s.unordered {
		items = append([]T{}, s.a...)
		fxSortSlice(items, nil, false)
	}
	out := make([]any, len(items))
	for i, v := range items {
		out[i] = v
	}
	return out
}

func (m *FxMap[K, V]) fxAnyEntries() ([]any, []any) {
	ks, vs := make([]any, len(m.ks)), make([]any, len(m.vs))
	for i := range m.ks {
		ks[i], vs[i] = m.ks[i], m.vs[i]
	}
	return ks, vs
}

func (m FxMaybe[T]) fxAny() any {
	if !m.Ok {
		return nil
	}
	return m.V
}

func fxJsonPlain(x any) any {
	switch v := x.(type) {
	case nil:
		return nil
	case *FxJson:
		return v.v
	case bool, string:
		return v
	case FxChar:
		return string(rune(v))
	case float64:
		if v != v || math.IsInf(v, 0) {
			return nil
		}
		return v
	case float32:
		return fxJsonPlain(float64(v))
	case FxDuration:
		return float64(v)
	case FxTime:
		return v.String()
	case Error_I:
		o := &fxJObj{vals: map[string]any{}}
		o.set("error", v.fxName())
		o.set("message", v.fxError().message)
		return o
	case fxMaybeValue:
		return fxJsonPlain(v.fxAny())
	case fxAnyItemser:
		items := v.fxAnyItems()
		out := make([]any, len(items))
		for i, it := range items {
			out[i] = fxJsonPlain(it)
		}
		return out
	case fxItemser:
		items := v.fxItems()
		out := make([]any, len(items))
		for i, it := range items {
			out[i] = fxJsonPlain(it)
		}
		return out
	case fxAnyEntrieser:
		ks, vs := v.fxAnyEntries()
		o := &fxJObj{vals: map[string]any{}}
		for i := range ks {
			o.set(fxShow(ks[i]), fxJsonPlain(vs[i]))
		}
		return o
	case fxJsonFielder:
		names, vals := v.fxJsonFields()
		o := &fxJObj{vals: map[string]any{}}
		for i := range names {
			o.set(names[i], fxJsonPlain(vals[i]))
		}
		return o
	case fxEnumNamer:
		return v.fxEnumName()
	}
	if n, ok := fxToNumber(x).(int64); ok {
		return n
	}
	return fxShow(x)
}

// ---------------------------------------------------------------------------
// Encoding (compact like Python's separators=(",", ":"); pretty with indent 2)
// ---------------------------------------------------------------------------

func fxJsonString(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range s {
		switch r {
		case '"':
			b.WriteString(`\"`)
		case '\\':
			b.WriteString(`\\`)
		case '\n':
			b.WriteString(`\n`)
		case '\r':
			b.WriteString(`\r`)
		case '\t':
			b.WriteString(`\t`)
		case '\b':
			b.WriteString(`\b`)
		case '\f':
			b.WriteString(`\f`)
		default:
			if r < 0x20 {
				fmt.Fprintf(&b, `\u%04x`, r)
			} else {
				b.WriteRune(r)
			}
		}
	}
	b.WriteByte('"')
	return b.String()
}

func fxJsonEncode(v any, pretty bool) string {
	var b strings.Builder
	fxJsonWrite(&b, v, pretty, "")
	return b.String()
}

func fxJsonWrite(b *strings.Builder, v any, pretty bool, indent string) {
	inner := indent + "  "
	switch x := v.(type) {
	case nil:
		b.WriteString("null")
	case bool:
		if x {
			b.WriteString("true")
		} else {
			b.WriteString("false")
		}
	case int64:
		b.WriteString(strconv.FormatInt(x, 10))
	case float64:
		if x != x || math.IsInf(x, 0) {
			b.WriteString("null")
		} else {
			b.WriteString(fxFloat(x))
		}
	case string:
		b.WriteString(fxJsonString(x))
	case []any:
		if len(x) == 0 {
			b.WriteString("[]")
			return
		}
		b.WriteByte('[')
		for i, it := range x {
			if i > 0 {
				b.WriteByte(',')
			}
			if pretty {
				b.WriteString("\n" + inner)
			}
			fxJsonWrite(b, it, pretty, inner)
		}
		if pretty {
			b.WriteString("\n" + indent)
		}
		b.WriteByte(']')
	case *fxJObj:
		if len(x.keys) == 0 {
			b.WriteString("{}")
			return
		}
		b.WriteByte('{')
		for i, k := range x.keys {
			if i > 0 {
				b.WriteByte(',')
			}
			if pretty {
				b.WriteString("\n" + inner)
			}
			b.WriteString(fxJsonString(k))
			if pretty {
				b.WriteString(": ")
			} else {
				b.WriteByte(':')
			}
			fxJsonWrite(b, x.vals[k], pretty, inner)
		}
		if pretty {
			b.WriteString("\n" + indent)
		}
		b.WriteByte('}')
	default:
		b.WriteString(fxJsonString(fxShow(x)))
	}
}

// ---------------------------------------------------------------------------
// Parsing (keeps key order; whole numbers are ints)
// ---------------------------------------------------------------------------

type fxJsonParser struct {
	s   string
	pos int
}

func (p *fxJsonParser) fail(msg string) {
	panic(fxNew_FormatError("not valid JSON: " + msg + fmt.Sprintf(" (at character %d)", p.pos+1)))
}

func (p *fxJsonParser) ws() {
	for p.pos < len(p.s) && strings.IndexByte(" \t\r\n", p.s[p.pos]) >= 0 {
		p.pos++
	}
}

func (p *fxJsonParser) value() any {
	p.ws()
	if p.pos >= len(p.s) {
		p.fail("unexpected end")
	}
	switch c := p.s[p.pos]; {
	case c == '{':
		p.pos++
		o := &fxJObj{vals: map[string]any{}}
		p.ws()
		if p.pos < len(p.s) && p.s[p.pos] == '}' {
			p.pos++
			return o
		}
		for {
			p.ws()
			if p.pos >= len(p.s) || p.s[p.pos] != '"' {
				p.fail("expected a key in quotes")
			}
			k := p.str()
			p.ws()
			if p.pos >= len(p.s) || p.s[p.pos] != ':' {
				p.fail("expected ':'")
			}
			p.pos++
			o.set(k, p.value())
			p.ws()
			if p.pos < len(p.s) && p.s[p.pos] == ',' {
				p.pos++
				continue
			}
			if p.pos < len(p.s) && p.s[p.pos] == '}' {
				p.pos++
				return o
			}
			p.fail("expected ',' or '}'")
		}
	case c == '[':
		p.pos++
		out := []any{}
		p.ws()
		if p.pos < len(p.s) && p.s[p.pos] == ']' {
			p.pos++
			return out
		}
		for {
			out = append(out, p.value())
			p.ws()
			if p.pos < len(p.s) && p.s[p.pos] == ',' {
				p.pos++
				continue
			}
			if p.pos < len(p.s) && p.s[p.pos] == ']' {
				p.pos++
				return out
			}
			p.fail("expected ',' or ']'")
		}
	case c == '"':
		return p.str()
	case strings.HasPrefix(p.s[p.pos:], "true"):
		p.pos += 4
		return true
	case strings.HasPrefix(p.s[p.pos:], "false"):
		p.pos += 5
		return false
	case strings.HasPrefix(p.s[p.pos:], "null"):
		p.pos += 4
		return nil
	case c == '-' || (c >= '0' && c <= '9'):
		start := p.pos
		isFloat := false
		for p.pos < len(p.s) && strings.IndexByte("+-0123456789.eE", p.s[p.pos]) >= 0 {
			if strings.IndexByte(".eE", p.s[p.pos]) >= 0 {
				isFloat = true
			}
			p.pos++
		}
		text := p.s[start:p.pos]
		if !isFloat {
			if n, err := strconv.ParseInt(text, 10, 64); err == nil {
				return n
			}
		}
		f, err := strconv.ParseFloat(text, 64)
		if err != nil {
			p.fail("bad number " + text)
		}
		return f
	}
	p.fail("unexpected character")
	return nil
}

func (p *fxJsonParser) str() string {
	p.pos++ // opening quote
	var b strings.Builder
	for p.pos < len(p.s) {
		c := p.s[p.pos]
		switch {
		case c == '"':
			p.pos++
			return b.String()
		case c == '\\':
			if p.pos+1 >= len(p.s) {
				p.fail("unfinished escape")
			}
			e := p.s[p.pos+1]
			p.pos += 2
			switch e {
			case 'n':
				b.WriteByte('\n')
			case 't':
				b.WriteByte('\t')
			case 'r':
				b.WriteByte('\r')
			case 'b':
				b.WriteByte('\b')
			case 'f':
				b.WriteByte('\f')
			case 'u':
				if p.pos+4 > len(p.s) {
					p.fail("bad \\u escape")
				}
				n, err := strconv.ParseUint(p.s[p.pos:p.pos+4], 16, 32)
				if err != nil {
					p.fail("bad \\u escape")
				}
				p.pos += 4
				r := rune(n)
				if r >= 0xD800 && r < 0xDC00 && strings.HasPrefix(p.s[p.pos:], `\u`) && p.pos+6 <= len(p.s) {
					if lo, err := strconv.ParseUint(p.s[p.pos+2:p.pos+6], 16, 32); err == nil && lo >= 0xDC00 && lo < 0xE000 {
						r = (r-0xD800)<<10 + (rune(lo) - 0xDC00) + 0x10000
						p.pos += 6
					}
				}
				b.WriteRune(r)
			default:
				b.WriteByte(e)
			}
		case c < 0x20:
			p.fail("control character in a string")
		default:
			r, size := utf8.DecodeRuneInString(p.s[p.pos:])
			b.WriteRune(r)
			p.pos += size
		}
	}
	p.fail("unfinished string")
	return ""
}

// ---------------------------------------------------------------------------
// The Json module
// ---------------------------------------------------------------------------

func Json_parse(text string) *FxJson {
	p := &fxJsonParser{s: text}
	v := p.value()
	p.ws()
	if p.pos != len(p.s) {
		p.fail("extra text after the value")
	}
	return &FxJson{v}
}

func Json_stringify(value any, pretty bool) string { return fxJsonEncode(fxJsonPlain(value), pretty) }
func Json_of(value any) *FxJson                    { return &FxJson{fxJsonPlain(value)} }

func Json_get(j *FxJson, key string) *FxJson {
	if o, ok := j.v.(*fxJObj); ok {
		return &FxJson{o.vals[key]}
	}
	return &FxJson{nil}
}

func Json_at(j *FxJson, i int64) *FxJson {
	if l, ok := j.v.([]any); ok {
		if i < 0 {
			i += int64(len(l))
		}
		if i >= 0 && i < int64(len(l)) {
			return &FxJson{l[i]}
		}
	}
	return &FxJson{nil}
}

func Json_has(j *FxJson, key string) bool {
	o, ok := j.v.(*fxJObj)
	if !ok {
		return false
	}
	_, has := o.vals[key]
	return has
}

func Json_keys(j *FxJson) *FxList[string] {
	if o, ok := j.v.(*fxJObj); ok {
		return fxListOf(o.keys...)
	}
	return fxListOf[string]()
}

func Json_size(j *FxJson) int64 {
	switch v := j.v.(type) {
	case []any:
		return int64(len(v))
	case *fxJObj:
		return int64(len(v.keys))
	case string:
		return fxStrLen(v)
	}
	return 0
}

func Json_isNull(j *FxJson) bool   { return j.v == nil }
func Json_isString(j *FxJson) bool { _, ok := j.v.(string); return ok }
func Json_isBool(j *FxJson) bool   { _, ok := j.v.(bool); return ok }
func Json_isList(j *FxJson) bool   { _, ok := j.v.([]any); return ok }
func Json_isObject(j *FxJson) bool { _, ok := j.v.(*fxJObj); return ok }
func Json_isNumber(j *FxJson) bool {
	switch j.v.(type) {
	case int64, float64:
		return true
	}
	return false
}

func Json_asString(j *FxJson) FxMaybe[string] {
	if s, ok := j.v.(string); ok {
		return fxSome(s)
	}
	return FxMaybe[string]{}
}

func Json_asInt(j *FxJson) FxMaybe[int64] {
	switch v := j.v.(type) {
	case int64:
		return fxSome(v)
	case float64:
		if v == math.Trunc(v) && !math.IsInf(v, 0) {
			return fxSome(int64(v))
		}
	}
	return FxMaybe[int64]{}
}

func Json_asFloat(j *FxJson) FxMaybe[float64] {
	switch v := j.v.(type) {
	case int64:
		return fxSome(float64(v))
	case float64:
		return fxSome(v)
	}
	return FxMaybe[float64]{}
}

func Json_asBool(j *FxJson) FxMaybe[bool] {
	if b, ok := j.v.(bool); ok {
		return fxSome(b)
	}
	return FxMaybe[bool]{}
}

func Json_asList(j *FxJson) *FxList[*FxJson] {
	out := fxListOf[*FxJson]()
	if l, ok := j.v.([]any); ok {
		for _, x := range l {
			out.Add(&FxJson{x})
		}
	}
	return out
}

func Json_toString(j *FxJson) string { return j.fxShow() }

// ---------------------------------------------------------------------------
// @derive(json): fromJson reads every field and reports all the problems together
// ---------------------------------------------------------------------------

type fxJR[T any] func(v any, key string, p *FxMap[string, string]) (T, bool)

func fxJBad(p *FxMap[string, string], key, msg string) {
	if !p.Has(key) {
		p.Put(key, msg)
	}
}

func fxJInt(v any, key string, p *FxMap[string, string]) (int64, bool) {
	if n, ok := v.(int64); ok {
		return n, true
	}
	fxJBad(p, key, "must be a whole number")
	return 0, false
}

func fxJFloat(v any, key string, p *FxMap[string, string]) (float64, bool) {
	switch n := v.(type) {
	case int64:
		return float64(n), true
	case float64:
		return n, true
	}
	fxJBad(p, key, "must be a number")
	return 0, false
}

func fxJBool(v any, key string, p *FxMap[string, string]) (bool, bool) {
	if b, ok := v.(bool); ok {
		return b, true
	}
	fxJBad(p, key, "must be true or false")
	return false, false
}

func fxJString(v any, key string, p *FxMap[string, string]) (string, bool) {
	if s, ok := v.(string); ok {
		return s, true
	}
	fxJBad(p, key, "must be text")
	return "", false
}

func fxJChar(v any, key string, p *FxMap[string, string]) (FxChar, bool) {
	if s, ok := v.(string); ok && utf8.RuneCountInString(s) == 1 {
		r, _ := utf8.DecodeRuneInString(s)
		return FxChar(r), true
	}
	fxJBad(p, key, "must be one character")
	return 0, false
}

func fxJJson(v any, key string, p *FxMap[string, string]) (*FxJson, bool) { return &FxJson{v}, true }
func fxJAny(v any, key string, p *FxMap[string, string]) (any, bool)      { return v, true }

func fxJMaybe[T any](inner fxJR[T]) fxJR[FxMaybe[T]] {
	return func(v any, key string, p *FxMap[string, string]) (FxMaybe[T], bool) {
		if v == nil {
			return FxMaybe[T]{}, true
		}
		x, ok := inner(v, key, p)
		return fxSome(x), ok
	}
}

func fxJList[T any](inner fxJR[T]) fxJR[*FxList[T]] {
	return func(v any, key string, p *FxMap[string, string]) (*FxList[T], bool) {
		l, ok := v.([]any)
		if !ok {
			fxJBad(p, key, "must be a list")
			return nil, false
		}
		out := fxListOf[T]()
		for i, x := range l {
			got, ok := inner(x, fmt.Sprintf("%s[%d]", key, i), p)
			if !ok {
				return nil, false
			}
			out.Add(got)
		}
		return out, true
	}
}

func fxJSet[T any](inner fxJR[T]) fxJR[*FxSet[T]] {
	return func(v any, key string, p *FxMap[string, string]) (*FxSet[T], bool) {
		l, ok := fxJList(inner)(v, key, p)
		if !ok {
			return nil, false
		}
		return fxSetOf(l.a...), true
	}
}

func fxJMap[V any](inner fxJR[V]) fxJR[*FxMap[string, V]] {
	return func(v any, key string, p *FxMap[string, string]) (*FxMap[string, V], bool) {
		o, ok := v.(*fxJObj)
		if !ok {
			fxJBad(p, key, "must be an object")
			return nil, false
		}
		out := fxEmptyMap[string, V]()
		for _, k := range o.keys {
			got, ok := inner(o.vals[k], key+"."+k, p)
			if !ok {
				return nil, false
			}
			out.Put(k, got)
		}
		return out, true
	}
}

func fxJEnum[E any](from func(any) FxMaybe[E], names []string) fxJR[E] {
	return func(v any, key string, p *FxMap[string, string]) (E, bool) {
		if s, ok := v.(string); ok {
			if got := from(s); got.Ok {
				return got.V, true
			}
		}
		fxJBad(p, key, "must be one of "+strings.Join(names, ", "))
		var zero E
		return zero, false
	}
}

func fxJClass[C any](fromJson func(*FxJson) C) fxJR[C] {
	return func(v any, key string, p *FxMap[string, string]) (out C, ok bool) {
		defer func() {
			if r := recover(); r != nil {
				ve, isVE := r.(*ValidationError)
				if !isVE {
					panic(r)
				}
				if ve.fields.Len() == 0 {
					fxJBad(p, key, ve.message)
				}
				for i, k := range ve.fields.ks {
					fxJBad(p, key+"."+k, ve.fields.vs[i])
				}
				ok = false
			}
		}()
		return fromJson(&FxJson{v}), true
	}
}

// fxJBegin: the object a fromJson reads (anything else is a ValidationError straight away).
func fxJBegin(j *FxJson, class string) (*fxJObj, *FxMap[string, string]) {
	o, ok := j.v.(*fxJObj)
	if !ok {
		panic(fxValidation("expected a JSON object for "+class, fxEmptyMap[string, string]()))
	}
	return o, fxEmptyMap[string, string]()
}

// fxJField: one field. A missing (or null, unless maybe) field is a problem unless it is optional.
func fxJField[T any](o *fxJObj, key string, optional bool, p *FxMap[string, string], read fxJR[T]) (T, bool) {
	v, present := o.vals[key]
	var zero T
	if !present || v == nil {
		if present && v == nil {
			if got, ok := any(zero).(fxMaybeLike); ok && got != nil {
				return zero, true // null for a maybe field: none
			}
		}
		if !optional {
			fxJBad(p, key, "is missing")
		}
		return zero, false
	}
	return read(v, key, p)
}

func fxValidation(message string, fields *FxMap[string, string]) *ValidationError {
	if message == "" {
		parts := []string{}
		for i, k := range fields.ks {
			parts = append(parts, k+" "+fields.vs[i])
		}
		message = strings.Join(parts, "; ")
		if message == "" {
			message = "invalid value"
		}
	}
	e := fxNew_ValidationError(message)
	e.fields = fields
	return e
}

// ---------------------------------------------------------------------------
// Field constraints (classes.fx3 7c)
// ---------------------------------------------------------------------------

type fxCheck struct {
	field string
	value any
	kind  string
	args  []any
}

var (
	fxOutsideMu sync.Mutex
	fxOutside   int
	fxEmailRe   = regexp.MustCompile(`^[^@\s]+@[^@\s]+\.[^@\s.]+$`)
	fxPatterns  sync.Map
)

// fxFromOutside: values built inside come from outside the program: broken constraints are ValidationErrors.
func fxFromOutside[T any](fn func() T) T {
	fxOutsideMu.Lock()
	fxOutside++
	fxOutsideMu.Unlock()
	defer func() {
		fxOutsideMu.Lock()
		fxOutside--
		fxOutsideMu.Unlock()
	}()
	return fn()
}

func fxFieldProblem(v any, kind string, args []any) string {
	if m, ok := v.(fxMaybeValue); ok {
		v = m.fxAny()
		if v == nil {
			return ""
		}
	}
	switch kind {
	case "range":
		if fxCmp(v, args[0]) < 0 || fxCmp(v, args[1]) > 0 {
			return "must be between " + fxShow(args[0]) + " and " + fxShow(args[1])
		}
	case "min":
		if fxCmp(v, args[0]) < 0 {
			return "must be at least " + fxShow(args[0])
		}
	case "max":
		if fxCmp(v, args[0]) > 0 {
			return "must be at most " + fxShow(args[0])
		}
	case "length":
		what, n := "items", int64(0)
		if s, ok := v.(string); ok {
			what, n = "characters", fxStrLen(s)
		} else if l, ok := v.(fxAnyItemser); ok {
			n = int64(len(l.fxAnyItems()))
		}
		lo, hi := int64(0), fxToNumber(args[0]).(int64)
		if len(args) > 1 {
			lo, hi = hi, fxToNumber(args[1]).(int64)
		}
		if n < lo || n > hi {
			if lo == 0 {
				return fmt.Sprintf("must have at most %d %s", hi, what)
			}
			return fmt.Sprintf("must have %d to %d %s", lo, hi, what)
		}
	case "notEmpty":
		empty := false
		if s, ok := v.(string); ok {
			empty = strings.TrimSpace(s) == ""
		} else if l, ok := v.(fxAnyItemser); ok {
			empty = len(l.fxAnyItems()) == 0
		}
		if empty {
			return "must not be empty"
		}
	case "pattern":
		pat := args[0].(string)
		re, ok := fxPatterns.Load(pat)
		if !ok {
			re = regexp.MustCompile("^(?:" + pat + ")$")
			fxPatterns.Store(pat, re)
		}
		if !re.(*regexp.Regexp).MatchString(v.(string)) {
			return "must match " + pat
		}
	case "email":
		if !fxEmailRe.MatchString(v.(string)) {
			return "must be an email address"
		}
	}
	return ""
}

// fxCheckFields: after a constructor. A broken constraint is a panic in the program's own code, and a
// ValidationError (every bad field at once) for values from outside.
func fxCheckFields(class string, checks []fxCheck) {
	problems := fxEmptyMap[string, string]()
	for _, c := range checks {
		if problems.Has(c.field) {
			continue
		}
		if p := fxFieldProblem(c.value, c.kind, c.args); p != "" {
			problems.Put(c.field, p)
		}
	}
	if problems.Len() == 0 {
		return
	}
	fxOutsideMu.Lock()
	outside := fxOutside > 0
	fxOutsideMu.Unlock()
	if outside {
		panic(fxValidation("", problems))
	}
	parts := []string{}
	for i, k := range problems.ks {
		parts = append(parts, k+" "+problems.vs[i])
	}
	fxPanicNow(class + ": " + strings.Join(parts, "; "))
}

// fxMoreProblems: after a fromJson found problems, the constraints of the fields that did read.
func fxMoreProblems(p *FxMap[string, string], checks []fxCheck) {
	for _, c := range checks {
		if p.Has(c.field) {
			continue
		}
		if msg := fxFieldProblem(c.value, c.kind, c.args); msg != "" {
			p.Put(c.field, msg)
		}
	}
}

var _ = sort.Strings
