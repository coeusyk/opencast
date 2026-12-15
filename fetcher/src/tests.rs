//! Behaviour tests. Every request goes to a local server on 127.0.0.1, never to Lichess.

use crate::client::{build_client, rate_limit_wait, Settings, Stop, Summary, Waits};
use crate::{month_range, run};
use chrono::{DateTime, TimeZone, Utc};
use serde_json::{json, Value};
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

// ---------- local server ----------

#[derive(Clone, Debug)]
struct Seen {
    target: String,
    auth: Option<String>,
}

struct Server {
    url: String,
    seen: Arc<Mutex<Vec<Seen>>>,
}

impl Server {
    fn count(&self) -> usize {
        self.seen.lock().unwrap().len()
    }
}

/// The handler gets the 0-based request number and the request target, and returns the raw response bytes.
fn serve(handler: impl Fn(usize, &str) -> Vec<u8> + Send + 'static) -> Server {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let url = format!("http://{}/lichess", listener.local_addr().unwrap());
    let seen = Arc::new(Mutex::new(Vec::new()));
    let seen2 = seen.clone();
    std::thread::spawn(move || {
        for (n, stream) in listener.incoming().enumerate() {
            let mut stream = match stream {
                Ok(s) => s,
                Err(_) => break,
            };
            stream.set_read_timeout(Some(Duration::from_secs(5))).ok();
            let mut buf = Vec::new();
            let mut chunk = [0u8; 1024];
            while !buf.windows(4).any(|w| w == b"\r\n\r\n") {
                match stream.read(&mut chunk) {
                    Ok(0) | Err(_) => break,
                    Ok(k) => buf.extend_from_slice(&chunk[..k]),
                }
            }
            let text = String::from_utf8_lossy(&buf).to_string();
            let target = text.split_whitespace().nth(1).unwrap_or("").to_string();
            let auth = text
                .lines()
                .find(|l| l.to_ascii_lowercase().starts_with("authorization:"))
                .map(|l| l.split_once(':').unwrap().1.trim().to_string());
            seen2.lock().unwrap().push(Seen { target: target.clone(), auth });
            let _ = stream.write_all(&handler(n, &target));
        }
    });
    Server { url, seen }
}

fn http(status: u16, headers: &str, body: &str) -> Vec<u8> {
    format!(
        "HTTP/1.1 {status} X\r\nContent-Length: {}\r\nConnection: close\r\n{headers}\r\n{body}",
        body.len()
    )
    .into_bytes()
}

fn month_json(w: u64, d: u64, b: u64) -> Value {
    json!({"white": w, "draws": d, "black": b, "moves": [], "topGames": []})
}

fn ok(w: u64, d: u64, b: u64) -> Vec<u8> {
    http(200, "", &month_json(w, d, b).to_string())
}

fn status(code: u16) -> Vec<u8> {
    http(code, "", "{}")
}

fn month_of(target: &str) -> String {
    target.split("since=").nth(1).unwrap().split('&').next().unwrap().to_string()
}

// ---------- environment ----------

struct TempDir(PathBuf);

