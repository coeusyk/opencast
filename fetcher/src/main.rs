mod client;
#[cfg(test)]
mod tests;

use chrono::{DateTime, NaiveDate, Utc};
use clap::Parser;
use client::{Fetcher, OpeningFile, Settings, Stop, Summary, Waits};
use reqwest::Client;
use serde::Deserialize;
use std::collections::HashSet;
use std::fs;
use std::path::PathBuf;
use std::process::ExitCode;

#[derive(Parser, Debug)]
#[command(name = "opencast-fetcher")]
struct Args {
    #[arg(long, default_value = "2023-01")]
    from: String,

    /// Last month to fetch. Must be before the current UTC month, because an open month is always partial.
    #[arg(long, default_value = "2026-03")]
    to: String,

    #[arg(long, default_value_t = 2000)]
    rating: u32,

    #[arg(long, default_value = "blitz")]
    speed: String,

    /// Do not store a new month whose total games (white+draws+black) is below this threshold.
    #[arg(long, default_value_t = 0)]
    min_games: u64,

    /// Also ask again for stored months whose last successful check is older than this date
    /// (00:00 UTC) or unknown. Without it, stored months are left alone.
    #[arg(long, value_parser = parse_date)]
    refresh_before: Option<DateTime<Utc>>,

    /// Hard limit on HTTP requests in this run, retries included. 0 means no limit.
    #[arg(long, default_value_t = 0)]
    max_requests: u64,

    #[arg(long, default_value = "https://explorer.lichess.ovh/lichess")]
    base_url: String,

    #[arg(long, default_value = "../data/raw")]
    data_dir: PathBuf,

    /// Write one JSON line per HTTP request (never the token or any header).
    #[arg(long)]
    request_log: Option<PathBuf>,
}

fn parse_date(s: &str) -> Result<DateTime<Utc>, String> {
    let date = NaiveDate::parse_from_str(s, "%Y-%m-%d").map_err(|e| format!("expected YYYY-MM-DD: {e}"))?;
    Ok(date.and_hms_opt(0, 0, 0).expect("midnight exists").and_utc())
}

#[derive(Debug, Deserialize)]
struct CatalogRow {
    eco: String,
    #[allow(dead_code)]
    name: String,
    #[allow(dead_code)]
    eco_group: String,
    moves: String,
    is_tracked_core: String,
    is_long_tail: String,
    #[allow(dead_code)]
    model_tier: String,
}

impl CatalogRow {
    fn is_active(&self) -> bool {
        let core = self.is_tracked_core.trim().eq_ignore_ascii_case("true");
        let tail = self.is_long_tail.trim().eq_ignore_ascii_case("true");
        core || tail
    }
}

fn parse_ym(s: &str) -> Result<(u32, u32), String> {
    let bad = || format!("'{s}' is not a month in the form YYYY-MM");
    let (y, m) = s.split_once('-').ok_or_else(bad)?;
    let (y, m): (u32, u32) = (y.parse().map_err(|_| bad())?, m.parse().map_err(|_| bad())?);
    if y < 1000 || !(1..=12).contains(&m) {
        return Err(bad());
    }
    Ok((y, m))
}

/// Months from..=to as YYYY-MM. Refuses a `to` that is the current UTC month or later (an open month is partial).
pub fn month_range(from: &str, to: &str, now: DateTime<Utc>) -> Result<Vec<String>, String> {
    let (mut year, mut month) = parse_ym(from)?;
    let end = parse_ym(to)?;
    use chrono::Datelike;
    if end >= (now.year() as u32, now.month()) {
        return Err(format!(
            "--to {to} is the current UTC month or later; an open month is always partial. Use an earlier month."
        ));
    }
    let mut months = Vec::new();
    while (year, month) <= end {
        months.push(format!("{year:04}-{month:02}"));
        month += 1;
        if month > 12 {
            month = 1;
            year += 1;
        }
    }
    Ok(months)
}

fn load_openings_from_catalog(catalog_path: &str) -> Result<Vec<(String, String)>, Box<dyn std::error::Error>> {
    let mut reader = csv::Reader::from_path(catalog_path)?;
    let mut openings: Vec<(String, String)> = Vec::new();

    for result in reader.deserialize::<CatalogRow>() {
        match result {
            Ok(row) if row.is_active() && !row.moves.is_empty() => {
                openings.push((row.eco, row.moves));
            }
            Ok(_) => {}
            Err(e) => eprintln!("Warning: skipping catalog row: {e}"),
        }
    }
    Ok(openings)
}

