//! Ed25519 request signing middleware for reqwest-middleware.

use base64::engine::general_purpose::STANDARD as BASE64;
use base64::Engine;
use ed25519_dalek::{Signer, SigningKey};
use http::Extensions;
use reqwest::{Request, Response};
use reqwest_middleware::{Middleware, Next, Result};

pub struct StationSigningMiddleware {
    station_id: String,
    signing_key: SigningKey,
}

impl StationSigningMiddleware {
    pub fn new(station_id: String, signing_key: SigningKey) -> Self {
        Self {
            station_id,
            signing_key,
        }
    }
}

#[async_trait::async_trait]
impl Middleware for StationSigningMiddleware {
    async fn handle(
        &self,
        mut req: Request,
        extensions: &mut Extensions,
        next: Next<'_>,
    ) -> Result<Response> {
        let body_bytes: Vec<u8> = req
            .body()
            .and_then(|b| b.as_bytes())
            .unwrap_or(&[])
            .to_vec();

        let signature = self.signing_key.sign(&body_bytes);
        let sig_b64 = BASE64.encode(signature.to_bytes());

        let headers = req.headers_mut();
        if let Ok(sig_val) = sig_b64.parse() {
            headers.insert("X-Station-Signature", sig_val);
        } else {
            log::warn!("Failed to encode signature as header value");
        }
        if let Ok(id_val) = self.station_id.parse() {
            headers.insert("X-Station-ID", id_val);
        } else {
            log::warn!("Failed to encode station_id as header value");
        }

        next.run(req, extensions).await
    }
}