impl TempDir {
    fn new() -> Self {
        static N: AtomicUsize = AtomicUsize::new(0);
        let p = std::env::temp_dir().join(format!(
            "opencast-fetcher-test-{}-{}",
            std::process::id(),
            N.fetch_add(1, Ordering::SeqCst)
        ));
        std::fs::create_dir_all(&p).unwrap();
        TempDir(p)
    }
    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn no_waits() -> Waits {
    let z = Duration::ZERO;
    Waits {
        pause: z,
        backoff: [z; 4],
        rate_limit: [z; 4],
        rate_limit_min: z,
        retry_after_max: Duration::from_secs(900),
    }
}

fn settings(server: &Server, dir: &TempDir) -> Settings {
    Settings {
        base_url: server.url.clone(),
        data_dir: dir.path().to_path_buf(),
        rating: 2000,
        speed: "blitz".into(),
        min_games: 0,
        refresh_before: None,
        max_requests: 0,
        request_log: None,
        waits: no_waits(),
    }
}

fn openings(ecos: &[&str]) -> Vec<(String, String)> {
    ecos.iter().map(|e| (e.to_string(), "e2e4".to_string())).collect()
}

fn months(ms: &[&str]) -> Vec<String> {
    ms.iter().map(|m| m.to_string()).collect()
}

async fn go(s: &Settings, ecos: &[&str], ms: &[&str]) -> Summary {
    run(s, &build_client(None).unwrap(), &openings(ecos), &months(ms)).await
}

fn raw_path(dir: &TempDir, eco: &str) -> PathBuf {
    dir.path().join(&eco[0..1]).join(format!("{eco}.json"))
}

fn put_raw(dir: &TempDir, eco: &str, doc: &Value) -> Vec<u8> {
    let p = raw_path(dir, eco);
    std::fs::create_dir_all(p.parent().unwrap()).unwrap();
    let bytes = serde_json::to_string_pretty(doc).unwrap().into_bytes();
    std::fs::write(&p, &bytes).unwrap();
    bytes
}

fn get_raw(dir: &TempDir, eco: &str) -> Value {
    serde_json::from_slice(&std::fs::read(raw_path(dir, eco)).unwrap()).unwrap()
}

fn raw_bytes(dir: &TempDir, eco: &str) -> Vec<u8> {
    std::fs::read(raw_path(dir, eco)).unwrap()
}

fn d(y: i32, m: u32, day: u32) -> DateTime<Utc> {
    Utc.with_ymd_and_hms(y, m, day, 0, 0, 0).unwrap()
}

fn long_ago() -> Option<DateTime<Utc>> {
    Some(d(2024, 1, 1))
}

// ---------- pure functions ----------

#[test]
fn retry_after_is_used_and_raised_to_a_minute() {
    let w = Waits::standard();
    let now = d(2026, 7, 1);
    assert_eq!(rate_limit_wait(&w, Some("5"), 0, now), Some(Duration::from_secs(60)));
    assert_eq!(rate_limit_wait(&w, Some("120"), 0, now), Some(Duration::from_secs(120)));
    assert_eq!(rate_limit_wait(&w, Some("900"), 0, now), Some(Duration::from_secs(900)));
    assert_eq!(rate_limit_wait(&w, Some("901"), 0, now), None);
    assert_eq!(rate_limit_wait(&w, Some("100000"), 2, now), None);
}

#[test]
fn rate_limit_default_schedule_without_retry_after() {
    let w = Waits::standard();
    let now = d(2026, 7, 1);
    let got: Vec<u64> = (0..4).map(|i| rate_limit_wait(&w, None, i, now).unwrap().as_secs()).collect();
    assert_eq!(got, vec![60, 120, 240, 300]);
    assert_eq!(rate_limit_wait(&w, Some("soon"), 1, now), Some(Duration::from_secs(120)));
}

#[test]
fn retry_after_as_http_date() {
    let w = Waits::standard();
    let now = d(2026, 7, 1);
    let date = |secs: i64| (now + chrono::Duration::seconds(secs)).format("%a, %d %b %Y %H:%M:%S GMT").to_string();
    assert_eq!(rate_limit_wait(&w, Some(&date(300)), 0, now), Some(Duration::from_secs(300)));
    assert_eq!(rate_limit_wait(&w, Some(&date(10)), 0, now), Some(Duration::from_secs(60)));
    assert_eq!(rate_limit_wait(&w, Some(&date(-500)), 0, now), Some(Duration::from_secs(60)));
    assert_eq!(rate_limit_wait(&w, Some(&date(5000)), 0, now), None);
}

#[test]
fn the_current_month_is_refused() {
    let now = d(2026, 7, 15);
    assert!(month_range("2026-01", "2026-07", now).is_err());
    assert!(month_range("2026-01", "2026-08", now).is_err());
    assert!(month_range("2026-01", "2027-01", now).is_err());
    assert_eq!(month_range("2025-11", "2026-02", now).unwrap(), vec!["2025-11", "2025-12", "2026-01", "2026-02"]);
    assert!(month_range("2026-01", "2026-06", now).is_ok());
    assert!(month_range("garbage", "2026-06", now).is_err());
}

// ---------- requests and retries ----------

#[tokio::test]
async fn retries_after_429_then_stores() {
    let dir = TempDir::new();
    let srv = serve(|n, _| if n == 0 { http(429, "Retry-After: 0\r\n", "{}") } else { ok(60, 10, 30) });
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 2);
    assert_eq!(s.requests, 2);
    assert_eq!(s.count("stored"), 1);
    assert_eq!(s.exit_code(), 0);
    assert_eq!(get_raw(&dir, "A00")["months"]["2024-01"]["white"], 60);
}

