// fx3 runtime for Go: collections (Syntax/collections.fx3). Lists, maps and sets are pointers to these types;
// value semantics come from the copies the compiler inserts (memory.fx3). Maps and sets keep insertion order.
//
// Callbacks from implicit functions have fixed shapes:
//   list:  func(currVal T, index int64, prevVal, nextVal FxMaybe[T]) R
//   set:   func(currVal T) R
//   map:   func(key K, currVal V) R
//   reduce func(acc A, currVal T, index int64) A

package main

import (
	"sort"
	"strings"
)

type fxSeqFn[T, R any] func(T, int64, FxMaybe[T], FxMaybe[T]) R

// ---------------------------------------------------------------------------
// Lists (vector, list, array)
// ---------------------------------------------------------------------------

type FxList[T any] struct{ a []T }

func fxListOf[T any](xs ...T) *FxList[T] { return &FxList[T]{append([]T{}, xs...)} }

func fxListFrom[T any](xs []T) *FxList[T] { return &FxList[T]{xs} }

// fxFilled: n elements, each its own copy of v (vector<int> @size(3) @init(7)).
func fxFilled[T any](n int64, v T) *FxList[T] {
	out := make([]T, n)
	for i := range out {
		out[i] = fxCopy(v)
	}
	return &FxList[T]{out}
}

// fxFilledEach: n elements, each made by fn (the rows of a grid).
func fxFilledEach[T any](n int64, fn func() T) *FxList[T] {
	out := make([]T, n)
	for i := range out {
		out[i] = fn()
	}
	return &FxList[T]{out}
}

func (l *FxList[T]) Len() int64   { return int64(len(l.a)) }
func (l *FxList[T]) Items() []T   { return l.a }
func (l *FxList[T]) idx(i int64) int {
	if i < 0 {
		i += int64(len(l.a)) // -1 is the last element (collections.fx3)
	}
	if i < 0 || i >= int64(len(l.a)) {
		fxPanicNow("index out of range")
	}
	return int(i)
}
func (l *FxList[T]) At(i int64) T     { return l.a[l.idx(i)] }
func (l *FxList[T]) Set(i int64, v T) { l.a[l.idx(i)] = v }
func (l *FxList[T]) Add(v T)          { l.a = append(l.a, v) }

func (l *FxList[T]) fxCopyAny() any {
	out := make([]T, len(l.a))
	for i, v := range l.a {
		out[i] = fxCopy(v)
	}
	return &FxList[T]{out}
}

func (l *FxList[T]) fxShow() string {
	parts := make([]string, len(l.a))
	for i, v := range l.a {
		parts[i] = fxRepr(v)
	}
	return "[" + strings.Join(parts, ", ") + "]"
}

func (l *FxList[T]) fxEqual(o any) bool {
	ol, ok := o.(*FxList[T])
	if !ok || len(ol.a) != len(l.a) {
		return false
	}
	for i := range l.a {
		if !fxEq(l.a[i], ol.a[i]) {
			return false
		}
	}
	return true
}

func (l *FxList[T]) fxCompare(o any) int {
	ol := o.(*FxList[T])
	for i := 0; i < len(l.a) && i < len(ol.a); i++ {
		if c := fxCmp(l.a[i], ol.a[i]); c != 0 {
			return c
		}
	}
	return fxCmp3(len(l.a) < len(ol.a), len(l.a) > len(ol.a))
}

func (l *FxList[T]) fxKey() any { return "\x00" + l.fxShow() }

func fxMaybeAt[T any](a []T, i int) FxMaybe[T] {
	if i < 0 || i >= len(a) {
		return FxMaybe[T]{}
	}
	return fxSome(a[i])
}

func fxSeqEach[T any](l *FxList[T], fn func(T, int64, FxMaybe[T], FxMaybe[T])) {
	a := l.a
	for i, v := range a {
		fn(v, int64(i), fxMaybeAt(a, i-1), fxMaybeAt(a, i+1))
	}
}

func fx_seq_getOr[T any](l *FxList[T], i int64, d T) T {
	if i < 0 || i >= l.Len() {
		return d
	}
	return l.a[i]
}

func fx_seq_first[T any](l *FxList[T]) FxMaybe[T] { return fxMaybeAt(l.a, 0) }
func fx_seq_last[T any](l *FxList[T]) FxMaybe[T]  { return fxMaybeAt(l.a, len(l.a)-1) }

