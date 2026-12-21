#!/usr/bin/env rust
//! Lightweight deterministic candidate separation gate for virtual-cell pipelines.
//! Zero external crates: includes a small JSON parser/writer, SHA-256, Linux CPU pinning.
//! Existing project files are read-only; all outputs go to --out-dir.

use std::collections::{BTreeMap, BTreeSet};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process;
use std::time::Instant;

const GATE_VERSION: &str = "0.1.0";
const CANDIDATES_SCHEMA: &str = "drylab.candidate_gate.candidates.v1";
const MODELS_SCHEMA: &str = "drylab.candidate_gate.models.v1";
const RULES_SCHEMA: &str = "drylab.candidate_gate.rules.v1";
const RESULT_SCHEMA: &str = "drylab.candidate_gate.result.v1";

// ---------------------------------------------------------------------------
// Minimal JSON value / parser / canonical serializers
// ---------------------------------------------------------------------------
#[derive(Clone, Debug, PartialEq)]
enum Json {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<Json>),
    Obj(BTreeMap<String, Json>),
}

impl Json {
    fn as_obj(&self) -> Result<&BTreeMap<String, Json>, String> {
        match self {
            Json::Obj(m) => Ok(m),
            _ => Err("expected JSON object".to_string()),
        }
    }
    fn as_arr(&self) -> Result<&Vec<Json>, String> {
        match self {
            Json::Arr(v) => Ok(v),
            _ => Err("expected JSON array".to_string()),
        }
    }
    fn as_str(&self) -> Result<&str, String> {
        match self {
            Json::Str(s) => Ok(s),
            _ => Err("expected JSON string".to_string()),
        }
    }
    fn as_f64(&self) -> Result<f64, String> {
        match self {
            Json::Num(n) => Ok(*n),
            _ => Err("expected JSON number".to_string()),
        }
    }
    fn as_bool(&self) -> Result<bool, String> {
        match self {
            Json::Bool(b) => Ok(*b),
            _ => Err("expected JSON boolean".to_string()),
        }
    }
    fn get(&self, key: &str) -> Option<&Json> {
        match self {
            Json::Obj(m) => m.get(key),
            _ => None,
        }
    }
    fn obj(map: BTreeMap<String, Json>) -> Json {
        Json::Obj(map)
    }
    fn s(v: &str) -> Json {
        Json::Str(v.to_string())
    }
    fn n(v: f64) -> Json {
        Json::Num(v)
    }
}

struct Parser<'a> {
    b: &'a [u8],
    p: usize,
}

impl<'a> Parser<'a> {
    fn new(b: &'a [u8]) -> Self {
        Parser { b, p: 0 }
    }
    fn ws(&mut self) {
        while self.p < self.b.len() && matches!(self.b[self.p], b' ' | b'\n' | b'\r' | b'\t') {
            self.p += 1;
        }
    }
    fn parse(mut self) -> Result<Json, String> {
        self.ws();
        let v = self.value()?;
        self.ws();
        if self.p != self.b.len() {
            return Err(format!("trailing bytes in JSON at byte {}", self.p));
        }
        Ok(v)
    }
    fn value(&mut self) -> Result<Json, String> {
        self.ws();
        if self.p >= self.b.len() {
            return Err("unexpected end of JSON".to_string());
        }
        match self.b[self.p] {
            b'{' => self.object(),
            b'[' => self.array(),
            b'"' => Ok(Json::Str(self.string()?)),
            b't' => {
                self.literal(b"true")?;
                Ok(Json::Bool(true))
            }
            b'f' => {
                self.literal(b"false")?;
                Ok(Json::Bool(false))
            }
            b'n' => {
                self.literal(b"null")?;
                Ok(Json::Null)
            }
            b'-' | b'0'..=b'9' => self.number(),
            c => Err(format!("unexpected byte {} at byte {}", c, self.p)),
        }
    }
    fn literal(&mut self, lit: &[u8]) -> Result<(), String> {
        if self.b[self.p..].starts_with(lit) {
            self.p += lit.len();
            Ok(())
        } else {
            Err(format!("invalid literal at byte {}", self.p))
        }
    }
    fn object(&mut self) -> Result<Json, String> {
        self.p += 1;
        let mut m = BTreeMap::new();
        self.ws();
        if self.p < self.b.len() && self.b[self.p] == b'}' {
            self.p += 1;
            return Ok(Json::Obj(m));
        }
        loop {
            self.ws();
            if self.p >= self.b.len() || self.b[self.p] != b'"' {
                return Err(format!("expected object key at byte {}", self.p));
            }
            let k = self.string()?;
            self.ws();
            if self.p >= self.b.len() || self.b[self.p] != b':' {
                return Err(format!("expected ':' at byte {}", self.p));
            }
            self.p += 1;
            let v = self.value()?;
            if m.insert(k.clone(), v).is_some() {
                return Err(format!("duplicate JSON object key '{}'", k));
            }
            self.ws();
            if self.p >= self.b.len() {
                return Err("unterminated object".to_string());
            }
            match self.b[self.p] {
                b',' => {
                    self.p += 1;
                }
                b'}' => {
                    self.p += 1;
                    break;
                }
                _ => return Err(format!("expected ',' or '}}' at byte {}", self.p)),
            }
        }
        Ok(Json::Obj(m))
    }
    fn array(&mut self) -> Result<Json, String> {
        self.p += 1;
        let mut v = Vec::new();
        self.ws();
        if self.p < self.b.len() && self.b[self.p] == b']' {
            self.p += 1;
            return Ok(Json::Arr(v));
        }
        loop {
            let item = self.value()?;
            v.push(item);
            self.ws();
            if self.p >= self.b.len() {
                return Err("unterminated array".to_string());
            }
            match self.b[self.p] {
                b',' => {
                    self.p += 1;
                }
                b']' => {
                    self.p += 1;
                    break;
                }
                _ => return Err(format!("expected ',' or ']' at byte {}", self.p)),
            }
        }
        Ok(Json::Arr(v))
    }
    fn hex4(&self, at: usize) -> Result<u32, String> {
        if at + 4 > self.b.len() {
            return Err("truncated \\u escape".to_string());
        }
        let mut v = 0u32;
        for i in 0..4 {
            let c = self.b[at + i];
            let d = match c {
                b'0'..=b'9' => (c - b'0') as u32,
                b'a'..=b'f' => (c - b'a' + 10) as u32,
                b'A'..=b'F' => (c - b'A' + 10) as u32,
                _ => return Err("invalid hex in \\u escape".to_string()),
            };
            v = (v << 4) | d;
        }
        Ok(v)
    }
    fn string(&mut self) -> Result<String, String> {
        self.p += 1;
        let mut out: Vec<u8> = Vec::new();
        loop {
            if self.p >= self.b.len() {
                return Err("unterminated string".to_string());
            }
            let c = self.b[self.p];
            self.p += 1;
            match c {
                b'"' => break,
                b'\\' => {
                    if self.p >= self.b.len() {
                        return Err("truncated escape".to_string());
                    }
                    let e = self.b[self.p];
                    self.p += 1;
                    match e {
                        b'"' => out.push(b'"'),
                        b'\\' => out.push(b'\\'),
                        b'/' => out.push(b'/'),
                        b'b' => out.push(8),
                        b'f' => out.push(12),
                        b'n' => out.push(b'\n'),
                        b'r' => out.push(b'\r'),
                        b't' => out.push(b'\t'),
                        b'u' => {
                            let cp = self.hex4(self.p)?;
                            self.p += 4;
                            let code = if (0xD800..=0xDBFF).contains(&cp) {
                                if self.p + 6 <= self.b.len() && self.b[self.p] == b'\\' && self.b[self.p + 1] == b'u' {
                                    let lo = self.hex4(self.p + 2)?;
                                    self.p += 6;
                                    if (0xDC00..=0xDFFF).contains(&lo) {
                                        0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00)
                                    } else {
                                        return Err("invalid surrogate pair".to_string());
                                    }
                                } else {
                                    return Err("unpaired high surrogate".to_string());
                                }
                            } else {
                                cp
                            };
                            let ch = char::from_u32(code).ok_or_else(|| "invalid unicode code point".to_string())?;
                            let mut buf = [0u8; 4];
                            out.extend_from_slice(ch.encode_utf8(&mut buf).as_bytes());
                        }
                        _ => return Err(format!("invalid escape '\\{}'", e as char)),
                    }
                }
                b if b < 0x20 => return Err(format!("control character in string at byte {}", self.p - 1)),
                b => out.push(b),
            }
        }
        String::from_utf8(out).map_err(|_| "invalid UTF-8 in JSON string".to_string())
    }
    fn number(&mut self) -> Result<Json, String> {
        let start = self.p;
        while self.p < self.b.len()
            && matches!(self.b[self.p], b'-' | b'+' | b'0'..=b'9' | b'.' | b'e' | b'E')
        {
            self.p += 1;
        }
        let s = std::str::from_utf8(&self.b[start..self.p]).map_err(|_| "invalid number bytes".to_string())?;
        let v: f64 = s.parse::<f64>().map_err(|_| format!("invalid number '{}'", s))?;
        if !v.is_finite() {
            return Err(format!("non-finite number '{}'", s));
        }
        Ok(Json::Num(v))
    }
}

fn parse_json_bytes(b: &[u8]) -> Result<Json, String> {
    Parser::new(b).parse()
}