#[tokio::test]
async fn a_retry_after_longer_than_fifteen_minutes_stops_the_run() {
    let dir = TempDir::new();
    let srv = serve(|_, _| http(429, "Retry-After: 1000\r\n", "{}"));
    let s = go(&settings(&srv, &dir), &["A00", "A01"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 1);
    assert_eq!(s.stop, Some(Stop::RetryAfterTooLong));
    assert_eq!(s.exit_code(), 3);
}

#[tokio::test]
async fn a_429_after_all_retries_stops_the_run() {
    let dir = TempDir::new();
    let srv = serve(|_, _| http(429, "", "{}"));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 5);
    assert_eq!(s.stop, Some(Stop::RateLimited));
    assert_eq!(s.exit_code(), 3);
}

#[tokio::test]
async fn unauthorized_makes_one_request_and_stops() {
    for code in [401, 403] {
        let dir = TempDir::new();
        let srv = serve(move |_, _| status(code));
        let s = go(&settings(&srv, &dir), &["A00", "A01"], &["2024-01", "2024-02"]).await;
        assert_eq!(srv.count(), 1, "status {code}");
        assert_eq!(s.stop, Some(Stop::Unauthorized));
        assert_eq!(s.exit_code(), 2);
    }
}

#[tokio::test]
async fn a_400_is_not_retried_and_the_run_continues() {
    let dir = TempDir::new();
    let srv = serve(|_, t| if month_of(t) == "2024-01" { status(400) } else { ok(5, 5, 5) });
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 2);
    assert_eq!(s.count("failed"), 1);
    assert_eq!(s.count("stored"), 1);
    assert_eq!(s.exit_code(), 1);
    let doc = get_raw(&dir, "A00");
    assert!(doc["months"].get("2024-01").is_none());
    assert!(doc["months"].get("2024-02").is_some());
}

#[tokio::test]
async fn five_503_answers_are_a_failure_and_the_run_goes_on() {
    let dir = TempDir::new();
    let srv = serve(|_, t| if month_of(t) == "2024-01" { status(503) } else { ok(5, 5, 5) });
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 6);
    assert_eq!(s.count("failed"), 1);
    assert_eq!(s.count("stored"), 1);
    assert_eq!(s.stop, None);
    assert_eq!(s.exit_code(), 1);
}

#[tokio::test]
async fn a_transient_error_then_success_is_stored() {
    let dir = TempDir::new();
    let srv = serve(|n, _| if n < 3 { status(502) } else { ok(5, 5, 5) });
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 4);
    assert_eq!(s.count("stored"), 1);
    assert_eq!(s.exit_code(), 0);
}

#[tokio::test]
async fn five_failed_months_in_a_row_stop_the_run() {
    let dir = TempDir::new();
    let srv = serve(|_, _| status(500));
    let ms = ["2024-01", "2024-02", "2024-03", "2024-04", "2024-05", "2024-06", "2024-07"];
    let s = go(&settings(&srv, &dir), &["A00"], &ms).await;
    assert_eq!(srv.count(), 25);
    assert_eq!(s.count("failed"), 5);
    assert_eq!(s.stop, Some(Stop::TooManyFailures));
    assert_eq!(s.exit_code(), 3);
}

