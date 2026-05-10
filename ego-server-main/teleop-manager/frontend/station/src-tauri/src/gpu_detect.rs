//! NVIDIA GPU detection and live stats sampling via NVML.
//!
//! Uses `nvml-wrapper` which dynamically loads `libnvidia-ml.so` at runtime.
//! On systems without NVIDIA drivers the library simply isn't found and all
//! functions return graceful defaults (`available = false`, `None`).
//!
//! - `detect_gpu()` runs once at startup and returns static GPU info.
//! - `get_live_stats()` is called from the heartbeat loop every 5 seconds.

use nvml_wrapper::Nvml;
use serde::{Deserialize, Serialize};

// ---------------------------------------------------------------------------
// Static GPU info (detected once at startup, stored in AppState)
// ---------------------------------------------------------------------------

/// Static GPU information collected once at startup.
///
/// When no NVIDIA GPU is present, `GpuStaticInfo::default()` is used
/// (`available = false`, all other fields zeroed/empty).
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct GpuStaticInfo {
    pub available: bool,
    pub name: String,
    pub uuid: String,
    pub vram_total_mb: u64,
    pub cuda_compute_major: i32,
    pub cuda_compute_minor: i32,
    pub driver_version: String,
    pub cuda_version: String,
}

// ---------------------------------------------------------------------------
// Live GPU stats (sampled every heartbeat interval)
// ---------------------------------------------------------------------------

/// Live GPU metrics sampled from NVML.
///
/// Returns `None` from `get_live_stats()` when the GPU is unavailable.
#[derive(Debug, Clone, Serialize, Default)]
pub struct GpuLiveStats {
    pub vram_used_mb: u64,
    pub vram_free_mb: u64,
    pub utilization_gpu_pct: u32,
    pub utilization_mem_pct: u32,
    pub temperature_c: u32,
}

// ---------------------------------------------------------------------------
// Detection (startup)
// ---------------------------------------------------------------------------

/// Detect NVIDIA GPU at startup. Safe to call on systems without GPU.
///
/// Returns `GpuStaticInfo` with `available = true` and populated fields
/// when an NVIDIA GPU is found, otherwise returns `GpuStaticInfo::default()`
/// (`available = false`).
pub fn detect_gpu() -> GpuStaticInfo {
    match try_detect_gpu() {
        Some(info) => info,
        None => GpuStaticInfo::default(),
    }
}

/// Internal detection that returns `None` on any error.
fn try_detect_gpu() -> Option<GpuStaticInfo> {
    let nvml = Nvml::init().ok()?;
    let count = nvml.device_count().ok()?;
    if count == 0 {
        return None;
    }

    let dev = nvml.device_by_index(0).ok()?;
    let mem = dev.memory_info().ok()?;
    let cc = dev.cuda_compute_capability().ok()?;
    let driver = nvml.sys_driver_version().unwrap_or_default();
    let cuda_raw = nvml.sys_cuda_driver_version().unwrap_or(0);

    Some(GpuStaticInfo {
        available: true,
        name: dev.name().unwrap_or_default(),
        uuid: dev.uuid().unwrap_or_default(),
        vram_total_mb: mem.total / (1024 * 1024),
        cuda_compute_major: cc.major,
        cuda_compute_minor: cc.minor,
        driver_version: driver,
        cuda_version: format!("{}.{}", cuda_raw / 1000, (cuda_raw % 1000) / 10),
    })
}

// ---------------------------------------------------------------------------
// Live stats (heartbeat loop)
// ---------------------------------------------------------------------------

/// Sample live GPU metrics. Returns `None` if GPU is unavailable.
///
/// Initializes NVML fresh each call -- this is cheap at 5-second intervals
/// and avoids lifetime/thread-safety issues with a long-lived handle.
pub fn get_live_stats() -> Option<GpuLiveStats> {
    let nvml = Nvml::init().ok()?;
    let dev = nvml.device_by_index(0).ok()?;
    let mem = dev.memory_info().ok()?;
    let util = dev.utilization_rates().ok()?;
    let temp = dev
        .temperature(nvml_wrapper::enum_wrappers::device::TemperatureSensor::Gpu)
        .unwrap_or(0);

    Some(GpuLiveStats {
        vram_used_mb: mem.used / (1024 * 1024),
        vram_free_mb: mem.free / (1024 * 1024),
        utilization_gpu_pct: util.gpu,
        utilization_mem_pct: util.memory,
        temperature_c: temp,
    })
}