fn escape_str(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

fn fmt_num(n: f64) -> String {
    if n == 0.0 {
        "0".to_string()
    } else if n.fract() == 0.0 && n.abs() < 1e15 {
        format!("{:.0}", n)
    } else {
        // Rust f64 Display is shortest round-trip deterministic formatting.
        format!("{}", n)
    }
}

fn write_compact(v: &Json, out: &mut String) {
    match v {
        Json::Null => out.push_str("null"),
        Json::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Json::Num(n) => out.push_str(&fmt_num(*n)),
        Json::Str(s) => escape_str(s, out),
        Json::Arr(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_compact(x, out);
            }
            out.push(']');
        }
        Json::Obj(m) => {
            out.push('{');
            for (i, (k, x)) in m.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                escape_str(k, out);
                out.push(':');
                write_compact(x, out);
            }
            out.push('}');
        }
    }
}

fn write_pretty_indent(v: &Json, out: &mut String, indent: usize) {
    let pad = "  ".repeat(indent);
    let pad_in = "  ".repeat(indent + 1);
    match v {
        Json::Arr(a) => {
            if a.is_empty() {
                out.push_str("[]");
                return;
            }
            let simple = a.iter().all(|x| matches!(x, Json::Num(_) | Json::Str(_) | Json::Bool(_) | Json::Null));
            if simple {
                write_compact(v, out);
                return;
            }
            out.push_str("[\n");
            for (i, x) in a.iter().enumerate() {
                out.push_str(&pad_in);
                write_pretty_indent(x, out, indent + 1);
                if i + 1 < a.len() {
                    out.push(',');
                }
                out.push('\n');
            }
            out.push_str(&pad);
            out.push(']');
        }
        Json::Obj(m) => {
            if m.is_empty() {
                out.push_str("{}");
                return;
            }
            out.push_str("{\n");
            for (i, (k, x)) in m.iter().enumerate() {
                out.push_str(&pad_in);
                escape_str(k, out);
                out.push_str(": ");
                write_pretty_indent(x, out, indent + 1);
                if i + 1 < m.len() {
                    out.push(',');
                }
                out.push('\n');
            }
            out.push_str(&pad);
            out.push('}');
        }
        _ => write_compact(v, out),
    }
}

fn pretty_json(v: &Json) -> String {
    let mut s = String::new();
    write_pretty_indent(v, &mut s, 0);
    s.push('\n');
    s
}

fn compact_json(v: &Json) -> String {
    let mut s = String::new();
    write_compact(v, &mut s);
    s
}

// ---------------------------------------------------------------------------
// SHA-256 (FIPS 180-4), no external crates
// ---------------------------------------------------------------------------
const K256: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256_hex(data: &[u8]) -> String {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());
    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K256[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut out = String::with_capacity(64);
    for x in h {
        out.push_str(&format!("{:08x}", x));
    }
    out
}

// ---------------------------------------------------------------------------
// Linux runtime helpers: CPU0 pin, /proc/self/status, sysfs thermal
// ---------------------------------------------------------------------------
#[cfg(unix)]
#[repr(C)]
struct CpuSet {
    bits: [u64; 16],
}

#[cfg(unix)]
extern "C" {
    fn sched_setaffinity(pid: i32, cpusetsize: usize, mask: *const CpuSet) -> i32;
}

fn proc_status_field(name: &str) -> Option<String> {
    let s = fs::read_to_string("/proc/self/status").ok()?;
    for line in s.lines() {
        if let Some(rest) = line.strip_prefix(&format!("{}:", name)) {
            return Some(rest.trim().to_string());
        }
    }
    None
}

fn pin_cpu0() -> Result<String, String> {
    #[cfg(unix)]
    {
        let mut set = CpuSet { bits: [0; 16] };
        set.bits[0] = 1;
        let rc = unsafe { sched_setaffinity(0, std::mem::size_of::<CpuSet>(), &set) };
        if rc != 0 {
            return Err(format!("sched_setaffinity(CPU0) failed: {}", std::io::Error::last_os_error()));
        }
    }
    let allowed = proc_status_field("Cpus_allowed_list").unwrap_or_else(|| "unknown".to_string());
    if allowed != "0" {
        return Err(format!("CPU pin failed: Cpus_allowed_list='{}' (expected '0')", allowed));
    }
    Ok(allowed)
}

fn peak_rss_kb() -> u64 {
    proc_status_field("VmHWM")
        .or_else(|| proc_status_field("VmRSS"))
        .and_then(|s| s.split_whitespace().next().and_then(|x| x.parse::<u64>().ok()))
        .unwrap_or(0)
}

fn read_temp_c(path: &str) -> Option<f64> {
    let s = fs::read_to_string(path).ok()?;
    let v: f64 = s.trim().parse().ok()?;
    Some(v / 1000.0)
}

fn read_thermal_c() -> Option<f64> {
    let paths = [
        "/sys/class/hwmon/hwmon5/temp1_input",
        "/sys/class/hwmon/hwmon6/temp1_input",
        "/sys/class/drm/card1/device/hwmon/hwmon4/temp1_input",
    ];
    paths.iter().find_map(|p| read_temp_c(p))
}

// ---------------------------------------------------------------------------
// Policy model structs and parsing
// ---------------------------------------------------------------------------
#[derive(Clone)]
struct LicensePolicy {
    public_allowed: Vec<String>,
    restricted_patterns: Vec<String>,
    restricted_personal_allowed: bool,
    restricted_public_allowed: bool,
    unknown_personal_allowed: bool,
    unknown_public_allowed: bool,
    check_upstream: bool,
    attribution_required: bool,
}

#[derive(Clone)]
struct DataPolicy {
    public_allowed_data_licenses: Vec<String>,
    require_data_license_for_public: bool,
    attribution_required: bool,
}

#[derive(Clone)]
struct KindGate {
    required_fields: Vec<String>,
    allowed_values: BTreeMap<String, Vec<Json>>,
    min: BTreeMap<String, f64>,
    max: BTreeMap<String, f64>,
    top_k: usize,
    rank_by: String,
    rank_order_desc: bool,
    public_require_data_license_allowed: bool,
}

#[derive(Clone)]
struct Rules {
    license_policy: LicensePolicy,
    data_policy: DataPolicy,
    gates: BTreeMap<String, KindGate>,
}

#[derive(Clone)]
struct ModelInput {
    id: String,
    name: String,
    repo_id: String,
    license: Option<String>,
    license_evidence: String,
    upstream_models: Vec<String>,
    local_files: Option<f64>,
    notes: String,
}

#[derive(Clone)]
struct CandidateInput {
    id: String,
    kind: String,
    name: String,
    attributes: BTreeMap<String, Json>,
    model_refs: Vec<String>,
    data_licenses: Vec<String>,
    source: String,
}

#[derive(Clone, Debug)]
struct ModelDecision {
    id: String,
    name: String,
    repo_id: String,
    license_raw: String,
    license_normalized: String,
    classification: String,
    public_release_allowed: bool,
    personal_research_allowed: bool,
    requires_legal_review: bool,
    exclusion_reasons: Vec<String>,
    personal_exclusion_reasons: Vec<String>,
    upstream_models: Vec<String>,
    license_evidence: String,
    local_files: Option<f64>,
    notes: String,
}

fn normalize(s: &str) -> String {
    let mut out = String::new();
    let mut prev_dash = false;
    for ch in s.trim().to_lowercase().chars() {
        let c = match ch {
            '_' | ' ' | '/' => '-',
            other => other,
        };
        if c == '-' {
            if !prev_dash && !out.is_empty() {
                out.push('-');
                prev_dash = true;
            }
        } else {
            out.push(c);
            prev_dash = false;
        }
    }
    while out.ends_with('-') {
        out.pop();
    }
    out
}

fn get_str_req(obj: &BTreeMap<String, Json>, key: &str, ctx: &str) -> Result<String, String> {
    obj.get(key)
        .ok_or_else(|| format!("{}: missing required field '{}'", ctx, key))?
        .as_str()
        .map(|s| s.to_string())
        .map_err(|e| format!("{}.{}: {}", ctx, key, e))
}

fn get_bool_opt(obj: &BTreeMap<String, Json>, key: &str, default: bool, ctx: &str) -> Result<bool, String> {
    match obj.get(key) {
        None => Ok(default),
        Some(v) => v.as_bool().map_err(|e| format!("{}.{}: {}", ctx, key, e)),
    }
}

fn get_str_array(obj: &BTreeMap<String, Json>, key: &str, ctx: &str, required: bool) -> Result<Vec<String>, String> {
    match obj.get(key) {
        None => {
            if required {
                Err(format!("{}: missing required field '{}'", ctx, key))
            } else {
                Ok(Vec::new())
            }
        }
        Some(v) => {
            let arr = v.as_arr().map_err(|e| format!("{}.{}: {}", ctx, key, e))?;
            let mut out = Vec::new();
            for (i, x) in arr.iter().enumerate() {
                out.push(x.as_str().map_err(|e| format!("{}.{}[{}]: {}", ctx, key, i, e))?.to_string());
            }
            Ok(out)
        }
    }
}