#[tokio::test]
async fn a_success_resets_the_failure_streak() {
    let dir = TempDir::new();
    let srv = serve(|_, t| match month_of(t).as_str() {
        "2024-03" | "2024-06" => ok(5, 5, 5),
        _ => status(400),
    });
    let ms = ["2024-01", "2024-02", "2024-03", "2024-04", "2024-05", "2024-06", "2024-07", "2024-08"];
    let s = go(&settings(&srv, &dir), &["A00"], &ms).await;
    assert_eq!(s.stop, None);
    assert_eq!(s.count("failed"), 6);
    assert_eq!(s.exit_code(), 1);
}

#[tokio::test]
async fn a_cut_off_body_is_retried_and_stored_data_stays_unchanged() {
    let dir = TempDir::new();
    let before = put_raw(&dir, "A00", &json!({"_meta": {}, "eco": "A00", "months": {"2024-01": month_json(10, 0, 0)}}));
    let srv = serve(|_, _| b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\nConnection: close\r\n\r\n{\"white\":1,".to_vec());
    let mut st = settings(&srv, &dir);
    st.refresh_before = long_ago();
    let s = go(&st, &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 5);
    assert_eq!(s.count("failed"), 1);
    assert_eq!(raw_bytes(&dir, "A00"), before);
}

#[tokio::test]
async fn a_body_that_is_not_json_is_retried_and_then_stored_when_it_is_fine() {
    let dir = TempDir::new();
    let srv = serve(|n, _| if n == 0 { http(200, "", "<html>oops") } else { ok(1, 2, 3) });
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 2);
    assert_eq!(s.count("stored"), 1);
}

#[tokio::test]
async fn an_answer_without_draws_is_not_stored() {
    let dir = TempDir::new();
    let srv = serve(|_, _| http(200, "", r#"{"white": 5, "black": 5, "moves": []}"#));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 5);
    assert_eq!(s.count("failed"), 1);
    assert!(!raw_path(&dir, "A00").exists());
}

#[tokio::test]
async fn fractional_or_negative_counts_are_not_stored() {
    for body in [r#"{"white": 5.5, "draws": 1, "black": 5}"#, r#"{"white": -1, "draws": 1, "black": 5}"#] {
        let dir = TempDir::new();
        let srv = serve(move |_, _| http(200, "", body));
        let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
        assert_eq!(s.count("failed"), 1, "{body}");
        assert!(!raw_path(&dir, "A00").exists());
    }
}

#[tokio::test]
async fn moves_adding_up_to_more_than_the_total_are_not_stored() {
    let dir = TempDir::new();
    let body = json!({"white": 5, "draws": 0, "black": 5, "moves": [
        {"uci": "e2e4", "white": 6, "draws": 0, "black": 0},
        {"uci": "d2d4", "white": 5, "draws": 0, "black": 0}]})
    .to_string();
    let srv = serve(move |_, _| http(200, "", &body));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 5);
    assert_eq!(s.count("failed"), 1);
    assert!(!raw_path(&dir, "A00").exists());
}

// ---------- storing ----------

#[tokio::test]
async fn a_new_month_is_stored_with_metadata() {
    let dir = TempDir::new();
    let srv = serve(|_, _| ok(60, 10, 30));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(s.count("stored"), 1);
    let doc = get_raw(&dir, "A00");
    assert_eq!(doc["eco"], "A00");
    let c = &doc["_meta"]["collected"]["2024-01"];
    assert_eq!(c["games"], 100);
    assert_eq!(c["rating"], 2000);
    assert_eq!(c["speed"], "blitz");
    assert_eq!(c["source"], srv.url.as_str());
    let at = c["collected_at"].as_str().unwrap();
    assert_eq!(at.len(), 20);
    assert!(at.ends_with('Z'));
    assert_eq!(c["checked_at"], c["collected_at"]);
    assert!(DateTime::parse_from_rfc3339(at).is_ok());
}

#[tokio::test]
async fn stored_months_are_left_alone_without_the_refresh_flag() {
    let dir = TempDir::new();
    let before = put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(1, 0, 0)}}));
    let srv = serve(|_, _| ok(60, 10, 30));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(srv.count(), 0);
    assert_eq!(s.count("up_to_date"), 1);
    assert_eq!(raw_bytes(&dir, "A00"), before);
}

