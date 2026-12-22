use chrono::{DateTime, SecondsFormat, Utc};
use reqwest::header::{HeaderMap, HeaderValue, AUTHORIZATION, RETRY_AFTER, USER_AGENT};
use reqwest::Client;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

/// Requests per month: the first try and up to four retries.
const ATTEMPTS: usize = 5;

/// All waiting times in one place so that tests can run without delay.
#[derive(Debug, Clone)]
pub struct Waits {
    pub pause: Duration,
    pub backoff: [Duration; 4],
    pub rate_limit: [Duration; 4],
    pub rate_limit_min: Duration,
    pub retry_after_max: Duration,
}

impl Waits {
    pub fn standard() -> Self {
        let s = Duration::from_secs;
        Waits {
            pause: s(1),
            backoff: [s(2), s(4), s(8), s(16)],
            rate_limit: [s(60), s(120), s(240), s(300)],
            rate_limit_min: s(60),
            retry_after_max: s(900),
        }
    }
}

/// Retry-After as seconds, either a number or an HTTP date.
fn parse_retry_after(value: &str, now: DateTime<Utc>) -> Option<u64> {
    let value = value.trim();
    if let Ok(secs) = value.parse::<u64>() {
        return Some(secs);
    }
    let date = DateTime::parse_from_rfc2822(value).ok()?;
    Some((date.with_timezone(&Utc) - now).num_seconds().max(0) as u64)
}

/// How long to wait before retrying after a 429. None means the server asks for too long: stop the run.
/// `retry` is 0 for the first retry.
pub fn rate_limit_wait(waits: &Waits, retry_after: Option<&str>, retry: usize, now: DateTime<Utc>) -> Option<Duration> {
    match retry_after.and_then(|v| parse_retry_after(v, now)) {
        Some(secs) => {
            let asked = Duration::from_secs(secs);
            (asked <= waits.retry_after_max).then(|| asked.max(waits.rate_limit_min))
        }
        None => Some(waits.rate_limit[retry.min(3)]),
    }
}

#[derive(Debug, Clone)]
pub struct Settings {
    pub base_url: String,
    pub data_dir: PathBuf,
    pub rating: u32,
    pub speed: String,
    pub min_games: u64,
    pub refresh_before: Option<DateTime<Utc>>,
    pub max_requests: u64,
    pub request_log: Option<PathBuf>,
    pub waits: Waits,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Stop {
    Unauthorized,
    RateLimited,
    RetryAfterTooLong,
    RequestLimit,
    TooManyFailures,
}

#[derive(Debug, Default)]
pub struct Summary {
    pub counts: BTreeMap<&'static str, u32>,
    pub requests: u64,
    pub stop: Option<Stop>,
}

impl Summary {
    pub fn add(&mut self, outcome: &'static str) {
        *self.counts.entry(outcome).or_insert(0) += 1;
    }

    pub fn count(&self, key: &str) -> u32 {
        self.counts.get(key).copied().unwrap_or(0)
    }

    /// 0 all done, 1 finished with failed months, 2 token problem, 3 stopped early.
    pub fn exit_code(&self) -> i32 {
        match self.stop {
            Some(Stop::Unauthorized) => 2,
            Some(_) => 3,
            None if self.count("failed") + self.count("unreadable_file") > 0 => 1,
            None => 0,
        }
    }