fn parse_rules(root: &Json) -> Result<Rules, String> {
    let obj = root.as_obj().map_err(|e| format!("rules: {}", e))?;
    let schema = get_str_req(obj, "schema", "rules")?;
    if schema != RULES_SCHEMA {
        return Err(format!("rules: schema must be '{}', got '{}'", RULES_SCHEMA, schema));
    }
    let lp_obj = obj
        .get("license_policy")
        .ok_or_else(|| "rules: missing 'license_policy'".to_string())?
        .as_obj()
        .map_err(|e| format!("rules.license_policy: {}", e))?;
    let public_allowed = get_str_array(lp_obj, "public_allowed_licenses", "rules.license_policy", true)?
        .into_iter()
        .map(|s| normalize(&s))
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>();
    if public_allowed.is_empty() {
        return Err("rules.license_policy.public_allowed_licenses must be non-empty".to_string());
    }
    let restricted_patterns_raw = get_str_array(lp_obj, "restricted_license_patterns", "rules.license_policy", true)?;
    let restricted_patterns = restricted_patterns_raw
        .iter()
        .map(|s| normalize(s))
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>();
    let restricted_models = lp_obj
        .get("restricted_models")
        .ok_or_else(|| "rules.license_policy: missing 'restricted_models'".to_string())?
        .as_obj()
        .map_err(|e| format!("rules.license_policy.restricted_models: {}", e))?;
    let unknown_license = lp_obj
        .get("unknown_license")
        .ok_or_else(|| "rules.license_policy: missing 'unknown_license'".to_string())?
        .as_obj()
        .map_err(|e| format!("rules.license_policy.unknown_license: {}", e))?;
    let license_policy = LicensePolicy {
        public_allowed,
        restricted_patterns,
        restricted_personal_allowed: get_bool_opt(restricted_models, "personal_research_allowed", true, "rules.license_policy.restricted_models")?,
        restricted_public_allowed: get_bool_opt(restricted_models, "public_release_allowed", false, "rules.license_policy.restricted_models")?,
        unknown_personal_allowed: get_bool_opt(unknown_license, "personal_research_allowed", true, "rules.license_policy.unknown_license")?,
        unknown_public_allowed: get_bool_opt(unknown_license, "public_release_allowed", false, "rules.license_policy.unknown_license")?,
        check_upstream: get_bool_opt(lp_obj, "check_upstream_models", true, "rules.license_policy")?,
        attribution_required: get_bool_opt(lp_obj, "public_attribution_required", true, "rules.license_policy")?,
    };

    let dp_obj = obj
        .get("data_policy")
        .ok_or_else(|| "rules: missing 'data_policy'".to_string())?
        .as_obj()
        .map_err(|e| format!("rules.data_policy: {}", e))?;
    let data_policy = DataPolicy {
        public_allowed_data_licenses: get_str_array(dp_obj, "public_allowed_data_licenses", "rules.data_policy", true)?
            .into_iter()
            .map(|s| normalize(&s))
            .collect(),
        require_data_license_for_public: get_bool_opt(dp_obj, "require_data_license_for_public", true, "rules.data_policy")?,
        attribution_required: get_bool_opt(dp_obj, "public_attribution_required", true, "rules.data_policy")?,
    };

    let gates_obj = obj
        .get("perturbation_gates")
        .ok_or_else(|| "rules: missing 'perturbation_gates'".to_string())?
        .as_obj()
        .map_err(|e| format!("rules.perturbation_gates: {}", e))?;
    if gates_obj.is_empty() {
        return Err("rules.perturbation_gates must be non-empty".to_string());
    }
    let mut gates = BTreeMap::new();
    for (kind, gv) in gates_obj {
        let g = gv
            .as_obj()
            .map_err(|e| format!("rules.perturbation_gates.{}: {}", kind, e))?;
        let ctx = format!("rules.perturbation_gates.{}", kind);
        let required_fields = get_str_array(g, "required_fields", &ctx, false)?;
        let mut allowed_values = BTreeMap::new();
        if let Some(av) = g.get("allowed_values") {
            let avo = av.as_obj().map_err(|e| format!("{}.allowed_values: {}", ctx, e))?;
            for (field, vals) in avo {
                let arr = vals.as_arr().map_err(|e| format!("{}.allowed_values.{}: {}", ctx, field, e))?;
                if arr.is_empty() {
                    return Err(format!("{}.allowed_values.{} must be non-empty", ctx, field));
                }
                for v in arr {
                    if !matches!(v, Json::Str(_) | Json::Num(_) | Json::Bool(_)) {
                        return Err(format!("{}.allowed_values.{} values must be string/number/bool", ctx, field));
                    }
                }
                allowed_values.insert(field.clone(), arr.clone());
            }
        }
        let mut min = BTreeMap::new();
        let mut max = BTreeMap::new();
        for (which, target) in [("min", &mut min), ("max", &mut max)] {
            if let Some(mv) = g.get(which) {
                let mo = mv.as_obj().map_err(|e| format!("{}.{}: {}", ctx, which, e))?;
                for (field, val) in mo {
                    let n = val.as_f64().map_err(|e| format!("{}.{}.{}: {}", ctx, which, field, e))?;
                    target.insert(field.clone(), n);
                }
            }
        }
        let top_k_f = g
            .get("top_k")
            .ok_or_else(|| format!("{}: missing 'top_k'", ctx))?
            .as_f64()
            .map_err(|e| format!("{}.top_k: {}", ctx, e))?;
        if top_k_f < 1.0 || top_k_f.fract() != 0.0 || top_k_f > 1_000_000.0 {
            return Err(format!("{}.top_k must be a positive integer", ctx));
        }
        let rank_by = get_str_req(g, "rank_by", &ctx)?;
        if rank_by.trim().is_empty() {
            return Err(format!("{}.rank_by must be non-empty", ctx));
        }
        let rank_order = g
            .get("rank_order")
            .map(|v| v.as_str())
            .transpose()
            .map_err(|e| format!("{}.rank_order: {}", ctx, e))?
            .unwrap_or("asc")
            .to_string();
        let rank_order_desc = match rank_order.as_str() {
            "asc" => false,
            "desc" => true,
            other => return Err(format!("{}.rank_order must be 'asc' or 'desc', got '{}'", ctx, other)),
        };
        let public_require_data_license_allowed = get_bool_opt(g, "public_require_data_license_allowed", true, &ctx)?;
        gates.insert(
            kind.clone(),
            KindGate {
                required_fields,
                allowed_values,
                min,
                max,
                top_k: top_k_f as usize,
                rank_by,
                rank_order_desc,
                public_require_data_license_allowed,
            },
        );
    }
    Ok(Rules { license_policy, data_policy, gates })
}

fn parse_models(root: &Json) -> Result<Vec<ModelInput>, String> {
    let obj = root.as_obj().map_err(|e| format!("models: {}", e))?;
    let schema = get_str_req(obj, "schema", "models")?;
    if schema != MODELS_SCHEMA {
        return Err(format!("models: schema must be '{}', got '{}'", MODELS_SCHEMA, schema));
    }
    let arr = obj
        .get("models")
        .ok_or_else(|| "models: missing 'models'".to_string())?
        .as_arr()
        .map_err(|e| format!("models.models: {}", e))?;
    if arr.is_empty() {
        return Err("models.models must be non-empty".to_string());
    }
    let mut out = Vec::new();
    let mut seen = BTreeSet::new();
    for (i, mv) in arr.iter().enumerate() {
        let ctx = format!("models.models[{}]", i);
        let m = mv.as_obj().map_err(|e| format!("{}: {}", ctx, e))?;
        let id = get_str_req(m, "id", &ctx)?;
        if id.trim().is_empty() {
            return Err(format!("{}: id must be non-empty", ctx));
        }
        if !seen.insert(id.clone()) {
            return Err(format!("duplicate model id '{}'", id));
        }
        let name = m
            .get("name")
            .and_then(|v| v.as_str().ok())
            .unwrap_or(&id)
            .to_string();
        let repo_id = m
            .get("repo_id")
            .and_then(|v| v.as_str().ok())
            .unwrap_or("")
            .to_string();
        let license = match m.get("license") {
            None | Some(Json::Null) => None,
            Some(v) => Some(v.as_str().map_err(|e| format!("{}.license: {}", ctx, e))?.to_string()),
        };
        let license_evidence = m
            .get("license_evidence")
            .and_then(|v| v.as_str().ok())
            .unwrap_or("")
            .to_string();
        let upstream_models = match m.get("upstream_models") {
            None | Some(Json::Null) => Vec::new(),
            Some(v) => {
                let a = v.as_arr().map_err(|e| format!("{}.upstream_models: {}", ctx, e))?;
                let mut ups = Vec::new();
                for (j, x) in a.iter().enumerate() {
                    ups.push(x.as_str().map_err(|e| format!("{}.upstream_models[{}]: {}", ctx, j, e))?.to_string());
                }
                ups
            }
        };
        let local_files = match m.get("local_files") {
            None | Some(Json::Null) => None,
            Some(v) => Some(v.as_f64().map_err(|e| format!("{}.local_files: {}", ctx, e))?),
        };
        let notes = m.get("notes").and_then(|v| v.as_str().ok()).unwrap_or("").to_string();
        out.push(ModelInput { id, name, repo_id, license, license_evidence, upstream_models, local_files, notes });
    }
    // Validate upstream refs exist.
    for m in &out {
        for up in &m.upstream_models {
            if !seen.contains(up) {
                return Err(format!("model '{}' references unknown upstream model '{}'", m.id, up));
            }
        }
    }
    Ok(out)
}

