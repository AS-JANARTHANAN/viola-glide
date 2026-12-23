//! Any OpenAI-compatible chat endpoint: Ollama (local, offline), Groq, Gemini, OpenAI, OpenRouter, or a custom URL.
//!
//! Choose with `VIOLA_PROVIDER` and `VIOLA_MODEL` (or `--provider` / `--model`). Keys come from the provider's
//! usual environment variable and are only ever sent to that provider.

use std::time::Duration;

use serde_json::{json, Value};

use crate::agent::Planner;

#[derive(Debug, Clone)]
pub struct Provider {
    pub name: String,
    pub base_url: String,
    pub model: String,
    pub api_key: Option<String>,
    /// Ask for a JSON object reply (`response_format`); every listed provider supports it.
    pub json_mode: bool,
}

/// (name, base URL, key variable, default model)
const KNOWN: &[(&str, &str, &str, &str)] = &[
    ("ollama", "http://127.0.0.1:11434/v1", "", "qwen3:4b"),
    (
        "groq",
        "https://api.groq.com/openai/v1",
        "GROQ_API_KEY",
        "openai/gpt-oss-20b",
    ),
    (
        "gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_API_KEY",
        "gemini-2.5-flash",
    ),
    (
        "openai",
        "https://api.openai.com/v1",
        "OPENAI_API_KEY",
        "gpt-4.1-mini",
    ),
    (
        "openrouter",
        "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY",
        "openai/gpt-oss-20b",
    ),
];

fn env(key: &str) -> Option<String> {
    std::env::var(key).ok().filter(|v| !v.trim().is_empty())
}

impl Provider {
    /// Build from flags (if given) and environment. Cloud use requires an explicit provider.
    pub fn resolve(
        flag_provider: Option<&str>,
        flag_model: Option<&str>,
    ) -> Result<Provider, String> {
        let chosen = flag_provider
            .map(str::to_string)
            .or_else(|| env("VIOLA_PROVIDER"))
            .unwrap_or_else(|| "ollama".into())
            .to_ascii_lowercase();
        let model_override = flag_model
            .map(str::to_string)
            .or_else(|| env("VIOLA_MODEL"));

        if chosen == "custom" {
            let base_url = env("VIOLA_BASE_URL").ok_or("provider custom needs VIOLA_BASE_URL")?;
            return Ok(Provider {
                name: chosen,
                base_url,
                model: model_override
                    .ok_or("provider custom needs a model (--model or VIOLA_MODEL)")?,
                api_key: env("VIOLA_API_KEY"),
                json_mode: true,
            });
        }
        let (name, base, key_var, default_model) = KNOWN
            .iter()
            .find(|(n, ..)| *n == chosen)
            .ok_or_else(|| {
                format!(
                    "unknown provider \"{chosen}\": use ollama, groq, gemini, openai, openrouter or custom"
                )
            })?;
        let api_key = if key_var.is_empty() {
            None
        } else {
            Some(env(key_var).ok_or_else(|| format!("provider {name} needs {key_var} set"))?)
        };
        Ok(Provider {
            name: (*name).into(),
            base_url: (*base).into(),
            model: model_override.unwrap_or_else(|| (*default_model).into()),
            api_key,
            json_mode: true,
        })
    }

    pub fn label(&self) -> String {
        format!("{} / {}", self.name, self.model)
    }
}

/// Planner over a chat endpoint.
pub struct ChatPlanner {
    provider: Provider,
    agent: ureq::Agent,
    /// Tokens used so far (prompt + reply), from the API's usage counts.
    pub tokens: u64,
    /// Model calls answered so far.
    pub calls: u64,
}

impl ChatPlanner {
    pub fn new(provider: Provider) -> Self {
        let agent = ureq::Agent::config_builder()
            .timeout_global(Some(Duration::from_secs(90)))
            .http_status_as_error(false)
            .build()
            .new_agent();
        ChatPlanner {
            provider,
            agent,
            tokens: 0,
            calls: 0,
        }
    }