    pub fn print(&self) {
        println!("Summary");
        for (outcome, n) in &self.counts {
            println!("  {outcome}: {n}");
        }
        println!("  HTTP requests: {}", self.requests);
        match self.stop {
            Some(Stop::Unauthorized) => eprintln!(
                "Stopped: Lichess answered 401 or 403. The token is missing, expired or invalid. Set LICHESS_TOKEN to a valid token."
            ),
            Some(Stop::RateLimited) => eprintln!("Stopped: still rate limited (429) after all retries."),
            Some(Stop::RetryAfterTooLong) => eprintln!("Stopped: Lichess asked to wait more than 15 minutes."),
            Some(Stop::RequestLimit) => eprintln!("Stopped: the request limit of this run was reached."),
            Some(Stop::TooManyFailures) => eprintln!("Stopped: 5 failed months in a row."),
            None => {}
        }
    }
}

/// The token goes only into a sensitive Authorization header, never into logs or messages.
pub fn build_client(token: Option<&str>) -> Result<Client, Box<dyn std::error::Error>> {
    let mut headers = HeaderMap::new();
    let agent = format!("opencast-fetcher/{}", env!("CARGO_PKG_VERSION"));
    headers.insert(USER_AGENT, HeaderValue::from_str(&agent)?);
    if let Some(t) = token {
        let mut value = HeaderValue::from_str(&format!("Bearer {t}"))?;
        value.set_sensitive(true);
        headers.insert(AUTHORIZATION, value);
    }
    Ok(Client::builder()
        .default_headers(headers)
        .connect_timeout(Duration::from_secs(10))
        .timeout(Duration::from_secs(30))
        .build()?)
}

fn stamp(t: DateTime<Utc>) -> String {
    t.to_rfc3339_opts(SecondsFormat::Secs, true)
}

/// White + draws + black, only when all three are whole non-negative numbers.
fn total_games(v: &Value) -> Option<u64> {
    let n = |k: &str| v.get(k)?.as_u64();
    n("white")?.checked_add(n("draws")?)?.checked_add(n("black")?)
}

/// A usable answer: JSON object, whole counts, and moves that do not add up to more than the total.
fn validate(body: &[u8]) -> Result<(Value, u64), String> {
    let v: Value = serde_json::from_slice(body).map_err(|e| format!("body is not valid JSON: {e}"))?;
    let total = total_games(&v).ok_or("white, draws or black missing or not a whole number")?;
    if let Some(moves) = v.get("moves") {
        let moves = moves.as_array().ok_or("moves is not a list")?;
        let mut sum = 0u64;
        for m in moves {
            let g = total_games(m).ok_or("a move lacks whole counts")?;
            sum = sum.checked_add(g).ok_or("moves overflow")?;
        }
        if sum > total {
            return Err(format!("moves add up to {sum} games, more than the total {total}"));
        }
    }
    Ok((v, total))
}

/// One opening's file, loaded once and written after every change.
pub struct OpeningFile {
    path: PathBuf,
    tmp: PathBuf,
    doc: Value,
}

impl OpeningFile {
    pub fn load(data_dir: &Path, eco: &str) -> Result<Self, String> {
        let dir = data_dir.join(&eco[0..1]);
        let path = dir.join(format!("{eco}.json"));
        // Not *.json: the Python stages read every *.json below data/raw.
        let tmp = dir.join(format!("{eco}.json.tmp"));
        let mut doc = if path.exists() {
            let text = fs::read_to_string(&path).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
            serde_json::from_str(&text).map_err(|e| format!("cannot parse {}: {e}", path.display()))?
        } else {
            json!({"eco": eco, "months": {}})
        };
        let bad = |what: &str| format!("{} has {what} where an object is expected", path.display());
        let top = doc.as_object_mut().ok_or_else(|| bad("a non-object top level"))?;
        if !top.entry("months").or_insert_with(|| json!({})).is_object() {
            return Err(bad("months"));
        }
        if let Some(meta) = top.get("_meta") {
            let meta = meta.as_object().ok_or_else(|| bad("_meta"))?;
            for key in ["collected", "skipped_months"] {
                if meta.get(key).is_some_and(|v| !v.is_object()) {
                    return Err(bad(key));
                }
            }
        }
        Ok(OpeningFile { path, tmp, doc })
    }

    fn months(&mut self) -> &mut Map<String, Value> {
        self.doc["months"].as_object_mut().expect("checked at load")
    }

    fn meta(&mut self, section: &str) -> &mut Map<String, Value> {
        let top = self.doc.as_object_mut().expect("checked at load");
        let meta = top.entry("_meta").or_insert_with(|| json!({})).as_object_mut().expect("checked at load");
        meta.entry(section).or_insert_with(|| json!({})).as_object_mut().expect("checked at load")
    }

    fn stored(&self, month: &str) -> Option<&Value> {
        self.doc["months"].get(month).filter(|v| !v.is_null())
    }

    fn has_months(&self) -> bool {
        self.doc["months"].as_object().is_some_and(|m| !m.is_empty())
    }