fn parse_candidates(root: &Json) -> Result<Vec<CandidateInput>, String> {
    let obj = root.as_obj().map_err(|e| format!("candidates: {}", e))?;
    let schema = get_str_req(obj, "schema", "candidates")?;
    if schema != CANDIDATES_SCHEMA {
        return Err(format!("candidates: schema must be '{}', got '{}'", CANDIDATES_SCHEMA, schema));
    }
    let arr = obj
        .get("candidates")
        .ok_or_else(|| "candidates: missing 'candidates'".to_string())?
        .as_arr()
        .map_err(|e| format!("candidates.candidates: {}", e))?;
    if arr.is_empty() {
        return Err("candidates.candidates must be non-empty".to_string());
    }
    let mut out = Vec::new();
    let mut seen = BTreeSet::new();
    for (i, cv) in arr.iter().enumerate() {
        let ctx = format!("candidates.candidates[{}]", i);
        let c = cv.as_obj().map_err(|e| format!("{}: {}", ctx, e))?;
        let id = get_str_req(c, "id", &ctx)?;
        if id.trim().is_empty() {
            return Err(format!("{}: id must be non-empty", ctx));
        }
        if !seen.insert(id.clone()) {
            return Err(format!("duplicate candidate id '{}'", id));
        }
        let kind = get_str_req(c, "kind", &ctx)?;
        if kind.trim().is_empty() {
            return Err(format!("{}: kind must be non-empty", ctx));
        }
        let name = c.get("name").and_then(|v| v.as_str().ok()).unwrap_or(&id).to_string();
        let attributes = c
            .get("attributes")
            .ok_or_else(|| format!("{}: missing 'attributes'", ctx))?
            .as_obj()
            .map_err(|e| format!("{}.attributes: {}", ctx, e))?
            .clone();
        let model_refs = match c.get("model_refs") {
            None | Some(Json::Null) => Vec::new(),
            Some(v) => {
                let a = v.as_arr().map_err(|e| format!("{}.model_refs: {}", ctx, e))?;
                let mut refs = Vec::new();
                for (j, x) in a.iter().enumerate() {
                    refs.push(x.as_str().map_err(|e| format!("{}.model_refs[{}]: {}", ctx, j, e))?.to_string());
                }
                refs
            }
        };
        let mut data_licenses = Vec::new();
        if let Some(dl) = c.get("data_license") {
            if !matches!(dl, Json::Null) {
                data_licenses.push(dl.as_str().map_err(|e| format!("{}.data_license: {}", ctx, e))?.to_string());
            }
        }
        if let Some(dls) = c.get("data_licenses") {
            if !matches!(dls, Json::Null) {
                let a = dls.as_arr().map_err(|e| format!("{}.data_licenses: {}", ctx, e))?;
                for (j, x) in a.iter().enumerate() {
                    data_licenses.push(x.as_str().map_err(|e| format!("{}.data_licenses[{}]: {}", ctx, j, e))?.to_string());
                }
            }
        }
        data_licenses.sort();
        data_licenses.dedup();
        let source = c.get("source").and_then(|v| v.as_str().ok()).unwrap_or("").to_string();
        out.push(CandidateInput { id, kind, name, attributes, model_refs, data_licenses, source });
    }
    Ok(out)
}

// ---------------------------------------------------------------------------
// License and data-license evaluation
// ---------------------------------------------------------------------------
fn license_allowed(norm_lic: &str, lp: &LicensePolicy) -> bool {
    lp.public_allowed.iter().any(|a| a == norm_lic)
}

fn license_is_unknown(raw: &str, norm_lic: &str) -> bool {
    raw.trim().is_empty()
        || norm_lic.is_empty()
        || norm_lic == "unknown"
        || norm_lic == "unspecified"
        || norm_lic.contains("unknown")
        || norm_lic.contains("unspecified")
        || norm_lic.starts_with("internal")
        || norm_lic.contains("no-license")
}

fn evaluate_model_license(
    id: &str,
    models: &BTreeMap<String, ModelInput>,
    lp: &LicensePolicy,
    stack: &mut BTreeSet<String>,
) -> Result<ModelDecision, String> {
    let m = models.get(id).ok_or_else(|| format!("unknown model id '{}'", id))?;
    let raw = m.license.clone().unwrap_or_default();
    let norm_lic = normalize(&raw);
    let mut exclusion_reasons: BTreeSet<String> = BTreeSet::new();
    let mut personal_exclusion_reasons: BTreeSet<String> = BTreeSet::new();
    let mut public_allowed: bool;
    let mut personal_allowed: bool;
    let mut requires_review = false;

    if license_is_unknown(&raw, &norm_lic) {
        public_allowed = lp.unknown_public_allowed;
        personal_allowed = lp.unknown_personal_allowed;
        requires_review = true;
        let shown = if raw.trim().is_empty() { "<missing>".to_string() } else { raw.trim().to_string() };
        exclusion_reasons.insert(format!("unknown_or_unspecified_model_license:{}", shown));
    } else if license_allowed(&norm_lic, lp) {
        public_allowed = true;
        personal_allowed = true;
    } else if let Some(pat) = lp.restricted_patterns.iter().find(|p| norm_lic.contains(p.as_str())) {
        let _ = pat;
        public_allowed = lp.restricted_public_allowed;
        personal_allowed = lp.restricted_personal_allowed;
        exclusion_reasons.insert(format!("restricted_model_license:{}", raw.trim()));
    } else {
        // Fail-closed on unclassified licenses.
        public_allowed = lp.unknown_public_allowed;
        personal_allowed = lp.unknown_personal_allowed;
        requires_review = true;
        exclusion_reasons.insert(format!("unclassified_model_license:{}", raw.trim()));
    }
    if !public_allowed && !exclusion_reasons.iter().any(|r| r.starts_with("restricted_") || r.starts_with("unknown_") || r.starts_with("unclassified_")) {
        exclusion_reasons.insert(format!("license_policy_public_excluded:{}", raw.trim()));
    }
    if !personal_allowed {
        personal_exclusion_reasons.insert(format!("license_policy_research_excluded:{}", raw.trim()));
    }

    // Upstream dependency check (cycle-safe).
    if lp.check_upstream && !m.upstream_models.is_empty() {
        if !stack.insert(id.to_string()) {
            return Err(format!("cycle in upstream_models at model '{}'", id));
        }
        for up_id in &m.upstream_models {
            let up = evaluate_model_license(up_id, models, lp, stack)?;
            if !up.public_release_allowed {
                public_allowed = false;
                for r in &up.exclusion_reasons {
                    exclusion_reasons.insert(format!("upstream_public_exclusion:{}:{}", up_id, r));
                }
                if up.exclusion_reasons.is_empty() {
                    exclusion_reasons.insert(format!("upstream_public_exclusion:{}", up_id));
                }
            }
            if !up.personal_research_allowed {
                personal_allowed = false;
                for r in &up.personal_exclusion_reasons {
                    personal_exclusion_reasons.insert(format!("upstream_research_exclusion:{}:{}", up_id, r));
                }
                if up.personal_exclusion_reasons.is_empty() {
                    personal_exclusion_reasons.insert(format!("upstream_research_exclusion:{}", up_id));
                }
            }
            requires_review = requires_review || up.requires_legal_review;
        }
        stack.remove(id);
    }
    let classification = if !personal_allowed {
        "rejected"
    } else if public_allowed {
        "public_allowed"
    } else {
        "private_research_only"
    };
    Ok(ModelDecision {
        id: m.id.clone(),
        name: m.name.clone(),
        repo_id: m.repo_id.clone(),
        license_raw: raw,
        license_normalized: norm_lic,
        classification: classification.to_string(),
        public_release_allowed: public_allowed,
        personal_research_allowed: personal_allowed,
        requires_legal_review: requires_review && public_allowed == false,
        exclusion_reasons: exclusion_reasons.into_iter().collect(),
        personal_exclusion_reasons: personal_exclusion_reasons.into_iter().collect(),
        upstream_models: m.upstream_models.clone(),
        license_evidence: m.license_evidence.clone(),
        local_files: m.local_files,
        notes: m.notes.clone(),
    })
}

#[derive(Clone)]
struct CandidateEval {
    input: CandidateInput,
    rank_value: Option<f64>,
    rank_value_json: Option<Json>,
    policy_rejection_reasons: BTreeSet<String>,
    public_exclusion_reasons: BTreeSet<String>,
    personal_exclusion_reasons: BTreeSet<String>,
    data_license_obligations: BTreeSet<String>,
    requires_legal_review: bool,
    model_public_flags: BTreeMap<String, bool>,
    rank: Option<usize>,
    selected: bool,
    decision: String,
}

fn json_value_eq(a: &Json, b: &Json) -> bool {
    match (a, b) {
        (Json::Str(x), Json::Str(y)) => x == y,
        (Json::Num(x), Json::Num(y)) => (x - y).abs() <= 1e-12,
        (Json::Bool(x), Json::Bool(y)) => x == y,
        (Json::Null, Json::Null) => true,
        _ => false,
    }
}

fn attr_display(v: &Json) -> String {
    match v {
        Json::Str(s) => s.clone(),
        Json::Num(n) => fmt_num(*n),
        Json::Bool(b) => b.to_string(),
        Json::Null => "null".to_string(),
        _ => compact_json(v),
    }
}