func fx_seq_pop[T any](l *FxList[T]) FxMaybe[T] {
	if len(l.a) == 0 {
		return FxMaybe[T]{}
	}
	v := l.a[len(l.a)-1]
	l.a = l.a[:len(l.a)-1]
	return fxSome(v)
}

func fx_seq_popFront[T any](l *FxList[T]) FxMaybe[T] {
	if len(l.a) == 0 {
		return FxMaybe[T]{}
	}
	v := l.a[0]
	l.a = append([]T{}, l.a[1:]...)
	return fxSome(v)
}

func fx_seq_insert[T any](l *FxList[T], i int64, v T) {
	if i < 0 || i > l.Len() {
		fxPanicNow("index out of range")
	}
	l.a = append(l.a, v)
	copy(l.a[i+1:], l.a[i:])
	l.a[i] = v
}

func fx_seq_addAll[T any](l *FxList[T], vs *FxList[T]) {
	for _, v := range vs.a {
		l.a = append(l.a, fxCopy(v))
	}
}

func fx_seq_removeAt[T any](l *FxList[T], i int64) {
	k := l.idx(i)
	l.a = append(l.a[:k:k], l.a[k+1:]...)
}

func fx_seq_removeRange[T any](l *FxList[T], from, to int64) {
	from, to = fxClampSlice(from, to, l.Len())
	l.a = append(l.a[:from:from], l.a[to:]...)
}

func fx_seq_remove[T any](l *FxList[T], v T, all bool) {
	out := l.a[:0:0]
	removed := false
	for _, x := range l.a {
		if fxEq(x, v) && (all || !removed) {
			removed = true
			continue
		}
		out = append(out, x)
	}
	l.a = out
}

func fx_seq_removeWhere[T any](l *FxList[T], cond fxSeqFn[T, bool]) {
	var out []T
	a := l.a
	for i, v := range a {
		if !cond(v, int64(i), fxMaybeAt(a, i-1), fxMaybeAt(a, i+1)) {
			out = append(out, v)
		}
	}
	l.a = out
}

func fx_seq_clear[T any](l *FxList[T]) { l.a = nil }

// modifyAt: every element (or those at index, or those where condition holds) gets newVal.
func fx_seq_modifyAt[T any](l *FxList[T], indexes []int64, cond fxSeqFn[T, bool], newVal fxSeqFn[T, T]) {
	a := append([]T{}, l.a...) // prevVal / nextVal see the values from before the change
	visit := func(i int) {
		v := a[i]
		prev, next := fxMaybeAt(a, i-1), fxMaybeAt(a, i+1)
		if cond == nil || cond(v, int64(i), prev, next) {
			l.a[i] = newVal(v, int64(i), prev, next)
		}
	}
	if indexes != nil {
		for _, i := range indexes {
			visit(l.idx(i))
		}
		return
	}
	for i := range a {
		visit(i)
	}
}

func fx_seq_replace[T any](l *FxList[T], old, newVal T) {
	for i, x := range l.a {
		if fxEq(x, old) {
			l.a[i] = fxCopy(newVal)
		}
	}
}

func fx_seq_fill[T any](l *FxList[T], v T) {
	for i := range l.a {
		l.a[i] = fxCopy(v)
	}
}

func fx_seq_swap[T any](l *FxList[T], i, j int64) {
	a, b := l.idx(i), l.idx(j)
	l.a[a], l.a[b] = l.a[b], l.a[a]
}

func fxSortSlice[T any](a []T, by func(T) any, desc bool) {
	key := func(v T) any { return v }
	if by != nil {
		key = by
	}
	sort.SliceStable(a, func(i, j int) bool {
		c := fxCmp(key(a[i]), key(a[j]))
		if desc {
			return c > 0
		}
		return c < 0
	})
}

func fx_seq_sort[T any](l *FxList[T], by func(T) any, desc bool) { fxSortSlice(l.a, by, desc) }

func fx_seq_sorted[T any](l *FxList[T], by func(T) any, desc bool) *FxList[T] {
	out := l.fxCopyAny().(*FxList[T])
	fxSortSlice(out.a, by, desc)
	return out
}

func fx_seq_reverse[T any](l *FxList[T]) {
	for i, j := 0, len(l.a)-1; i < j; i, j = i+1, j-1 {
		l.a[i], l.a[j] = l.a[j], l.a[i]
	}
}