/// Months that failed in a row before the run gives up.
const MAX_FAILED_IN_A_ROW: u32 = 5;

/// The whole loop: every opening, every month. Never panics on bad answers, returns what happened.
pub async fn run(settings: &Settings, client: &Client, openings: &[(String, String)], months: &[String]) -> Summary {
    let mut fetcher = Fetcher::new(settings, client);
    let mut summary = Summary::default();
    let mut failed_in_a_row = 0;
    'run: for (eco, moves) in openings {
        let mut file = match OpeningFile::load(&settings.data_dir, eco) {
            Ok(file) => file,
            Err(e) => {
                eprintln!("Failed {eco}: {e}. The file is left as it is.");
                summary.add("unreadable_file");
                continue;
            }
        };
        for month in months {
            match fetcher.process_month(eco, moves, month, &mut file).await {
                Err(stop) => {
                    summary.stop = Some(stop);
                    break 'run;
                }
                Ok(outcome) => {
                    summary.add(outcome);
                    match outcome {
                        "failed" => failed_in_a_row += 1,
                        "up_to_date" => {}
                        _ => failed_in_a_row = 0,
                    }
                    if failed_in_a_row >= MAX_FAILED_IN_A_ROW {
                        summary.stop = Some(Stop::TooManyFailures);
                        break 'run;
                    }
                }
            }
        }
    }
    summary.requests = fetcher.requests;
    summary
}

fn load_openings() -> Result<Vec<(String, String)>, Box<dyn std::error::Error>> {
    // Prefer catalog CSV over legacy openings.json
    let catalog_path = "../data/openings_catalog.csv";
    let mut openings: Vec<(String, String)> = if fs::metadata(catalog_path).is_ok() {
        println!("Loading openings from catalog: {catalog_path}");
        load_openings_from_catalog(catalog_path)?
    } else {
        println!("Catalog not found, falling back to openings.json");
        let raw = fs::read_to_string("../openings.json")?;
        let entries: Vec<serde_json::Value> = serde_json::from_str(&raw)?;
        entries
            .into_iter()
            .filter_map(|v| {
                let eco = v["eco"].as_str()?.to_string();
                let moves = v["moves"].as_str()?.to_string();
                Some((eco, moves))
            })
            .collect()
    };

    // Honour OPENCAST_ECO_LIMIT for local development / quick runs
    if let Ok(limit_str) = std::env::var("OPENCAST_ECO_LIMIT") {
        if let Ok(limit) = limit_str.parse::<usize>() {
            if limit < openings.len() {
                println!("OPENCAST_ECO_LIMIT={limit}, capping to {limit} openings");
                openings.truncate(limit);
            }
        }
    }

    // Optional precise filter for bootstrap runs: only fetch these ECO codes.
    if let Ok(eco_only) = std::env::var("OPENCAST_ECO_ONLY") {
        let allowed: HashSet<String> = eco_only
            .split(',')
            .map(|s| s.trim().to_uppercase())
            .filter(|s| !s.is_empty())
            .collect();
        if !allowed.is_empty() {
            openings.retain(|(eco, _)| allowed.contains(eco));
            println!("OPENCAST_ECO_ONLY set, filtered openings to {} entries", openings.len());
        }
    }
    Ok(openings)
}

async fn real_main() -> Result<i32, Box<dyn std::error::Error>> {
    let args = Args::parse();
    let months = match month_range(&args.from, &args.to, Utc::now()) {
        Ok(m) => m,
        Err(e) => {
            eprintln!("{e}");
            return Ok(2);
        }
    };
    let token = std::env::var("LICHESS_TOKEN").ok();
    let client = client::build_client(token.as_deref())?;
    let openings = load_openings()?;
    let settings = Settings {
        base_url: args.base_url,
        data_dir: args.data_dir,
        rating: args.rating,
        speed: args.speed,
        min_games: args.min_games,
        refresh_before: args.refresh_before,
        max_requests: args.max_requests,
        request_log: args.request_log,
        waits: Waits::standard(),
    };

    println!("Fetching {} openings x {} months", openings.len(), months.len());
    let summary = run(&settings, &client, &openings, &months).await;
    summary.print();
    Ok(summary.exit_code())
}

#[tokio::main]
async fn main() -> ExitCode {
    match real_main().await {
        Ok(code) => ExitCode::from(code as u8),
        Err(e) => {
            eprintln!("error: {e}");
            ExitCode::from(2)
        }
    }
}