    /// Gemini on Google's own host: its native API. (Its OpenAI-compatible layer refuses the newer
    /// "AQ." style keys with "Please pass a valid API key", while the native API takes them.)
    fn native_gemini(&self) -> bool {
        self.provider.name == "gemini"
            && self
                .provider
                .base_url
                .starts_with("https://generativelanguage.googleapis.com")
    }

    fn post(&self, body: &Value) -> Result<(u16, String), String> {
        let native = self.native_gemini();
        let url = if native {
            format!(
                "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent",
                self.provider.model
            )
        } else {
            format!(
                "{}/chat/completions",
                self.provider.base_url.trim_end_matches('/')
            )
        };
        let mut req = self
            .agent
            .post(&url)
            .header("Content-Type", "application/json");
        if let Some(key) = &self.provider.api_key {
            req = if native {
                req.header("x-goog-api-key", key)
            } else {
                req.header("Authorization", &format!("Bearer {key}"))
            };
        }
        let mut resp = req
            .send(body.to_string())
            .map_err(|e| format!("{}: {e}", self.provider.name))?;
        let status = resp.status().as_u16();
        let text = resp
            .body_mut()
            .read_to_string()
            .map_err(|e| format!("reading the reply: {e}"))?;
        Ok((status, text))
    }
}

/// A request for Gemini's native generateContent API, asking for JSON back.
fn native_body(system: &str, user: &str) -> Value {
    json!({
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    })
}

/// The text of a native Gemini reply (all text parts of the first candidate).
fn native_text(v: &Value) -> String {
    v["candidates"][0]["content"]["parts"]
        .as_array()
        .map(|parts| {
            parts
                .iter()
                .filter_map(|p| p["text"].as_str())
                .collect::<Vec<_>>()
                .join("")
        })
        .unwrap_or_default()
}

/// Seconds to wait from a "try again in 7.5s / 600ms" hint, if it is short.
pub fn short_wait(err: &str, most: f64) -> Option<f64> {
    if err.contains("per day")
        || err.contains("(TPD)")
        || err.contains("(RPD)")
        || err.contains("PerDay")
    {
        return None;
    }
    // Groq/OpenAI: "try again in 7.5s"; Gemini: "retryDelay": "37s".
    let (idx, key) = match err.find("try again in ") {
        Some(i) => (i, "try again in "),
        None => {
            let i = err.find("\"retryDelay\": \"")?;
            (i, "\"retryDelay\": \"")
        }
    };
    let rest = &err[idx + key.len()..];
    let digits: String = rest
        .chars()
        .take_while(|c| c.is_ascii_digit() || *c == '.')
        .collect();
    let value: f64 = digits.parse().ok()?;
    let unit = &rest[digits.len()..];
    let secs = if unit.starts_with("ms") {
        value / 1000.0
    } else {
        value
    };
    (secs <= most).then_some(secs + 0.2)
}

/// Pull the JSON object out of a model's text (tolerates ```json fences and text around it).
pub fn extract_json(text: &str) -> Result<Value, String> {
    // The first complete JSON object in the text: tolerates ```json fences, words around it, and a model
    // that sends two objects in one reply (only the first, one action per step).
    let mut from = 0;
    while let Some(off) = text[from..].find('{') {
        let start = from + off;
        let mut stream = serde_json::Deserializer::from_str(&text[start..]).into_iter::<Value>();
        if let Some(Ok(v)) = stream.next() {
            if v.is_object() {
                return Ok(v);
            }
        }
        from = start + 1;
    }
    Err("the reply has no JSON object".into())
}

impl Planner for ChatPlanner {
    fn usage(&self) -> (u64, u64) {
        (self.calls, self.tokens)
    }