func fx_seq_reversed[T any](l *FxList[T]) *FxList[T] {
	out := l.fxCopyAny().(*FxList[T])
	fx_seq_reverse(out)
	return out
}

func fx_seq_dedupe[T any](l *FxList[T]) {
	seen := map[any]bool{}
	var out []T
	for _, v := range l.a {
		k := fxKey(v)
		if !seen[k] {
			seen[k] = true
			out = append(out, v)
		}
	}
	l.a = out
}

func fx_seq_contains[T any](l *FxList[T], v T) bool {
	for _, x := range l.a {
		if fxEq(x, v) {
			return true
		}
	}
	return false
}

func fx_seq_indexOf[T any](l *FxList[T], v T) FxMaybe[int64] {
	for i, x := range l.a {
		if fxEq(x, v) {
			return fxSome(int64(i))
		}
	}
	return FxMaybe[int64]{}
}

func fx_seq_indexWhere[T any](l *FxList[T], cond fxSeqFn[T, bool]) FxMaybe[int64] {
	a := l.a
	for i, v := range a {
		if cond(v, int64(i), fxMaybeAt(a, i-1), fxMaybeAt(a, i+1)) {
			return fxSome(int64(i))
		}
	}
	return FxMaybe[int64]{}
}

func fx_seq_find[T any](l *FxList[T], cond fxSeqFn[T, bool]) FxMaybe[T] {
	if i := fx_seq_indexWhere(l, cond); i.Ok {
		return fxSome(l.a[i.V])
	}
	return FxMaybe[T]{}
}

func fx_seq_countValue[T any](l *FxList[T], v T) int64 {
	n := int64(0)
	for _, x := range l.a {
		if fxEq(x, v) {
			n++
		}
	}
	return n
}

func fx_seq_count[T any](l *FxList[T], cond fxSeqFn[T, bool]) int64 {
	n := int64(0)
	fxSeqEach(l, func(v T, i int64, p, nx FxMaybe[T]) {
		if cond(v, i, p, nx) {
			n++
		}
	})
	return n
}

func fx_seq_any[T any](l *FxList[T], cond fxSeqFn[T, bool]) bool {
	return fx_seq_indexWhere(l, cond).Ok
}

func fx_seq_all[T any](l *FxList[T], cond fxSeqFn[T, bool]) bool {
	return !fx_seq_indexWhere(l, func(v T, i int64, p, n FxMaybe[T]) bool { return !cond(v, i, p, n) }).Ok
}

func fxMinMax[T any](a []T, sign int) FxMaybe[T] {
	if len(a) == 0 {
		return FxMaybe[T]{}
	}
	best := a[0]
	for _, v := range a[1:] {
		if fxCmp(v, best)*sign > 0 {
			best = v
		}
	}
	return fxSome(best)
}

func fx_seq_min[T any](l *FxList[T]) FxMaybe[T] { return fxMinMax(l.a, -1) }
func fx_seq_max[T any](l *FxList[T]) FxMaybe[T] { return fxMinMax(l.a, 1) }

func fxSumSlice[T any](a []T) T {
	var zero T
	switch any(zero).(type) {
	case int64:
		s := int64(0)
		for _, v := range a {
			s = fxAdd(s, any(v).(int64))
		}
		return any(s).(T)
	case float64:
		s := 0.0
		for _, v := range a {
			s += any(v).(float64)
		}
		return any(s).(T)
	case FxDuration:
		s := FxDuration(0)
		for _, v := range a {
			s += any(v).(FxDuration)
		}
		return any(s).(T)
	}
	s := int64(0)
	for _, v := range a {
		s = fxAdd(s, fxToNumber(v).(int64))
	}
	return fxConvertInt[T](s)
}

func fxConvertInt[T any](s int64) T {
	var zero T
	switch any(zero).(type) {
	case int8:
		return any(int8(fxFitInt(s, "i8"))).(T)
	case int16:
		return any(int16(fxFitInt(s, "i16"))).(T)
	case int32:
		return any(int32(fxFitInt(s, "i32"))).(T)
	case uint8:
		return any(uint8(fxFitInt(s, "u8"))).(T)
	case uint16:
		return any(uint16(fxFitInt(s, "u16"))).(T)
	case uint32:
		return any(uint32(fxFitInt(s, "u32"))).(T)
	case uint64:
		return any(uint64(fxFitInt(s, "u64"))).(T)
	}
	return any(s).(T)
}