fn evaluate_candidate_policy(c: &CandidateInput, gate: &KindGate, rules: &Rules, model_decisions: &BTreeMap<String, ModelDecision>) -> CandidateEval {
    let mut policy_rejection_reasons: BTreeSet<String> = BTreeSet::new();
    let mut public_exclusion_reasons: BTreeSet<String> = BTreeSet::new();
    let mut personal_exclusion_reasons: BTreeSet<String> = BTreeSet::new();
    let mut data_license_obligations: BTreeSet<String> = BTreeSet::new();
    let mut requires_legal_review = false;

    // Required fields.
    for f in &gate.required_fields {
        if !c.attributes.contains_key(f) {
            policy_rejection_reasons.insert(format!("missing_attribute:{}", f));
        }
    }
    // Allowed values.
    for (field, allowed) in &gate.allowed_values {
        match c.attributes.get(field) {
            None => {
                policy_rejection_reasons.insert(format!("missing_attribute:{}", field));
            }
            Some(actual) => {
                if !allowed.iter().any(|a| json_value_eq(a, actual)) {
                    let allowed_s: Vec<String> = allowed.iter().map(attr_display).collect();
                    policy_rejection_reasons.insert(format!(
                        "disallowed_value:{}={} (allowed: {})",
                        field,
                        attr_display(actual),
                        allowed_s.join("|")
                    ));
                }
            }
        }
    }
    // Min/max numeric bounds.
    for (field, bound) in &gate.min {
        match c.attributes.get(field) {
            None => {
                policy_rejection_reasons.insert(format!("missing_attribute:{}", field));
            }
            Some(v) => match v.as_f64() {
                Ok(n) => {
                    if n < *bound {
                        policy_rejection_reasons.insert(format!("below_min:{}={} (min {})", field, fmt_num(n), fmt_num(*bound)));
                    }
                }
                Err(_) => {
                    policy_rejection_reasons.insert(format!("attribute_not_numeric:{}", field));
                }
            },
        }
    }
    for (field, bound) in &gate.max {
        match c.attributes.get(field) {
            None => {
                policy_rejection_reasons.insert(format!("missing_attribute:{}", field));
            }
            Some(v) => match v.as_f64() {
                Ok(n) => {
                    if n > *bound {
                        policy_rejection_reasons.insert(format!("above_max:{}={} (max {})", field, fmt_num(n), fmt_num(*bound)));
                    }
                }
                Err(_) => {
                    policy_rejection_reasons.insert(format!("attribute_not_numeric:{}", field));
                }
            },
        }
    }
    // Rank field must be numeric if policy otherwise passes.
    let mut rank_value_json = None;
    let mut rank_value = None;
    match c.attributes.get(&gate.rank_by) {
        Some(v) => match v.as_f64() {
            Ok(n) => {
                rank_value = Some(n);
                rank_value_json = Some(v.clone());
            }
            Err(_) => {
                policy_rejection_reasons.insert(format!("rank_field_not_numeric:{}", gate.rank_by));
            }
        },
        None => {
            policy_rejection_reasons.insert(format!("rank_field_missing:{}", gate.rank_by));
        }
    }

    // Data license public clearance.
    if gate.public_require_data_license_allowed || rules.data_policy.require_data_license_for_public {
        if c.data_licenses.is_empty() {
            public_exclusion_reasons.insert("data_license_missing".to_string());
        } else {
            for dl in &c.data_licenses {
                let ndl = normalize(dl);
                let allowed = rules.data_policy.public_allowed_data_licenses.iter().any(|a| *a == ndl);
                if !allowed {
                    public_exclusion_reasons.insert(format!("data_license_not_public_cleared:{}", dl));
                }
                if ndl.contains("by-sa") || ndl.contains("share-alike") {
                    data_license_obligations.insert("share_alike".to_string());
                    data_license_obligations.insert("attribution".to_string());
                } else if ndl.contains("by") || ndl.contains("attribution") {
                    data_license_obligations.insert("attribution".to_string());
                }
            }
        }
        if rules.data_policy.attribution_required && !data_license_obligations.is_empty() {
            data_license_obligations.insert("attribution".to_string());
        }
    }

    // Model refs license check.
    let mut model_public_flags = BTreeMap::new();
    for mref in &c.model_refs {
        if let Some(md) = model_decisions.get(mref) {
            model_public_flags.insert(mref.clone(), md.public_release_allowed);
            if !md.public_release_allowed {
                for r in &md.exclusion_reasons {
                    public_exclusion_reasons.insert(format!("model_public_exclusion:{}:{}", mref, r));
                }
                if md.exclusion_reasons.is_empty() {
                    public_exclusion_reasons.insert(format!("model_public_exclusion:{}", mref));
                }
            }
            if !md.personal_research_allowed {
                personal_exclusion_reasons.insert(format!("model_research_exclusion:{}", mref));
            }
            requires_legal_review = requires_legal_review || md.requires_legal_review;
        } else {
            // Parser validates refs; defensive fail-closed.
            public_exclusion_reasons.insert(format!("model_ref_missing:{}", mref));
            personal_exclusion_reasons.insert(format!("model_ref_missing:{}", mref));
            requires_legal_review = true;
        }
    }

    CandidateEval {
        input: c.clone(),
        rank_value,
        rank_value_json,
        policy_rejection_reasons,
        public_exclusion_reasons,
        personal_exclusion_reasons,
        data_license_obligations,
        requires_legal_review,
        model_public_flags,
        rank: None,
        selected: false,
        decision: "rejected".to_string(),
    }
}

fn finalize_rankings(evals: &mut Vec<CandidateEval>, rules: &Rules) -> Result<(), String> {
    let mut by_kind: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (i, ev) in evals.iter().enumerate() {
        let gate = match rules.gates.get(&ev.input.kind) {
            Some(g) => g,
            None => continue,
        };
        // Candidates that fail policy or research eligibility are rejected; do not rank.
        if !ev.policy_rejection_reasons.is_empty() || !ev.personal_exclusion_reasons.is_empty() {
            continue;
        }
        if ev.rank_value.is_none() {
            continue;
        }
        let _ = gate;
        by_kind.entry(ev.input.kind.clone()).or_default().push(i);
    }
    for (kind, mut idxs) in by_kind {
        let gate = rules.gates.get(&kind).unwrap();
        idxs.sort_by(|&a, &b| {
            let va = evals[a].rank_value.unwrap_or(f64::NAN);
            let vb = evals[b].rank_value.unwrap_or(f64::NAN);
            let ord = if gate.rank_order_desc {
                vb.partial_cmp(&va).unwrap_or(std::cmp::Ordering::Equal)
            } else {
                va.partial_cmp(&vb).unwrap_or(std::cmp::Ordering::Equal)
            };
            if ord != std::cmp::Ordering::Equal {
                ord
            } else {
                evals[a].input.id.cmp(&evals[b].input.id)
            }
        });
        for (pos, idx) in idxs.into_iter().enumerate() {
            let rank = pos + 1;
            let ev = &mut evals[idx];
            ev.rank = Some(rank);
            if rank <= gate.top_k {
                ev.selected = true;
                if ev.public_exclusion_reasons.is_empty() {
                    ev.decision = "public".to_string();
                } else if ev.personal_exclusion_reasons.is_empty() {
                    ev.decision = "private_only".to_string();
                } else {
                    ev.decision = "rejected".to_string();
                }
            } else {
                ev.selected = false;
                ev.decision = "rejected".to_string();
                ev.policy_rejection_reasons
                    .insert(format!("below_top_k:rank={}>top_k={} by {} {}", rank, gate.top_k, gate.rank_by, if gate.rank_order_desc { "desc" } else { "asc" }));
            }
        }
    }
    // Any candidates not in by_kind are rejected; if no rejection reason, add a fail-closed one.
    for ev in evals.iter_mut() {
        if ev.selected {
            continue;
        }
        ev.decision = "rejected".to_string();
        if ev.policy_rejection_reasons.is_empty() && ev.personal_exclusion_reasons.is_empty() && rules.gates.contains_key(&ev.input.kind) {
            // Could happen if policy passed but rank was filtered; should be handled above.
            ev.policy_rejection_reasons.insert("not_selected".to_string());
        }
        if !rules.gates.contains_key(&ev.input.kind) {
            ev.policy_rejection_reasons.insert(format!("no_policy_rule_for_kind:{}", ev.input.kind));
        }
    }
    // Sort deterministic output order by kind, id.
    evals.sort_by(|a, b| {
        a.input
            .kind
            .cmp(&b.input.kind)
            .then_with(|| a.input.id.cmp(&b.input.id))
    });
    Ok(())
}

// ---------------------------------------------------------------------------
// JSON rendering helpers for decisions
// ---------------------------------------------------------------------------
fn strings_to_json(set: &BTreeSet<String>) -> Json {
    Json::Arr(set.iter().map(|s| Json::s(s)).collect())
}

fn opt_num_json(v: Option<f64>) -> Json {
    match v {
        Some(n) => Json::n(n),
        None => Json::Null,
    }
}

fn model_decision_json(md: &ModelDecision) -> Json {
    let mut m = BTreeMap::new();
    m.insert("id".to_string(), Json::s(&md.id));
    m.insert("name".to_string(), Json::s(&md.name));
    m.insert("repo_id".to_string(), Json::s(&md.repo_id));
    m.insert("license_raw".to_string(), Json::s(&md.license_raw));
    m.insert("license_normalized".to_string(), Json::s(&md.license_normalized));
    m.insert("classification".to_string(), Json::s(&md.classification));
    m.insert("public_release_allowed".to_string(), Json::Bool(md.public_release_allowed));
    m.insert("personal_research_allowed".to_string(), Json::Bool(md.personal_research_allowed));
    m.insert("requires_legal_review".to_string(), Json::Bool(md.requires_legal_review));
    m.insert(
        "exclusion_reasons".to_string(),
        Json::Arr(md.exclusion_reasons.iter().map(|s| Json::s(s)).collect()),
    );
    m.insert(
        "personal_exclusion_reasons".to_string(),
        Json::Arr(md.personal_exclusion_reasons.iter().map(|s| Json::s(s)).collect()),
    );
    m.insert(
        "upstream_models".to_string(),
        Json::Arr(md.upstream_models.iter().map(|s| Json::s(s)).collect()),
    );
    m.insert("license_evidence".to_string(), Json::s(&md.license_evidence));
    m.insert("local_files".to_string(), opt_num_json(md.local_files));
    m.insert("notes".to_string(), Json::s(&md.notes));
    Json::obj(m)
}