#[tokio::test]
async fn refresh_replaces_a_smaller_month_and_records_metadata() {
    let dir = TempDir::new();
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(1, 0, 0)}, "extra": [1, 2]}));
    let srv = serve(|_, _| ok(60, 10, 30));
    let mut st = settings(&srv, &dir);
    st.refresh_before = long_ago();
    let s = go(&st, &["A00"], &["2024-01"]).await;
    assert_eq!(s.count("refreshed"), 1);
    let doc = get_raw(&dir, "A00");
    assert_eq!(doc["months"]["2024-01"]["white"], 60);
    assert_eq!(doc["extra"], json!([1, 2]));
    let c = &doc["_meta"]["collected"]["2024-01"];
    assert_eq!(c["games"], 100);
    assert!(c["collected_at"].is_string() && c["checked_at"].is_string());
}

#[tokio::test]
async fn refresh_keeps_a_larger_month_and_only_sets_checked_at() {
    let dir = TempDir::new();
    let stored = json!({"eco": "A00", "months": {"2024-01": month_json(500, 0, 0)}});
    put_raw(&dir, "A00", &stored);
    let srv = serve(|_, _| ok(60, 10, 30));
    let mut st = settings(&srv, &dir);
    st.refresh_before = long_ago();
    let s = go(&st, &["A00"], &["2024-01"]).await;
    assert_eq!(s.count("kept"), 1);
    let doc = get_raw(&dir, "A00");
    assert_eq!(doc["months"], stored["months"]);
    let c = doc["_meta"]["collected"]["2024-01"].as_object().unwrap();
    assert!(c["checked_at"].is_string());
    assert_eq!(c["checked_games"], 100);
    assert!(!c.contains_key("collected_at"));
    assert_eq!(c.len(), 2);
}

#[tokio::test]
async fn refresh_keeping_the_stored_copy_leaves_an_existing_entry_intact() {
    let dir = TempDir::new();
    let entry = json!({"collected_at": "2024-02-01T00:00:00Z", "checked_at": "2024-02-01T00:00:00Z", "games": 500,
        "rating": 2000, "speed": "blitz", "source": "x"});
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(500, 0, 0)},
        "_meta": {"collected": {"2024-01": entry}}}));
    let srv = serve(|_, _| ok(1, 1, 1));
    let mut st = settings(&srv, &dir);
    st.refresh_before = Some(d(2024, 6, 1));
    go(&st, &["A00"], &["2024-01"]).await;
    let c = get_raw(&dir, "A00")["_meta"]["collected"]["2024-01"].clone();
    assert_eq!(c["collected_at"], "2024-02-01T00:00:00Z");
    assert_eq!(c["games"], 500);
    assert_eq!(c["rating"], 2000);
    assert_ne!(c["checked_at"], "2024-02-01T00:00:00Z");
    assert_eq!(c["checked_games"], 3);
}

#[tokio::test]
async fn refresh_skips_months_checked_after_the_cutoff() {
    let dir = TempDir::new();
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(5, 0, 0), "2024-02": month_json(5, 0, 0)},
        "_meta": {"collected": {"2024-01": {"checked_at": "2025-03-01T00:00:00Z"}}}}));
    let srv = serve(|_, _| ok(60, 10, 30));
    let mut st = settings(&srv, &dir);
    st.refresh_before = Some(d(2025, 1, 1));
    go(&st, &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 1);
    assert!(srv.seen.lock().unwrap()[0].target.contains("since=2024-02"));
}