func fxAverage[T any](a []T) float64 {
	if len(a) == 0 {
		fxPanicNow("average of an empty collection")
	}
	s := 0.0
	for _, v := range a {
		switch n := fxToNumber(v).(type) {
		case int64:
			s += float64(n)
		case float64:
			s += n
		}
	}
	return s / float64(len(a))
}

func fx_seq_sum[T any](l *FxList[T]) T           { return fxSumSlice(l.a) }
func fx_seq_average[T any](l *FxList[T]) float64 { return fxAverage(l.a) }

func fx_seq_filter[T any](l *FxList[T], cond fxSeqFn[T, bool]) *FxList[T] {
	out := &FxList[T]{[]T{}}
	fxSeqEach(l, func(v T, i int64, p, n FxMaybe[T]) {
		if cond(v, i, p, n) {
			out.a = append(out.a, fxCopy(v))
		}
	})
	return out
}

func fx_seq_map[T, U any](l *FxList[T], fn fxSeqFn[T, U]) *FxList[U] {
	out := &FxList[U]{make([]U, 0, len(l.a))}
	fxSeqEach(l, func(v T, i int64, p, n FxMaybe[T]) { out.a = append(out.a, fn(v, i, p, n)) })
	return out
}

func fx_seq_reduce[T, A any](l *FxList[T], fn func(A, T, int64) A, start FxMaybe[A]) A {
	a := l.a
	var acc A
	k := 0
	if start.Ok {
		acc = start.V
	} else {
		if len(a) == 0 {
			fxPanicNow("reduce of an empty collection with no start value")
		}
		acc = any(a[0]).(A)
		k = 1
	}
	for ; k < len(a); k++ {
		acc = fn(acc, a[k], int64(k))
	}
	return acc
}

func fxClampSlice(from, to, n int64) (int64, int64) {
	if from < 0 {
		from = 0
	}
	if to > n {
		to = n
	}
	if from > to {
		from = to
	}
	return from, to
}

func fx_seq_take[T any](l *FxList[T], n int64) *FxList[T] {
	_, to := fxClampSlice(0, n, l.Len())
	return (&FxList[T]{l.a[:to]}).fxCopyAny().(*FxList[T])
}

func fx_seq_skip[T any](l *FxList[T], n int64) *FxList[T] {
	from, _ := fxClampSlice(n, l.Len(), l.Len())
	return (&FxList[T]{l.a[from:]}).fxCopyAny().(*FxList[T])
}

// fx_seq_slice: xs[a..b], xs[a..=b], with an optional step; an end past the size stops at the size.
func fx_seq_slice[T any](l *FxList[T], from, to FxMaybe[int64], inclusive bool, step int64) *FxList[T] {
	idx := fxSliceIndexes(l.Len(), from, to, inclusive, step)
	out := make([]T, len(idx))
	for k, i := range idx {
		out[k] = fxCopy(l.a[i])
	}
	return &FxList[T]{out}
}

func fxSliceIndexes(n int64, from, to FxMaybe[int64], inclusive bool, step int64) []int64 {
	if step == 0 {
		fxPanicNow("a slice step can't be 0")
	}
	var a, b int64
	if step > 0 {
		a, b = from.Or(0), to.Or(n)
		if to.Ok && inclusive {
			b++
		}
		a, b = fxClampSlice(a, b, n)
		var out []int64
		for i := a; i < b; i += step {
			out = append(out, i)
		}
		return out
	}
	a, b = from.Or(n-1), to.Or(-1)
	if to.Ok && inclusive {
		b--
	}
	if a > n-1 {
		a = n - 1
	}
	var out []int64
	for i := a; i > b && i >= 0; i += step {
		out = append(out, i)
	}
	return out
}

func fx_seq_join[T any](l *FxList[T], sep string) string {
	parts := make([]string, len(l.a))
	for i, v := range l.a {
		parts[i] = fxShow(v)
	}
	return strings.Join(parts, sep)
}

func fx_seq_enumerate[T any](l *FxList[T]) *FxList[FxTuple2[int64, T]] {
	out := make([]FxTuple2[int64, T], len(l.a))
	for i, v := range l.a {
		out[i] = FxTuple2[int64, T]{int64(i), fxCopy(v)}
	}
	return &FxList[FxTuple2[int64, T]]{out}
}

func fx_seq_toSet[T any](l *FxList[T]) *FxSet[T] { return fxSetOf(l.a...) }