fn candidate_decision_json(ev: &CandidateEval) -> Json {
    let mut m = BTreeMap::new();
    m.insert("id".to_string(), Json::s(&ev.input.id));
    m.insert("kind".to_string(), Json::s(&ev.input.kind));
    m.insert("name".to_string(), Json::s(&ev.input.name));
    m.insert("decision".to_string(), Json::s(&ev.decision));
    m.insert("selected".to_string(), Json::Bool(ev.selected));
    m.insert("public_release_allowed".to_string(), Json::Bool(ev.decision == "public"));
    m.insert(
        "personal_research_allowed".to_string(),
        Json::Bool(ev.selected && ev.personal_exclusion_reasons.is_empty()),
    );
    m.insert("rank".to_string(), match ev.rank { Some(r) => Json::n(r as f64), None => Json::Null });
    m.insert("rank_value".to_string(), ev.rank_value_json.clone().unwrap_or(Json::Null));
    m.insert(
        "public_exclusion_reasons".to_string(),
        strings_to_json(&ev.public_exclusion_reasons),
    );
    m.insert(
        "personal_exclusion_reasons".to_string(),
        strings_to_json(&ev.personal_exclusion_reasons),
    );
    m.insert(
        "rejection_reasons".to_string(),
        strings_to_json(&ev.policy_rejection_reasons),
    );
    m.insert(
        "data_license_obligations".to_string(),
        strings_to_json(&ev.data_license_obligations),
    );
    m.insert("requires_legal_review".to_string(), Json::Bool(ev.requires_legal_review));
    m.insert(
        "model_public_flags".to_string(),
        Json::Obj(ev.model_public_flags.iter().map(|(k, v)| (k.clone(), Json::Bool(*v))).collect()),
    );
    m.insert("source".to_string(), Json::s(&ev.input.source));
    m.insert(
        "data_licenses".to_string(),
        Json::Arr(ev.input.data_licenses.iter().map(|s| Json::s(s)).collect()),
    );
    m.insert("attributes".to_string(), Json::Obj(ev.input.attributes.clone()));
    Json::obj(m)
}

fn count_map_json(map: &BTreeMap<String, usize>) -> Json {
    Json::Obj(map.iter().map(|(k, v)| (k.clone(), Json::n(*v as f64))).collect())
}

fn bump(map: &mut BTreeMap<String, usize>, key: &str) {
    *map.entry(key.to_string()).or_insert(0) += 1;
}

// ---------------------------------------------------------------------------
// Main gate run
// ---------------------------------------------------------------------------
struct Args {
    candidates: PathBuf,
    rules: PathBuf,
    models: PathBuf,
    out_dir: PathBuf,
}

fn parse_args() -> Result<Args, String> {
    let mut candidates = None;
    let mut rules = None;
    let mut models = None;
    let mut out_dir = None;
    let argv: Vec<String> = env::args().skip(1).collect();
    let mut i = 0;
    while i < argv.len() {
        let key = argv[i].as_str();
        let take = |i: &mut usize| -> Result<String, String> {
            *i += 1;
            if *i >= argv.len() {
                return Err(format!("missing value for {}", key));
            }
            Ok(argv[*i].clone())
        };
        match key {
            "--candidates" => candidates = Some(PathBuf::from(take(&mut i)?)),
            "--rules" => rules = Some(PathBuf::from(take(&mut i)?)),
            "--models" => models = Some(PathBuf::from(take(&mut i)?)),
            "--out-dir" => out_dir = Some(PathBuf::from(take(&mut i)?)),
            "--help" | "-h" => {
                return Err("usage: candidate-gate --candidates <json> --rules <json> --models <json> --out-dir <dir>".to_string());
            }
            other => return Err(format!("unknown argument '{}'", other)),
        }
        i += 1;
    }
    Ok(Args {
        candidates: candidates.ok_or_else(|| "missing --candidates".to_string())?,
        rules: rules.ok_or_else(|| "missing --rules".to_string())?,
        models: models.ok_or_else(|| "missing --models".to_string())?,
        out_dir: out_dir.ok_or_else(|| "missing --out-dir".to_string())?,
    })
}

fn read_input(path: &Path, label: &str) -> Result<(Vec<u8>, String), String> {
    let bytes = fs::read(path).map_err(|e| format!("cannot read {} '{}': {}", label, path.display(), e))?;
    let hash = sha256_hex(&bytes);
    Ok((bytes, hash))
}

fn make_markdown(result: &Json, models: &[ModelDecision], evals: &[CandidateEval], rules: &Rules) -> String {
    let mut out = String::new();
    out.push_str("# Virtual-cell candidate separation gate — summary\n\n");
    out.push_str(&format!("- Result schema: `{}`\n", RESULT_SCHEMA));
    out.push_str(&format!("- Gate version: `{}`\n", GATE_VERSION));
    if let Some(inputs) = result.get("inputs") {
        if let Json::Obj(m) = inputs {
            for k in ["candidates_sha256", "rules_sha256", "models_sha256"] {
                if let Some(Json::Str(v)) = m.get(k) {
                    out.push_str(&format!("- `{}`: `{}`\n", k, v));
                }
            }
        }
    }
    if let Some(Json::Str(h)) = result.get("output_payload_sha256") {
        out.push_str(&format!("- `output_payload_sha256`: `{}`\n", h));
    }
    out.push_str("\n## License and release policy\n\n");
    out.push_str(&format!(
        "- Public allowed model licenses: {}\n",
        rules.license_policy.public_allowed.join(", ")
    ));
    out.push_str(&format!(
        "- Restricted license patterns: {}\n",
        rules.license_policy.restricted_patterns.join(", ")
    ));
    out.push_str(&format!(
        "- Restricted models: personal research allowed = `{}`, public release allowed = `{}`\n",
        rules.license_policy.restricted_personal_allowed, rules.license_policy.restricted_public_allowed
    ));
    out.push_str(&format!(
        "- Unknown/unclassified licenses: personal research allowed = `{}`, public release allowed = `{}` (fail-closed)\n",
        rules.license_policy.unknown_personal_allowed, rules.license_policy.unknown_public_allowed
    ));
    out.push_str("\n## Model candidate separation\n\n");
    out.push_str("| model | license (local evidence) | public release | personal research | reasons |\n");
    out.push_str("|---|---|---|---|---|\n");
    for md in models {
        let reasons = if md.exclusion_reasons.is_empty() { "-".to_string() } else { md.exclusion_reasons.join("; ") };
        out.push_str(&format!(
            "| {} | {} | {} | {} | {} |\n",
            md.id,
            md.license_raw.replace('|', "/"),
            md.public_release_allowed,
            md.personal_research_allowed,
            reasons.replace('|', "/")
        ));
    }
    if let Some(sum) = result.get("summary") {
        if let Some(csum) = sum.get("candidates") {
            out.push_str("\n## Perturbation candidate summary\n\n");
            out.push_str("| kind | total | selected | public | private_only | rejected |\n|---|---|---|---|---|---|\n");
            if let Some(Json::Num(total)) = csum.get("total") {
                out.push_str(&format!(
                    "| all | {} | {} | {} | {} | {} |\n",
                    total,
                    csum.get("selected").and_then(|v| if let Json::Num(n) = v { Some(*n as usize) } else { None }).unwrap_or(0),
                    csum.get("public").and_then(|v| if let Json::Num(n) = v { Some(*n as usize) } else { None }).unwrap_or(0),
                    csum.get("private_only").and_then(|v| if let Json::Num(n) = v { Some(*n as usize) } else { None }).unwrap_or(0),
                    csum.get("rejected").and_then(|v| if let Json::Num(n) = v { Some(*n as usize) } else { None }).unwrap_or(0),
                ));
            }
            if let Some(Json::Obj(kinds)) = csum.get("by_kind") {
                for (k, v) in kinds {
                    if let Json::Obj(ko) = v {
                        let g = |name: &str| -> usize {
                            ko.get(name).and_then(|x| if let Json::Num(n) = x { Some(*n as usize) } else { None }).unwrap_or(0)
                        };
                        out.push_str(&format!("| {} | {} | {} | {} | {} | {} |\n", k, g("total"), g("selected"), g("public"), g("private_only"), g("rejected")));
                    }
                }
            }
        }
    }
    out.push_str("\n## Policy rules applied\n\n");
    for (kind, g) in &rules.gates {
        out.push_str(&format!(
            "- `{}`: top_k={}, rank_by=`{}` ({})\n",
            kind,
            g.top_k,
            g.rank_by,
            if g.rank_order_desc { "desc" } else { "asc" }
        ));
        if !g.required_fields.is_empty() {
            out.push_str(&format!("  - required_fields: {}\n", g.required_fields.join(", ")));
        }
        if !g.min.is_empty() || !g.max.is_empty() {
            let mins: Vec<String> = g.min.iter().map(|(k, v)| format!("{}>={}", k, fmt_num(*v))).collect();
            let maxs: Vec<String> = g.max.iter().map(|(k, v)| format!("{}<={}", k, fmt_num(*v))).collect();
            out.push_str(&format!("  - bounds: {}\n", mins.into_iter().chain(maxs).collect::<Vec<_>>().join(", ")));
        }
        if !g.allowed_values.is_empty() {
            let av: Vec<String> = g
                .allowed_values
                .iter()
                .map(|(k, vals)| format!("{} in [{}]", k, vals.iter().map(attr_display).collect::<Vec<_>>().join(", ")))
                .collect();
            out.push_str(&format!("  - allowed_values: {}\n", av.join("; ")));
        }
    }

    out.push_str("\n## Public candidates\n\n");
    let mut public: Vec<&CandidateEval> = evals.iter().filter(|e| e.decision == "public").collect();
    public.sort_by_key(|e| (e.input.kind.clone(), e.rank.unwrap_or(usize::MAX), e.input.id.clone()));
    if public.is_empty() {
        out.push_str("- none\n");
    } else {
        for ev in public.iter().take(60) {
            out.push_str(&format!(
                "- `{}` {} rank={} {}={} obligations={}\n",
                ev.input.kind,
                ev.input.name,
                ev.rank.unwrap_or(0),
                rules.gates.get(&ev.input.kind).map(|g| g.rank_by.as_str()).unwrap_or(""),
                ev.rank_value.map(fmt_num).unwrap_or_else(|| "-".to_string()),
                if ev.data_license_obligations.is_empty() { "none".to_string() } else { ev.data_license_obligations.iter().cloned().collect::<Vec<_>>().join(",") }
            ));
        }
        if public.len() > 60 {
            out.push_str(&format!("- ... {} more public candidates\n", public.len() - 60));
        }
    }
    out.push_str("\n## Private-only candidates (personal research allowed, public excluded)\n\n");
    let mut private: Vec<&CandidateEval> = evals.iter().filter(|e| e.decision == "private_only").collect();
    private.sort_by_key(|e| (e.input.kind.clone(), e.rank.unwrap_or(usize::MAX), e.input.id.clone()));
    if private.is_empty() {
        out.push_str("- none\n");
    } else {
        let mut by_kind: BTreeMap<String, usize> = BTreeMap::new();
        for ev in &private {
            bump(&mut by_kind, &ev.input.kind);
        }
        let summary: Vec<String> = by_kind.iter().map(|(k, v)| format!("{}={}", k, v)).collect();
        out.push_str(&format!("- count: {} ({})\n", private.len(), summary.join(", ")));
        for ev in private.iter().take(10) {
            let reason = ev.public_exclusion_reasons.iter().next().cloned().unwrap_or_else(|| "public_exclusion".to_string());
            out.push_str(&format!(
                "- `{}` {} rank={} reason=`{}`\n",
                ev.input.kind,
                ev.input.name,
                ev.rank.unwrap_or(0),
                reason
            ));
        }
        if private.len() > 10 {
            out.push_str(&format!("- ... {} more private-only candidates\n", private.len() - 10));
        }
    }
    out.push_str("\n## Exclusion reason counts\n\n");
    if let Some(sum) = result.get("summary") {
        for key in ["model_public_exclusion_reason_counts", "candidate_public_exclusion_reason_counts", "candidate_rejection_reason_counts"] {
            if let Some(Json::Obj(counts)) = sum.get(key) {
                out.push_str(&format!("### {}\n\n", key));
                if counts.is_empty() {
                    out.push_str("- none\n");
                } else {
                    for (r, c) in counts {
                        out.push_str(&format!("- `{}`: {}\n", r, attr_display(c)));
                    }
                }
                out.push('\n');
            }
        }
    }
    out.push_str("## Notes and limits\n\n");
    out.push_str("- License facts come only from local model-store metadata/README files. Unknown or unclassified licenses fail closed for public release and require legal review.\n");
    out.push_str("- Restricted-license models can stay in the personal-research output, but every such candidate is marked `private_only` with an explicit exclusion reason and cannot enter public output.\n");
    out.push_str("- Candidate policy bounds are transparent screening rules, not biological efficacy claims.\n");
    out.push_str("- Same input files produce the same canonical `output_payload_sha256`; runtime metrics live only in `state.json`.\n");
    out
}