#[tokio::test]
async fn a_second_run_with_the_same_cutoff_makes_no_request() {
    let dir = TempDir::new();
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(1, 0, 0), "2024-02": month_json(9000, 0, 0)}}));
    let srv = serve(|_, _| ok(60, 10, 30));
    let mut st = settings(&srv, &dir);
    st.refresh_before = long_ago();
    go(&st, &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 2);
    let s = go(&st, &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 2);
    assert_eq!(s.requests, 0);
    assert_eq!(s.count("up_to_date"), 2);
}

#[tokio::test]
async fn zero_games_never_touch_a_stored_month() {
    let dir = TempDir::new();
    let before = put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(7, 0, 0)}}));
    let srv = serve(|_, _| ok(0, 0, 0));
    let mut st = settings(&srv, &dir);
    st.refresh_before = long_ago();
    let s = go(&st, &["A00"], &["2024-01"]).await;
    assert_eq!(s.count("zero_games"), 1);
    assert_eq!(s.exit_code(), 0);
    assert_eq!(raw_bytes(&dir, "A00"), before);
}

#[tokio::test]
async fn a_zero_game_answer_leaves_a_note_only_when_the_opening_has_data() {
    let dir = TempDir::new();
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(7, 0, 0)}}));
    let srv = serve(|_, _| ok(0, 0, 0));
    go(&settings(&srv, &dir), &["A00", "A01"], &["2024-02"]).await;
    let note = &get_raw(&dir, "A00")["_meta"]["skipped_months"]["2024-02"];
    assert_eq!(note["reason"], "zero_games");
    assert!(note["checked_at"].is_string());
    assert!(!raw_path(&dir, "A01").exists());
}

#[tokio::test]
async fn a_month_below_the_minimum_is_noted_not_stored() {
    let dir = TempDir::new();
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(700, 0, 0)}}));
    let srv = serve(|_, _| ok(5, 0, 0));
    let mut st = settings(&srv, &dir);
    st.min_games = 100;
    let s = go(&st, &["A00"], &["2024-02"]).await;
    assert_eq!(s.count("below_min_games"), 1);
    let doc = get_raw(&dir, "A00");
    assert!(doc["months"].get("2024-02").is_none());
    assert_eq!(doc["_meta"]["skipped_months"]["2024-02"]["reason"], "below_min_games");
}

#[tokio::test]
async fn a_skip_note_never_stops_a_request_and_success_removes_it_in_both_forms() {
    let dir = TempDir::new();
    put_raw(&dir, "A00", &json!({"eco": "A00", "months": {"2024-01": month_json(7, 0, 0)},
        "_meta": {"skipped_months": {"2024-02": "zero_games", "2024-03": {"reason": "zero_games", "checked_at": "2024-04-01T00:00:00Z"}, "2024-09": "zero_games"}}}));
    let srv = serve(|_, _| ok(60, 10, 30));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-02", "2024-03"]).await;
    assert_eq!(srv.count(), 2);
    assert_eq!(s.count("stored"), 2);
    let doc = get_raw(&dir, "A00");
    let notes = doc["_meta"]["skipped_months"].as_object().unwrap();
    assert_eq!(notes.len(), 1);
    assert_eq!(notes["2024-09"], "zero_games");
}

#[tokio::test]
async fn the_request_limit_counts_retries_and_is_never_exceeded() {
    let dir = TempDir::new();
    let srv = serve(|_, _| status(503));
    let mut st = settings(&srv, &dir);
    st.max_requests = 3;
    let s = go(&st, &["A00"], &["2024-01", "2024-02"]).await;
    assert_eq!(srv.count(), 3);
    assert_eq!(s.requests, 3);
    assert_eq!(s.stop, Some(Stop::RequestLimit));
    assert_eq!(s.exit_code(), 3);
}