func fx_seq_concat[T any](a, b *FxList[T]) *FxList[T] {
	out := a.fxCopyAny().(*FxList[T])
	fx_seq_addAll(out, b)
	return out
}

func fx_seq_repeat[T any](l *FxList[T], n int64) *FxList[T] {
	out := &FxList[T]{[]T{}}
	for i := int64(0); i < n; i++ {
		fx_seq_addAll(out, l)
	}
	return out
}

// fxUnpack: the values of [a, b, ...rest] = xs (a short list is a panic).
func fxUnpack[T any](l *FxList[T], n int, rest bool) []T {
	if len(l.a) < n || (!rest && len(l.a) != n) {
		fxPanicf("can't unpack %d values into %d names", len(l.a), n)
	}
	return l.a
}

// ---------------------------------------------------------------------------
// Maps (insertion-ordered)
// ---------------------------------------------------------------------------

type FxMap[K, V any] struct {
	ks  []K
	vs  []V
	idx map[any]int
}

func fxMapOf[K, V any](ks []K, vs []V) *FxMap[K, V] {
	m := &FxMap[K, V]{idx: map[any]int{}}
	for i := range ks {
		m.Put(ks[i], vs[i])
	}
	return m
}

func fxEmptyMap[K, V any]() *FxMap[K, V] { return &FxMap[K, V]{idx: map[any]int{}} }

func (m *FxMap[K, V]) Len() int64 { return int64(len(m.ks)) }
func (m *FxMap[K, V]) Keys() []K  { return m.ks }
func (m *FxMap[K, V]) Vals() []V  { return m.vs }

func (m *FxMap[K, V]) find(k K) (int, bool) {
	i, ok := m.idx[fxKey(k)]
	return i, ok
}

func (m *FxMap[K, V]) Has(k K) bool { _, ok := m.find(k); return ok }

func (m *FxMap[K, V]) Get(k K) V {
	i, ok := m.find(k)
	if !ok {
		fxPanicf("key %s is not in the map", fxRepr(k))
	}
	return m.vs[i]
}

func (m *FxMap[K, V]) GetOr(k K, d V) V {
	if i, ok := m.find(k); ok {
		return m.vs[i]
	}
	return d
}

func (m *FxMap[K, V]) Put(k K, v V) {
	if i, ok := m.find(k); ok {
		m.vs[i] = v
		return
	}
	m.idx[fxKey(k)] = len(m.ks)
	m.ks = append(m.ks, k)
	m.vs = append(m.vs, v)
}

func (m *FxMap[K, V]) Remove(k K) {
	i, ok := m.find(k)
	if !ok {
		return
	}
	m.ks = append(m.ks[:i:i], m.ks[i+1:]...)
	m.vs = append(m.vs[:i:i], m.vs[i+1:]...)
	m.reindex()
}

func (m *FxMap[K, V]) reindex() {
	m.idx = map[any]int{}
	for i, k := range m.ks {
		m.idx[fxKey(k)] = i
	}
}

func (m *FxMap[K, V]) fxCopyAny() any {
	out := &FxMap[K, V]{ks: append([]K{}, m.ks...), vs: make([]V, len(m.vs)), idx: map[any]int{}}
	for i, v := range m.vs {
		out.vs[i] = fxCopy(v)
	}
	for k, i := range m.idx {
		out.idx[k] = i
	}
	return out
}

func (m *FxMap[K, V]) fxShow() string {
	parts := make([]string, len(m.ks))
	for i := range m.ks {
		parts[i] = fxRepr(m.ks[i]) + ": " + fxRepr(m.vs[i])
	}
	return "{" + strings.Join(parts, ", ") + "}"
}

func (m *FxMap[K, V]) fxEqual(o any) bool {
	om, ok := o.(*FxMap[K, V])
	if !ok || len(om.ks) != len(m.ks) {
		return false
	}
	for i, k := range m.ks {
		j, ok := om.find(k)
		if !ok || !fxEq(m.vs[i], om.vs[j]) {
			return false
		}
	}
	return true
}

func (m *FxMap[K, V]) fxKey() any { return "\x00" + m.fxShow() }

func fx_map_keys[K, V any](m *FxMap[K, V]) *FxList[K]   { return fxListOf(m.ks...) }
func fx_map_values[K, V any](m *FxMap[K, V]) *FxList[V] { return (&FxList[V]{m.vs}).fxCopyAny().(*FxList[V]) }