fn run() -> Result<(), (i32, String)> {
    let args = parse_args().map_err(|e| (2, e))?;
    let start = Instant::now();
    let thermal_start = read_thermal_c();
    let affinity = pin_cpu0().map_err(|e| (3, e))?;

    // Read inputs + hash raw bytes.
    let (cand_bytes, cand_sha) = read_input(&args.candidates, "candidates").map_err(|e| (2, e))?;
    let (rules_bytes, rules_sha) = read_input(&args.rules, "rules").map_err(|e| (2, e))?;
    let (models_bytes, models_sha) = read_input(&args.models, "models").map_err(|e| (2, e))?;

    let cand_json = parse_json_bytes(&cand_bytes).map_err(|e| (2, format!("candidates JSON: {}", e)))?;
    let rules_json = parse_json_bytes(&rules_bytes).map_err(|e| (2, format!("rules JSON: {}", e)))?;
    let models_json = parse_json_bytes(&models_bytes).map_err(|e| (2, format!("models JSON: {}", e)))?;

    let rules = parse_rules(&rules_json).map_err(|e| (2, e))?;
    let model_inputs = parse_models(&models_json).map_err(|e| (2, e))?;
    let candidate_inputs = parse_candidates(&cand_json).map_err(|e| (2, e))?;

    // Validate candidate model refs exist.
    let model_map: BTreeMap<String, ModelInput> = model_inputs.iter().map(|m| (m.id.clone(), m.clone())).collect();
    for c in &candidate_inputs {
        for mref in &c.model_refs {
            if !model_map.contains_key(mref) {
                return Err((2, format!("candidate '{}' references unknown model '{}'", c.id, mref)));
            }
        }
    }

    // Model license decisions.
    let mut model_decisions_map: BTreeMap<String, ModelDecision> = BTreeMap::new();
    for m in &model_inputs {
        let mut stack = BTreeSet::new();
        let md = evaluate_model_license(&m.id, &model_map, &rules.license_policy, &mut stack)
            .map_err(|e| (2, e))?;
        model_decisions_map.insert(m.id.clone(), md);
    }
    let model_decisions: Vec<ModelDecision> = model_decisions_map.values().cloned().collect();

    // Candidate policy/license evaluation + ranking.
    let mut evals: Vec<CandidateEval> = Vec::new();
    for c in &candidate_inputs {
        match rules.gates.get(&c.kind) {
            Some(gate) => evals.push(evaluate_candidate_policy(c, gate, &rules, &model_decisions_map)),
            None => {
                let mut ev = evaluate_candidate_policy(
                    c,
                    &KindGate {
                        required_fields: Vec::new(),
                        allowed_values: BTreeMap::new(),
                        min: BTreeMap::new(),
                        max: BTreeMap::new(),
                        top_k: 0,
                        rank_by: "".to_string(),
                        rank_order_desc: false,
                        public_require_data_license_allowed: true,
                    },
                    &rules,
                    &model_decisions_map,
                );
                ev.policy_rejection_reasons.insert(format!("no_policy_rule_for_kind:{}", c.kind));
                evals.push(ev);
            }
        }
    }
    finalize_rankings(&mut evals, &rules).map_err(|e| (2, e))?;

    // Summaries.
    let mut model_summary = BTreeMap::new();
    let mut model_reason_counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut n_model_public = 0usize;
    let mut n_model_private = 0usize;
    let mut n_model_rejected = 0usize;
    for md in &model_decisions {
        match md.classification.as_str() {
            "public_allowed" => n_model_public += 1,
            "private_research_only" => n_model_private += 1,
            _ => n_model_rejected += 1,
        }
        for r in &md.exclusion_reasons {
            bump(&mut model_reason_counts, r);
        }
    }
    model_summary.insert("total".to_string(), Json::n(model_decisions.len() as f64));
    model_summary.insert("public".to_string(), Json::n(n_model_public as f64));
    model_summary.insert("private_only".to_string(), Json::n(n_model_private as f64));
    model_summary.insert("rejected".to_string(), Json::n(n_model_rejected as f64));

    let mut cand_public = 0usize;
    let mut cand_private = 0usize;
    let mut cand_rejected = 0usize;
    let mut cand_selected = 0usize;
    let mut cand_public_reason_counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut cand_reject_reason_counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut by_kind: BTreeMap<String, BTreeMap<String, usize>> = BTreeMap::new();
    for ev in &evals {
        let kind_counts = by_kind.entry(ev.input.kind.clone()).or_default();
        bump(kind_counts, "total");
        match ev.decision.as_str() {
            "public" => {
                cand_public += 1;
                cand_selected += 1;
                bump(kind_counts, "public");
                bump(kind_counts, "selected");
            }
            "private_only" => {
                cand_private += 1;
                cand_selected += 1;
                bump(kind_counts, "private_only");
                bump(kind_counts, "selected");
            }
            _ => {
                cand_rejected += 1;
                bump(kind_counts, "rejected");
            }
        }
        for r in &ev.public_exclusion_reasons {
            bump(&mut cand_public_reason_counts, r);
        }
        for r in &ev.policy_rejection_reasons {
            bump(&mut cand_reject_reason_counts, r);
        }
    }
    let by_kind_json = Json::Obj(
        by_kind
            .iter()
            .map(|(k, counts)| {
                (
                    k.clone(),
                    Json::Obj(counts.iter().map(|(ck, cv)| (ck.clone(), Json::n(*cv as f64))).collect()),
                )
            })
            .collect(),
    );
    let candidates_summary = Json::obj(BTreeMap::from([
        ("total".to_string(), Json::n(evals.len() as f64)),
        ("selected".to_string(), Json::n(cand_selected as f64)),
        ("public".to_string(), Json::n(cand_public as f64)),
        ("private_only".to_string(), Json::n(cand_private as f64)),
        ("rejected".to_string(), Json::n(cand_rejected as f64)),
        ("by_kind".to_string(), by_kind_json),
    ]));

    let input_summary = Json::obj(BTreeMap::from([
        ("candidates_sha256".to_string(), Json::s(&cand_sha)),
        ("rules_sha256".to_string(), Json::s(&rules_sha)),
        ("models_sha256".to_string(), Json::s(&models_sha)),
        ("candidate_count".to_string(), Json::n(evals.len() as f64)),
        ("model_count".to_string(), Json::n(model_decisions.len() as f64)),
    ]));

    let public_ids: Vec<Json> = evals.iter().filter(|e| e.decision == "public").map(|e| Json::s(&e.input.id)).collect();
    let private_ids: Vec<Json> = evals.iter().filter(|e| e.decision == "private_only").map(|e| Json::s(&e.input.id)).collect();
    let rejected_ids: Vec<Json> = evals.iter().filter(|e| e.decision == "rejected").map(|e| Json::s(&e.input.id)).collect();
    let public_model_ids: Vec<Json> = model_decisions.iter().filter(|m| m.public_release_allowed).map(|m| Json::s(&m.id)).collect();
    let private_model_ids: Vec<Json> = model_decisions.iter().filter(|m| m.classification == "private_research_only").map(|m| Json::s(&m.id)).collect();
    let rejected_model_ids: Vec<Json> = model_decisions.iter().filter(|m| m.classification == "rejected").map(|m| Json::s(&m.id)).collect();

    let policy_summary = Json::obj(BTreeMap::from([
        (
            "public_allowed_model_licenses".to_string(),
            Json::Arr(rules.license_policy.public_allowed.iter().map(|s| Json::s(s)).collect()),
        ),
        (
            "restricted_license_patterns".to_string(),
            Json::Arr(rules.license_policy.restricted_patterns.iter().map(|s| Json::s(s)).collect()),
        ),
        ("restricted_personal_research_allowed".to_string(), Json::Bool(rules.license_policy.restricted_personal_allowed)),
        ("restricted_public_release_allowed".to_string(), Json::Bool(rules.license_policy.restricted_public_allowed)),
        ("unknown_personal_research_allowed".to_string(), Json::Bool(rules.license_policy.unknown_personal_allowed)),
        ("unknown_public_release_allowed".to_string(), Json::Bool(rules.license_policy.unknown_public_allowed)),
        ("check_upstream_models".to_string(), Json::Bool(rules.license_policy.check_upstream)),
        ("public_attribution_required".to_string(), Json::Bool(rules.license_policy.attribution_required)),
        ("data_public_attribution_required".to_string(), Json::Bool(rules.data_policy.attribution_required)),
        (
            "public_allowed_data_licenses".to_string(),
            Json::Arr(rules.data_policy.public_allowed_data_licenses.iter().map(|s| Json::s(s)).collect()),
        ),
    ]));

    let summary = Json::obj(BTreeMap::from([
        ("models".to_string(), Json::obj(model_summary)),
        ("candidates".to_string(), candidates_summary),
        ("model_public_exclusion_reason_counts".to_string(), count_map_json(&model_reason_counts)),
        ("candidate_public_exclusion_reason_counts".to_string(), count_map_json(&cand_public_reason_counts)),
        ("candidate_rejection_reason_counts".to_string(), count_map_json(&cand_reject_reason_counts)),
    ]));

    let mut result_map = BTreeMap::new();
    result_map.insert("schema".to_string(), Json::s(RESULT_SCHEMA));
    result_map.insert("gate_version".to_string(), Json::s(GATE_VERSION));
    result_map.insert("inputs".to_string(), input_summary);
    result_map.insert("license_policy".to_string(), policy_summary);
    result_map.insert("summary".to_string(), summary);
    result_map.insert("model_classification".to_string(), Json::obj(BTreeMap::from([
        ("public_model_ids".to_string(), Json::Arr(public_model_ids)),
        ("private_only_model_ids".to_string(), Json::Arr(private_model_ids)),
        ("rejected_model_ids".to_string(), Json::Arr(rejected_model_ids)),
        ("models".to_string(), Json::Arr(model_decisions.iter().map(model_decision_json).collect())),
    ])));
    result_map.insert("candidate_classification".to_string(), Json::obj(BTreeMap::from([
        ("public_candidate_ids".to_string(), Json::Arr(public_ids)),
        ("private_only_candidate_ids".to_string(), Json::Arr(private_ids)),
        ("rejected_candidate_ids".to_string(), Json::Arr(rejected_ids)),
        ("candidates".to_string(), Json::Arr(evals.iter().map(candidate_decision_json).collect())),
    ])));
    // Canonical payload hash over all decision content (excluding the hash field itself).
    let result_without_hash = Json::obj(result_map.clone());
    let payload_hash = sha256_hex(compact_json(&result_without_hash).as_bytes());
    result_map.insert("output_payload_sha256".to_string(), Json::s(&payload_hash));
    let result_json = Json::obj(result_map);

    // Output writes (atomic).
    fs::create_dir_all(&args.out_dir).map_err(|e| (3, format!("cannot create out dir '{}': {}", args.out_dir.display(), e)))?;
    let result_path = args.out_dir.join("gate_result.json");
    let tmp = args.out_dir.join("gate_result.json.tmp");
    let pretty = pretty_json(&result_json);
    fs::write(&tmp, pretty.as_bytes()).map_err(|e| (3, format!("cannot write temp result: {}", e)))?;
    fs::rename(&tmp, &result_path).map_err(|e| (3, format!("cannot rename result: {}", e)))?;
    let result_file_sha = sha256_hex(pretty.as_bytes());

    let md = make_markdown(&result_json, &model_decisions, &evals, &rules);
    fs::write(args.out_dir.join("SUMMARY.md"), md.as_bytes()).map_err(|e| (3, format!("cannot write SUMMARY.md: {}", e)))?;

    let elapsed_ms = start.elapsed().as_secs_f64() * 1000.0;
    let thermal_end = read_thermal_c();
    let peak_kb = peak_rss_kb();
    let state = Json::obj(BTreeMap::from([
        ("status".to_string(), Json::s("complete")),
        ("gate_version".to_string(), Json::s(GATE_VERSION)),
        ("input_candidates".to_string(), Json::s(&args.candidates.to_string_lossy())),
        ("input_rules".to_string(), Json::s(&args.rules.to_string_lossy())),
        ("input_models".to_string(), Json::s(&args.models.to_string_lossy())),
        ("candidates_sha256".to_string(), Json::s(&cand_sha)),
        ("rules_sha256".to_string(), Json::s(&rules_sha)),
        ("models_sha256".to_string(), Json::s(&models_sha)),
        ("output_payload_sha256".to_string(), Json::s(&payload_hash)),
        ("output_file_sha256".to_string(), Json::s(&result_file_sha)),
        ("cpu_affinity".to_string(), Json::s(&affinity)),
        ("peak_rss_kb".to_string(), Json::n(peak_kb as f64)),
        ("thermal_start_c".to_string(), opt_num_json(thermal_start)),
        ("thermal_end_c".to_string(), opt_num_json(thermal_end)),
        ("elapsed_ms".to_string(), Json::n(elapsed_ms)),
        ("counts".to_string(), result_json.get("summary").unwrap().clone()),
    ]));
    fs::write(args.out_dir.join("state.json"), pretty_json(&state).as_bytes()).map_err(|e| (3, format!("cannot write state.json: {}", e)))?;

    let log = format!(
        "candidate-gate {} start\ninput candidates={} rules={} models={}\nvalidation=PASS\nmodels: total={} public={} private_only={} rejected={}\ncandidates: total={} selected={} public={} private_only={} rejected={}\noutput_payload_sha256={}\noutput_file_sha256={}\ncpu_affinity={}\npeak_rss_kb={}\nthermal_start_c={:?} thermal_end_c={:?}\nelapsed_ms={:.3}\nstatus=complete\n",
        GATE_VERSION,
        args.candidates.display(),
        args.rules.display(),
        args.models.display(),
        model_decisions.len(),
        n_model_public,
        n_model_private,
        n_model_rejected,
        evals.len(),
        cand_selected,
        cand_public,
        cand_private,
        cand_rejected,
        payload_hash,
        result_file_sha,
        affinity,
        peak_kb,
        thermal_start,
        thermal_end,
        elapsed_ms
    );
    fs::write(args.out_dir.join("run.log"), log.as_bytes()).map_err(|e| (3, format!("cannot write run.log: {}", e)))?;

    println!("status=complete models={} public_models={} private_models={} candidates={} selected={} public_candidates={} private_candidates={} rejected_candidates={} output_payload_sha256={} peak_rss_kb={} elapsed_ms={:.2}",
        model_decisions.len(), n_model_public, n_model_private, evals.len(), cand_selected, cand_public, cand_private, cand_rejected, payload_hash, peak_kb, elapsed_ms);
    Ok(())
}