    fn decide(&mut self, system: &str, user: &str) -> Result<Value, String> {
        let native = self.native_gemini();
        let mut body = if native {
            native_body(system, user)
        } else {
            json!({
            "model": self.provider.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
            })
        };
        if self.provider.json_mode && !native {
            body["response_format"] = json!({"type": "json_object"});
        }
        if self.provider.model.contains("gpt-oss") {
            body["reasoning_effort"] = json!("low");
        }
        let mut last = String::new();
        for attempt in 0..5 {
            let (status, text) = self.post(&body)?;
            if status == 200 {
                let v: Value =
                    serde_json::from_str(&text).map_err(|e| format!("bad reply: {e}"))?;
                self.calls += 1;
                if native {
                    self.tokens += v["usageMetadata"]["totalTokenCount"].as_u64().unwrap_or(0);
                    return extract_json(&native_text(&v));
                }
                self.tokens += v["usage"]["total_tokens"].as_u64().unwrap_or(0);
                let content = v["choices"][0]["message"]["content"].as_str().unwrap_or("");
                return extract_json(content);
            }
            last = format!("{status} {}", text.chars().take(2000).collect::<String>());
            if status == 429 && attempt < 4 {
                // Per-minute limits clear within a minute; long tasks wait them out. Daily limits never retry.
                if let Some(wait) = short_wait(&last, 60.0) {
                    std::thread::sleep(Duration::from_secs_f64(wait));
                    continue;
                }
            }
            // Overloaded or briefly down (500, 502, 503, 504): back off and try again.
            if matches!(status, 500 | 502 | 503 | 504) && attempt < 4 {
                std::thread::sleep(Duration::from_secs(2u64 << attempt));
                continue;
            }
            if status == 400 && self.provider.json_mode && last.contains("response_format") {
                body.as_object_mut().map(|o| o.remove("response_format"));
                continue;
            }
            break;
        }
        Err(last)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extracts_json_from_fenced_text() {
        let v = extract_json("```json\n{\"action\":\"tap\",\"n\":3}\n```").unwrap();
        assert_eq!(v["n"], 3);
        assert!(extract_json("no json here").is_err());
        let two = r#"{"action":"tap","n":1} {"action":"done"}"#;
        assert_eq!(extract_json(two).unwrap()["n"], 1);
    }

    #[test]
    fn reads_short_rate_limit_waits() {
        assert_eq!(short_wait("Please try again in 600ms.", 4.0), Some(0.8));
        let s = short_wait("Please try again in 2.5s.", 4.0).unwrap();
        assert!((s - 2.7).abs() < 1e-9);
        assert_eq!(short_wait("Please try again in 30s.", 4.0), None);
        let g = r#"{"error":{"details":[{"retryDelay": "37s"}]}}"#;
        assert_eq!(short_wait(g, 60.0), Some(37.2));
        assert_eq!(
            short_wait(
                r#"quotaId: "GenerateRequestsPerDayPerProject", "retryDelay": "3s""#,
                60.0
            ),
            None
        );
        assert_eq!(
            short_wait("Limit (TPD) reached, try again in 1s", 4.0),
            None
        );
    }

    #[test]
    fn reads_a_native_gemini_reply() {
        let b = native_body("sys", "hi");
        assert_eq!(b["systemInstruction"]["parts"][0]["text"], "sys");
        assert_eq!(
            b["generationConfig"]["responseMimeType"],
            "application/json"
        );
        let v = serde_json::json!({"candidates": [{"content": {"parts": [{"text": "{\"action\":"}, {"text": "\"wait\"}"}]}}]});
        assert_eq!(extract_json(&native_text(&v)).unwrap()["action"], "wait");
    }

    #[test]
    fn explicit_local_provider_never_uses_a_cloud_endpoint() {
        let p = Provider::resolve(Some("ollama"), None).unwrap();
        assert_eq!(p.base_url, "http://127.0.0.1:11434/v1");
        assert!(p.api_key.is_none());
    }
    #[test]
    fn custom_provider_needs_a_base_url() {
        // Only meaningful when VIOLA_BASE_URL is not set in the test environment.
        if std::env::var("VIOLA_BASE_URL").is_err() {
            assert!(Provider::resolve(Some("custom"), Some("m")).is_err());
        }
        assert!(Provider::resolve(Some("nope"), None).is_err());
        let p = Provider::resolve(Some("ollama"), Some("qwen3:1.7b")).unwrap();
        assert_eq!(p.model, "qwen3:1.7b");
        assert!(p.api_key.is_none());
    }
}