func fx_map_items[K, V any](m *FxMap[K, V]) *FxList[FxTuple2[K, V]] {
	out := make([]FxTuple2[K, V], len(m.ks))
	for i := range m.ks {
		out[i] = FxTuple2[K, V]{m.ks[i], fxCopy(m.vs[i])}
	}
	return &FxList[FxTuple2[K, V]]{out}
}

func fx_map_clear[K, V any](m *FxMap[K, V]) { m.ks, m.vs, m.idx = nil, nil, map[any]int{} }

func fx_map_removeWhere[K, V any](m *FxMap[K, V], cond func(K, V) bool) {
	var ks []K
	var vs []V
	for i, k := range m.ks {
		if !cond(k, m.vs[i]) {
			ks = append(ks, k)
			vs = append(vs, m.vs[i])
		}
	}
	m.ks, m.vs = ks, vs
	m.reindex()
}

// modifyAt on a map: one key (made with default first, if given), or every entry where condition holds.
func fx_map_modifyAt[K, V any](m *FxMap[K, V], key FxMaybe[K], def FxMaybe[V], cond func(K, V) bool,
	newVal func(K, V) V) {
	if key.Ok {
		if def.Ok && !m.Has(key.V) {
			m.Put(key.V, fxCopy(def.V))
		}
		v := m.Get(key.V)
		if cond == nil || cond(key.V, v) {
			m.Put(key.V, newVal(key.V, v))
		}
		return
	}
	for i, k := range append([]K{}, m.ks...) {
		v := m.vs[i]
		if cond == nil || cond(k, v) {
			m.vs[i] = newVal(k, v)
		}
	}
}

func fx_map_countValue[K, V any](m *FxMap[K, V], v V) int64 {
	n := int64(0)
	for _, x := range m.vs {
		if fxEq(x, v) {
			n++
		}
	}
	return n
}

func fx_map_count[K, V any](m *FxMap[K, V], cond func(K, V) bool) int64 {
	n := int64(0)
	for i, k := range m.ks {
		if cond(k, m.vs[i]) {
			n++
		}
	}
	return n
}

func fx_map_any[K, V any](m *FxMap[K, V], cond func(K, V) bool) bool { return fx_map_count(m, cond) > 0 }
func fx_map_all[K, V any](m *FxMap[K, V], cond func(K, V) bool) bool {
	return fx_map_count(m, cond) == m.Len()
}

func fx_map_filter[K, V any](m *FxMap[K, V], cond func(K, V) bool) *FxMap[K, V] {
	out := fxEmptyMap[K, V]()
	for i, k := range m.ks {
		if cond(k, m.vs[i]) {
			out.Put(k, fxCopy(m.vs[i]))
		}
	}
	return out
}

func fx_map_map[K, V, U any](m *FxMap[K, V], fn func(K, V) U) *FxMap[K, U] {
	out := fxEmptyMap[K, U]()
	for i, k := range m.ks {
		out.Put(k, fn(k, m.vs[i]))
	}
	return out
}

func fx_map_toSet[K, V any](m *FxMap[K, V]) *FxSet[K] { return fxSetOf(m.ks...) }

// ---------------------------------------------------------------------------
// Sets (insertion-ordered; @unordered ones print sorted)
// ---------------------------------------------------------------------------

type FxSet[T any] struct {
	a         []T
	idx       map[any]int
	unordered bool
}

func fxSetOf[T any](xs ...T) *FxSet[T] {
	s := &FxSet[T]{idx: map[any]int{}}
	for _, x := range xs {
		s.Add(x)
	}
	return s
}

func fxUnorderedSet[T any](s *FxSet[T]) *FxSet[T] { s.unordered = true; return s }

func (s *FxSet[T]) Len() int64   { return int64(len(s.a)) }
func (s *FxSet[T]) Items() []T   { return s.a }
func (s *FxSet[T]) Has(x T) bool { _, ok := s.idx[fxKey(x)]; return ok }

func (s *FxSet[T]) Add(x T) {
	k := fxKey(x)
	if _, ok := s.idx[k]; !ok {
		s.idx[k] = len(s.a)
		s.a = append(s.a, x)
	}
}

func (s *FxSet[T]) Remove(x T) {
	k := fxKey(x)
	i, ok := s.idx[k]
	if !ok {
		return
	}
	s.a = append(s.a[:i:i], s.a[i+1:]...)
	s.idx = map[any]int{}
	for j, v := range s.a {
		s.idx[fxKey(v)] = j
	}
}