fn main() {
    match run() {
        Ok(()) => {}
        Err((code, msg)) => {
            eprintln!("candidate-gate error (exit {}): {}", code, msg);
            process::exit(code);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_vectors() {
        assert_eq!(sha256_hex(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
        assert_eq!(sha256_hex(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
        assert_eq!(
            sha256_hex(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );
    }

    #[test]
    fn json_roundtrip() {
        let s = br#"{"b":[1,2.5,true,null,"x\ny"],"a":{"z":-3,"u":"\u00e9"}}"#;
        let v = parse_json_bytes(s).unwrap();
        let c = compact_json(&v);
        assert_eq!(c, r#"{"a":{"u":"é","z":-3},"b":[1,2.5,true,null,"x\ny"]}"#);
        let v2 = parse_json_bytes(c.as_bytes()).unwrap();
        assert_eq!(v, v2);
    }

    #[test]
    fn json_rejects_duplicate_and_bad() {
        assert!(parse_json_bytes(br#"{"a":1,"a":2}"#).is_err());
        assert!(parse_json_bytes(br#"{"a":NaN}"#).is_err());
        assert!(parse_json_bytes(br#"{"a":1} trailing"#).is_err());
    }

    #[test]
    fn normalize_license() {
        assert_eq!(normalize(" Apache-2.0 "), "apache-2.0");
        assert_eq!(normalize("Health AI Developer Foundations"), "health-ai-developer-foundations");
        assert_eq!(normalize("AGPL-3.0"), "agpl-3.0");
    }

    #[test]
    fn license_unknown_detection() {
        assert!(license_is_unknown("unknown", "unknown"));
        assert!(license_is_unknown("internal-no-license-file", "internal-no-license-file"));
        assert!(license_is_unknown("", ""));
        assert!(!license_is_unknown("Apache-2.0", "apache-2.0"));
        assert!(!license_is_unknown("AGPL-3.0", "agpl-3.0"));
    }
}