#[tokio::test]
async fn a_leftover_temporary_file_is_ignored() {
    let dir = TempDir::new();
    std::fs::create_dir_all(dir.path().join("A")).unwrap();
    std::fs::write(dir.path().join("A").join("A00.json.tmp"), b"{ half a fi").unwrap();
    let srv = serve(|_, _| ok(60, 10, 30));
    let s = go(&settings(&srv, &dir), &["A00"], &["2024-01"]).await;
    assert_eq!(s.count("stored"), 1);
    assert_eq!(get_raw(&dir, "A00")["months"]["2024-01"]["white"], 60);
    assert!(!dir.path().join("A").join("A00.json.tmp").exists());
}

#[tokio::test]
async fn an_unreadable_existing_file_is_reported_and_left_as_it_is() {
    let dir = TempDir::new();
    let p = raw_path(&dir, "A00");
    std::fs::create_dir_all(p.parent().unwrap()).unwrap();
    std::fs::write(&p, b"{ not json").unwrap();
    let srv = serve(|_, _| ok(60, 10, 30));
    let s = go(&settings(&srv, &dir), &["A00", "A01"], &["2024-01"]).await;
    assert_eq!(s.count("unreadable_file"), 1);
    assert_eq!(s.count("stored"), 1);
    assert_eq!(s.exit_code(), 1);
    assert_eq!(std::fs::read(&p).unwrap(), b"{ not json");
    assert_eq!(srv.count(), 1);
}

#[tokio::test]
async fn unrelated_keys_and_key_order_survive_a_rewrite() {
    let dir = TempDir::new();
    let doc = json!({"_meta": {"note": "keep"}, "eco": "A00", "future": {"b": 1, "a": 2},
        "months": {"2024-01": month_json(7, 0, 0)}});
    put_raw(&dir, "A00", &doc);
    let srv = serve(|_, _| ok(60, 10, 30));
    go(&settings(&srv, &dir), &["A00"], &["2024-02"]).await;
    let after = get_raw(&dir, "A00");
    assert_eq!(after["_meta"]["note"], "keep");
    assert_eq!(after["future"], doc["future"]);
    assert_eq!(after["months"]["2024-01"], doc["months"]["2024-01"]);
    let text = String::from_utf8(raw_bytes(&dir, "A00")).unwrap();
    assert!(text.find("\"_meta\"").unwrap() < text.find("\"eco\"").unwrap());
}

// ---------- request log ----------

#[tokio::test]
async fn the_request_log_has_one_line_per_request_and_never_the_token() {
    let dir = TempDir::new();
    let srv = serve(|n, _| if n == 0 { status(503) } else { ok(60, 10, 30) });
    let mut st = settings(&srv, &dir);
    let log = dir.path().join("requests.jsonl");
    st.request_log = Some(log.clone());
    let client = build_client(Some("SECRET-TOKEN-123")).unwrap();
    let s = run(&st, &client, &openings(&["A00"]), &months(&["2024-01"])).await;
    assert_eq!(s.count("stored"), 1);
    assert_eq!(srv.seen.lock().unwrap()[0].auth.as_deref(), Some("Bearer SECRET-TOKEN-123"));

    let text = std::fs::read_to_string(&log).unwrap();
    assert!(!text.contains("SECRET-TOKEN-123"));
    assert!(!text.to_ascii_lowercase().contains("bearer"));
    let lines: Vec<Value> = text.lines().map(|l| serde_json::from_str(l).unwrap()).collect();
    assert_eq!(lines.len(), 2);
    assert_eq!(lines[0]["status"], 503);
    assert_eq!(lines[0]["attempt"], 1);
    assert_eq!(lines[0]["games"], Value::Null);
    assert_eq!(lines[0]["eco"], "A00");
    assert_eq!(lines[0]["month"], "2024-01");
    assert_eq!(lines[1]["status"], 200);
    assert_eq!(lines[1]["attempt"], 2);
    assert_eq!(lines[1]["games"], 100);
    assert_eq!(lines[1]["outcome"], "ok");
    for l in &lines {
        assert!(l["at"].is_string() && l["outcome"].is_string() && l["elapsed_ms"].is_number());
    }
}