func (s *FxSet[T]) fxCopyAny() any {
	out := fxSetOf(s.a...)
	out.unordered = s.unordered
	return out
}

func (s *FxSet[T]) fxShow() string {
	items := s.a
	if s.unordered {
		items = append([]T{}, s.a...)
		fxSortSlice(items, nil, false)
	}
	parts := make([]string, len(items))
	for i, v := range items {
		parts[i] = fxRepr(v)
	}
	return "{" + strings.Join(parts, ", ") + "}"
}

func (s *FxSet[T]) fxEqual(o any) bool {
	os, ok := o.(*FxSet[T])
	if !ok || len(os.a) != len(s.a) {
		return false
	}
	for _, v := range s.a {
		if !os.Has(v) {
			return false
		}
	}
	return true
}

func (s *FxSet[T]) fxKey() any { return "\x00" + s.fxShow() }

func fx_set_union[T any](a, b *FxSet[T]) *FxSet[T] {
	out := a.fxCopyAny().(*FxSet[T])
	for _, v := range b.a {
		out.Add(v)
	}
	return out
}

func fx_set_intersect[T any](a, b *FxSet[T]) *FxSet[T] {
	out := fxSetOf[T]()
	for _, v := range a.a {
		if b.Has(v) {
			out.Add(v)
		}
	}
	return out
}

func fx_set_difference[T any](a, b *FxSet[T]) *FxSet[T] {
	out := fxSetOf[T]()
	for _, v := range a.a {
		if !b.Has(v) {
			out.Add(v)
		}
	}
	return out
}

func fx_set_symdiff[T any](a, b *FxSet[T]) *FxSet[T] {
	return fx_set_union(fx_set_difference(a, b), fx_set_difference(b, a))
}

func fx_set_isSubset[T any](a, b *FxSet[T]) bool {
	for _, v := range a.a {
		if !b.Has(v) {
			return false
		}
	}
	return true
}

func fx_set_addAll[T any](s *FxSet[T], vs []T) {
	for _, v := range vs {
		s.Add(v)
	}
}

func fx_set_removeWhere[T any](s *FxSet[T], cond func(T) bool) {
	for _, v := range append([]T{}, s.a...) {
		if cond(v) {
			s.Remove(v)
		}
	}
}

func fx_set_clear[T any](s *FxSet[T]) { s.a, s.idx = nil, map[any]int{} }

func fx_set_filter[T any](s *FxSet[T], cond func(T) bool) *FxSet[T] {
	out := fxSetOf[T]()
	for _, v := range s.a {
		if cond(v) {
			out.Add(v)
		}
	}
	return out
}

func fx_set_map[T, U any](s *FxSet[T], fn func(T) U) *FxSet[U] {
	out := fxSetOf[U]()
	for _, v := range s.a {
		out.Add(fn(v))
	}
	return out
}

func fx_set_find[T any](s *FxSet[T], cond func(T) bool) FxMaybe[T] {
	for _, v := range s.a {
		if cond(v) {
			return fxSome(v)
		}
	}
	return FxMaybe[T]{}
}

func fx_set_count[T any](s *FxSet[T], cond func(T) bool) int64 {
	n := int64(0)
	for _, v := range s.a {
		if cond(v) {
			n++
		}
	}
	return n
}

func fx_set_any[T any](s *FxSet[T], cond func(T) bool) bool { return fx_set_count(s, cond) > 0 }
func fx_set_all[T any](s *FxSet[T], cond func(T) bool) bool {
	return fx_set_count(s, cond) == s.Len()
}

func fx_set_sorted[T any](s *FxSet[T], by func(T) any, desc bool) *FxList[T] {
	out := append([]T{}, s.a...)
	fxSortSlice(out, by, desc)
	return &FxList[T]{out}
}

func fx_set_reduce[T, A any](s *FxSet[T], fn func(A, T, int64) A, start FxMaybe[A]) A {
	return fx_seq_reduce(&FxList[T]{s.a}, fn, start)
}

// ---------------------------------------------------------------------------
// `in`
// ---------------------------------------------------------------------------

func fxInList[T any](x T, l *FxList[T]) bool    { return fx_seq_contains(l, x) }
func fxInSet[T any](x T, s *FxSet[T]) bool      { return s.Has(x) }
func fxInMap[K, V any](x K, m *FxMap[K, V]) bool { return m.Has(x) }