    fn last_checked(&self, month: &str) -> Option<DateTime<Utc>> {
        let entry = self.doc["_meta"]["collected"].get(month)?;
        let text = entry.get("checked_at").or_else(|| entry.get("collected_at"))?.as_str()?;
        Some(DateTime::parse_from_rfc3339(text).ok()?.with_timezone(&Utc))
    }

    /// Temporary file, flushed to disk, then renamed over the real file.
    fn save(&self) -> std::io::Result<()> {
        fs::create_dir_all(self.path.parent().expect("file has a parent"))?;
        let mut f = File::create(&self.tmp)?;
        f.write_all(serde_json::to_string_pretty(&self.doc)?.as_bytes())?;
        f.sync_all()?;
        drop(f);
        fs::rename(&self.tmp, &self.path)
    }
}

enum Answer {
    Valid(Value, u64),
    Failed(String),
}

/// What to do after one HTTP request.
enum Verdict {
    Done(Answer),
    Stop(Stop),
    Permanent(String),
    Retry { message: String, rate_limited: bool, retry_after: Option<String> },
}

pub struct Fetcher<'a> {
    settings: &'a Settings,
    client: &'a Client,
    log: Option<File>,
    pub requests: u64,
}

impl<'a> Fetcher<'a> {
    pub fn new(settings: &'a Settings, client: &'a Client) -> Self {
        let log = settings.request_log.as_ref().and_then(|p| {
            OpenOptions::new()
                .create(true)
                .append(true)
                .open(p)
                .map_err(|e| eprintln!("Warning: cannot open the request log: {e}"))
                .ok()
        });
        Fetcher { settings, client, log, requests: 0 }
    }

    fn log_request(&mut self, line: Value) {
        if let Some(f) = self.log.as_mut() {
            let _ = writeln!(f, "{line}");
        }
    }

    /// Ask for one month, with retries. Err means the whole run must stop.
    async fn request(&mut self, eco: &str, moves: &str, month: &str) -> Result<Answer, Stop> {
        let s = self.settings;
        let mut wait = Duration::ZERO;
        for attempt in 1..=ATTEMPTS {
            if attempt > 1 {
                tokio::time::sleep(wait).await;
            } else if self.requests > 0 {
                tokio::time::sleep(s.waits.pause).await;
            }
            if s.max_requests > 0 && self.requests >= s.max_requests {
                return Err(Stop::RequestLimit);
            }
            self.requests += 1;
            let started = Instant::now();
            let sent = self
                .client
                .get(&s.base_url)
                .query(&[
                    ("play", moves),
                    ("speeds", s.speed.as_str()),
                    ("ratings", &s.rating.to_string()),
                    ("recentGames", "0"),
                    ("topGames", "0"),
                    ("since", month),
                    ("until", month),
                ])
                .send()
                .await;
            let (status, outcome, games, verdict) = match sent {
                Err(e) => {
                    let outcome = if e.is_timeout() { "timeout" } else { "connection_error" };
                    let message = e.without_url().to_string();
                    (None, outcome, None, Verdict::Retry { message, rate_limited: false, retry_after: None })
                }
                Ok(r) => {
                    let code = r.status().as_u16();
                    let retry_after = r.headers().get(RETRY_AFTER).and_then(|v| v.to_str().ok()).map(str::to_string);
                    let http = format!("HTTP {code}");
                    match code {
                        200..=299 => match r.bytes().await {
                            Err(e) => {
                                let outcome = if e.is_timeout() { "timeout" } else { "connection_error" };
                                let message = e.without_url().to_string();
                                (Some(code), outcome, None, Verdict::Retry { message, rate_limited: false, retry_after: None })
                            }
                            Ok(body) => match validate(&body) {
                                Ok((v, total)) => {
                                    let outcome = if total == 0 { "zero_games" } else { "ok" };
                                    (Some(code), outcome, Some(total), Verdict::Done(Answer::Valid(v, total)))
                                }
                                Err(message) => (Some(code), "invalid_body", None, Verdict::Retry { message, rate_limited: false, retry_after: None }),
                            },
                        },
                        401 | 403 => (Some(code), "unauthorized", None, Verdict::Stop(Stop::Unauthorized)),
                        429 => (Some(code), "rate_limited", None, Verdict::Retry { message: http, rate_limited: true, retry_after }),
                        500..=599 => (Some(code), "server_error", None, Verdict::Retry { message: http, rate_limited: false, retry_after: None }),
                        _ => (Some(code), "client_error", None, Verdict::Permanent(http)),
                    }
                }
            };
            self.log_request(json!({
                "at": stamp(Utc::now()), "eco": eco, "month": month, "attempt": attempt, "status": status,
                "games": games, "outcome": outcome, "elapsed_ms": started.elapsed().as_millis() as u64,
            }));
            match verdict {
                Verdict::Done(answer) => return Ok(answer),
                Verdict::Stop(stop) => return Err(stop),
                Verdict::Permanent(message) => return Ok(Answer::Failed(message)),
                Verdict::Retry { message, rate_limited, retry_after } => {
                    if rate_limited {
                        wait = rate_limit_wait(&s.waits, retry_after.as_deref(), attempt - 1, Utc::now()).ok_or(Stop::RetryAfterTooLong)?;
                        if attempt == ATTEMPTS {
                            return Err(Stop::RateLimited);
                        }
                    } else if attempt == ATTEMPTS {
                        return Ok(Answer::Failed(format!("{message} (after {ATTEMPTS} attempts)")));
                    } else {
                        wait = s.waits.backoff[attempt - 1];
                    }
                }
            }
        }
        unreachable!("the last attempt always returns")
    }

