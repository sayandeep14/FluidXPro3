// fx3 runtime for Go: text (Syntax/strings.fx3). Indexes and sizes count characters (code points), not bytes.

package main

import (
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

func fxStrLen(s string) int64 { return int64(utf8.RuneCountInString(s)) }

func fxStrAt(s string, i int64) FxChar {
	r := []rune(s)
	if i < 0 {
		i += int64(len(r))
	}
	if i < 0 || i >= int64(len(r)) {
		fxPanicNow("index out of range")
	}
	return FxChar(r[i])
}

func fx_string_slice(s string, from, to FxMaybe[int64], inclusive bool, step int64) string {
	r := []rune(s)
	idx := fxSliceIndexes(int64(len(r)), from, to, inclusive, step)
	out := make([]rune, len(idx))
	for k, i := range idx {
		out[k] = r[i]
	}
	return string(out)
}

func fx_string_reverse(s string) string {
	r := []rune(s)
	for i, j := 0, len(r)-1; i < j; i, j = i+1, j-1 {
		r[i], r[j] = r[j], r[i]
	}
	return string(r)
}

func fx_string_capitalize(s string) string {
	r := []rune(s)
	if len(r) == 0 {
		return s
	}
	return strings.ToUpper(string(r[:1])) + string(r[1:])
}

func fx_string_trim(s string) string { return strings.TrimSpace(s) }

func fx_string_split(s, sep string) *FxList[string] {
	if sep == "" {
		return fx_string_words(s)
	}
	return fxListFrom(strings.Split(s, sep))
}

func fx_string_words(s string) *FxList[string] { return fxListFrom(append([]string{}, strings.Fields(s)...)) }

func fx_string_lines(s string) *FxList[string] {
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.TrimSuffix(s, "\n")
	if s == "" {
		return fxListOf[string]()
	}
	return fxListFrom(strings.Split(s, "\n"))
}

func fx_string_chars(s string) *FxList[FxChar] {
	out := []FxChar{}
	for _, c := range s {
		out = append(out, FxChar(c))
	}
	return fxListFrom(out)
}

func fx_string_indexOf(s, sub string) FxMaybe[int64] {
	i := strings.Index(s, sub)
	if i < 0 {
		return FxMaybe[int64]{}
	}
	return fxSome(int64(utf8.RuneCountInString(s[:i])))
}

func fx_string_count(s, sub string) int64 { return int64(strings.Count(s, sub)) }

func fxPadText(s string, n int64, ch string, left bool) string {
	if ch == "" {
		ch = " "
	}
	for fxStrLen(s) < n {
		if left {
			s = ch + s
		} else {
			s += ch
		}
	}
	return s
}

func fx_string_padLeft(s string, n int64, ch string) string  { return fxPadText(s, n, ch, true) }
func fx_string_padRight(s string, n int64, ch string) string { return fxPadText(s, n, ch, false) }

func fx_string_repeat(s string, n int64) string {
	if n <= 0 {
		return ""
	}
	return strings.Repeat(s, int(n))
}

func fx_string_isNumber(s string) bool {
	_, err := strconv.ParseFloat(strings.ReplaceAll(s, "_", ""), 64)
	return err == nil
}

func fx_string_isAlpha(s string) bool {
	if s == "" {
		return false
	}
	for _, c := range s {
		if !unicode.IsLetter(c) {
			return false
		}
	}
	return true
}

func fx_string_toInt(s string) FxMaybe[int64] {
	v, err := strconv.ParseInt(strings.ReplaceAll(strings.TrimSpace(s), "_", ""), 10, 64)
	if err != nil {
		return FxMaybe[int64]{}
	}
	return fxSome(v)
}

func fx_string_toFloat(s string) FxMaybe[float64] {
	t := strings.ToLower(strings.ReplaceAll(strings.TrimSpace(s), "_", ""))
	v, err := strconv.ParseFloat(t, 64)
	if err != nil {
		return FxMaybe[float64]{}
	}
	return fxSome(v)
}

func fx_string_toBool(s string) FxMaybe[bool] {
	switch strings.ToLower(strings.TrimSpace(s)) {
	case "true", "yes", "on", "1":
		return fxSome(true)
	case "false", "no", "off", "0":
		return fxSome(false)
	}
	return FxMaybe[bool]{}
}

func fx_string_join[T any](sep string, l *FxList[T]) string { return fx_seq_join(l, sep) }

// fxStr: string(x) / x.toString()
func fxStr(x any) string { return fxShow(x) }

func fxCharStr(r FxChar) string { return string(rune(r)) }

func fx_string_upper(s string) string                 { return strings.ToUpper(s) }
func fx_string_lower(s string) string                 { return strings.ToLower(s) }
func fx_string_startsWith(s, p string) bool           { return strings.HasPrefix(s, p) }
func fx_string_endsWith(s, p string) bool             { return strings.HasSuffix(s, p) }
func fx_string_contains(s, sub string) bool           { return strings.Contains(s, sub) }
func fx_string_replace(s, old, new string) string     { return strings.ReplaceAll(s, old, new) }
func fx_string_equalsIgnoreCase(a, b string) bool     { return strings.EqualFold(a, b) }
func fxRepeatStr(s string, n int64) string            { return fx_string_repeat(s, n) }
