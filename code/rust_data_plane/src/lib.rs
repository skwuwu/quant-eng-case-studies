//! Rust data-plane core for a Python-Rust hybrid time-series engine.
//!
//! Two primitives, each exposed to Python via PyO3 and differential-fuzzed against a Python reference:
//!   * `parse_ticks`   — JSON ticker payload -> (symbol, price, ts) tuples, parsed in Rust with the GIL
//!                       RELEASED. No per-tick Python dict; the whole point of a Rust data plane.
//!   * `round_decimal` — HALF_UP rounding that matches Python `Decimal(str(x)).quantize(...)` bit-for-bit,
//!                       avoiding a 1-ULP error at large magnitudes.
//!
//! Generic reconstruction of infrastructure from a private production system (see README).

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::collections::HashSet;

/// Parse a JSON ticker payload — a JSON ARRAY or a single OBJECT of `{"symbol": ..., "price": ...}` — into
/// `(symbol_upper, price_f64, ts_ns)` tuples, keeping only symbols in `want` with `price > 0`, in order.
///
/// The JSON parse + struct conversion run inside `py.allow_threads(...)`, i.e. with the **GIL released**,
/// so the interpreter is free while Rust does the CPU-bound work — and so NO Python object is allocated
/// per tick (the payload never becomes a Python dict tree). `price` accepts a JSON string OR number; the
/// str->f64 parse is Rust's correctly-rounded parser, which matches Python `float()`/`json.loads` exactly.
#[pyfunction]
#[pyo3(signature = (raw_json, want, ts_ns))]
fn parse_ticks(
    py: Python<'_>,
    raw_json: &str,
    want: Vec<String>,
    ts_ns: i64,
) -> PyResult<Vec<(String, f64, i64)>> {
    let want: HashSet<String> = want.into_iter().collect();
    let raw = raw_json.to_owned();
    // GIL released for the parse; PyErr can't cross the boundary, so carry a String error out.
    let parsed: Result<Vec<(String, f64, i64)>, String> = py.allow_threads(move || {
        let value: serde_json::Value = serde_json::from_str(&raw).map_err(|e| e.to_string())?;
        let items: Vec<&serde_json::Value> = match &value {
            serde_json::Value::Array(a) => a.iter().collect(),
            other => vec![other],
        };
        let mut out = Vec::new();
        for item in items {
            let symbol = item
                .get("symbol")
                .and_then(|s| s.as_str())
                .unwrap_or("")
                .to_uppercase();
            if !want.contains(&symbol) {
                continue;
            }
            let price = match item.get("price") {
                Some(serde_json::Value::String(s)) => s.parse::<f64>().unwrap_or(0.0),
                Some(serde_json::Value::Number(n)) => n.as_f64().unwrap_or(0.0),
                _ => 0.0,
            };
            if price <= 0.0 {
                continue;
            }
            out.push((symbol, price, ts_ns));
        }
        Ok(out)
    });
    parsed.map_err(|e| PyValueError::new_err(format!("parse_ticks: {e}")))
}

/// Round `value` HALF_UP to `dp` decimal places, matching Python `Decimal(str(value)).quantize(Decimal(1)
/// .scaleb(-dp), ROUND_HALF_UP)` then `float(...)` bit-for-bit.
///
/// The subtle part: converting the rounded decimal back to f64 must be CORRECTLY ROUNDED. `rust_decimal`'s
/// `to_f64()` is not, at magnitudes above ~4e6 (off by 1 ULP), so we format the rounded value to its
/// shortest decimal string and let Rust's correctly-rounded `parse::<f64>()` produce the f64 — the same
/// value Python's `float(str(...))` yields. Differential-fuzzed over [1e-6, 1e8].
#[pyfunction]
#[pyo3(signature = (value, dp))]
fn round_decimal(value: f64, dp: i32) -> f64 {
    if !value.is_finite() {
        return value;
    }
    // Shortest round-trippable decimal string of the input (matches Python str(float)).
    let s = format!("{value}");
    // HALF_UP round of the decimal string at `dp` places, done in integer arithmetic to avoid binary
    // float error, then re-parsed as a correctly-rounded f64.
    let rounded = half_up_decimal_string(&s, dp);
    rounded.parse::<f64>().unwrap_or(value)
}

/// HALF_UP round of a decimal string (e.g. "34551673.51419006") to `dp` places, returning a decimal
/// string. Pure integer/string arithmetic — no binary float rounding — so it matches Python's Decimal.
fn half_up_decimal_string(s: &str, dp: i32) -> String {
    let neg = s.starts_with('-');
    let s = s.trim_start_matches('-').trim_start_matches('+');
    let (int_part, frac_part) = match s.split_once('.') {
        Some((i, f)) => (i.to_string(), f.to_string()),
        None => (s.to_string(), String::new()),
    };
    let dp = dp.max(0) as usize;
    let mut digits: Vec<u8> = int_part.bytes().chain(frac_part.bytes()).map(|b| b - b'0').collect();
    let point = int_part.len(); // index in `digits` where the fractional part begins
    let keep = point + dp; // number of digits to KEEP (before the rounding digit)
    if keep < digits.len() {
        let round_up = digits[keep] >= 5;
        digits.truncate(keep);
        if round_up {
            // propagate a carry leftwards
            let mut i = keep;
            loop {
                if i == 0 {
                    digits.insert(0, 1);
                    break;
                }
                i -= 1;
                if digits[i] == 9 {
                    digits[i] = 0;
                } else {
                    digits[i] += 1;
                    break;
                }
            }
        }
    } else {
        while digits.len() < keep {
            digits.push(0);
        }
    }
    // Reassemble: the fractional part is the last `dp` digits.
    let total = digits.len();
    let int_len = total - dp;
    let int_str: String = digits[..int_len].iter().map(|d| (d + b'0') as char).collect();
    let int_str = int_str.trim_start_matches('0');
    let int_str = if int_str.is_empty() { "0" } else { int_str };
    let out = if dp == 0 {
        int_str.to_string()
    } else {
        let frac_str: String = digits[int_len..].iter().map(|d| (d + b'0') as char).collect();
        format!("{int_str}.{frac_str}")
    };
    // Preserve the sign even when the magnitude rounds to zero: Python's Decimal keeps -0 (float -0.0),
    // so a negative input rounding to zero must be "-0", not "0", to be BYTE-identical.
    if neg {
        format!("-{out}")
    } else {
        out
    }
}

#[pymodule]
fn rdp_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(parse_ticks, m)?)?;
    m.add_function(wrap_pyfunction!(round_decimal, m)?)?;
    Ok(())
}