    /// Handle one opening and month. Returns the outcome name for the summary, or the reason to stop the run.
    pub async fn process_month(&mut self, eco: &str, moves: &str, month: &str, file: &mut OpeningFile) -> Result<&'static str, Stop> {
        let s = self.settings;
        let stored_games = file.stored(month).map(|m| total_games(m).unwrap_or(0));
        if stored_games.is_some() {
            match s.refresh_before {
                None => return Ok("up_to_date"),
                Some(cutoff) if file.last_checked(month).is_some_and(|t| t >= cutoff) => return Ok("up_to_date"),
                Some(_) => {}
            }
        }
        let (data, total) = match self.request(eco, moves, month).await? {
            Answer::Valid(v, total) => (v, total),
            Answer::Failed(message) => {
                eprintln!("Failed {eco} {month}: {message}");
                return Ok("failed");
            }
        };
        let now = stamp(Utc::now());
        let outcome = if total == 0 {
            if stored_games.is_none() && file.has_months() {
                file.meta("skipped_months").insert(month.into(), json!({"reason": "zero_games", "checked_at": now}));
                return Ok(Self::save(file, eco, month, "zero_games"));
            }
            return Ok("zero_games");
        } else if stored_games.is_some_and(|old| total < old) {
            let entry = file.meta("collected").entry(month).or_insert_with(|| json!({}));
            entry["checked_at"] = json!(now);
            entry["checked_games"] = json!(total);
            "kept"
        } else if stored_games.is_none() && s.min_games > 0 && total < s.min_games {
            if file.has_months() {
                file.meta("skipped_months").insert(month.into(), json!({"reason": "below_min_games", "checked_at": now}));
                return Ok(Self::save(file, eco, month, "below_min_games"));
            }
            return Ok("below_min_games");
        } else {
            file.months().insert(month.into(), data);
            if file.doc["_meta"]["skipped_months"].get(month).is_some() {
                file.meta("skipped_months").remove(month);
            }
            file.meta("collected").insert(
                month.into(),
                json!({"collected_at": now, "checked_at": now, "games": total, "rating": s.rating, "speed": s.speed, "source": s.base_url}),
            );
            if stored_games.is_some() { "refreshed" } else { "stored" }
        };
        Ok(Self::save(file, eco, month, outcome))
    }

    fn save(file: &OpeningFile, eco: &str, month: &str, outcome: &'static str) -> &'static str {
        match file.save() {
            Ok(()) => {
                println!("{outcome} {eco} {month}");
                outcome
            }
            Err(e) => {
                eprintln!("Failed {eco} {month}: cannot write the file: {e}");
                "failed"
            }
        }
    }
}
