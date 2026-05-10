mod api_client;
mod auth;
mod commands;
mod disk_cleanup;
mod dora_lifecycle;
mod error;
mod facility_discovery;
mod gpu_detect;
mod hardware;
mod heartbeat;
mod identity;
mod ipc_client;
mod ipc_protocol;
mod model_cache;
mod offline_queue;
mod offline_sync;
mod qc_analysis;
mod s3_pusher;
mod state;
mod storage_config;
mod task_context;
mod trash;

use state::{AppState, IpcCommand};
use std::sync::Arc;
use tauri::Manager;
use tokio_util::sync::CancellationToken;

// ---------------------------------------------------------------------------
// App entry point
// ---------------------------------------------------------------------------

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    env_logger::init();

    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            // Resolve app data directory for config/session storage
            let base_app_data_dir = match app.path().app_data_dir() {
                Ok(dir) => dir,
                Err(e) => {
                    log::error!("Failed to get app data directory: {e}. Using $HOME/.teleop-station");
                    std::env::var("HOME")
                        .map(|h| std::path::PathBuf::from(h).join(".teleop-station"))
                        .unwrap_or_else(|_| std::path::PathBuf::from("/tmp/teleop-station"))
                }
            };

            // Load root .env so RECORDER_DATASET_ROOT, MINIO_*, etc. are
            // available via std::env::var regardless of how the app was launched.
            // dotenvy does NOT overwrite vars already set in the environment.
            let mut root_path: Option<std::path::PathBuf> = None;
            if let Ok(manifest_dir) = std::env::var("CARGO_MANIFEST_DIR") {
                // Dev mode: CARGO_MANIFEST_DIR = frontend/station/src-tauri, root = ../../..
                let root = std::path::Path::new(&manifest_dir)
                    .parent()
                    .and_then(|p| p.parent())
                    .and_then(|p| p.parent());
                if let Some(root) = root {
                    root_path = Some(root.to_path_buf());
                    let env_path = root.join(".env");
                    if env_path.exists() {
                        dotenvy::from_path(&env_path).ok();
                        log::info!("Loaded .env from {}", env_path.display());
                    }
                }
            } else {
                // Production build: try CWD/.env
                dotenvy::dotenv().ok();
            }

            // Profile support: TELEOP_PROFILE selects independent data dirs
            // and profile-specific .env overrides (e.g. .env.dev, .env.production).
            // When a profile is set, its .env file OVERRIDES root .env values.
            let profile = std::env::var("TELEOP_PROFILE").unwrap_or_default();
            if !profile.is_empty() {
                if let Some(ref root) = root_path {
                    let profile_env = root.join(format!(".env.{profile}"));
                    if profile_env.exists() {
                        dotenvy::from_path_override(&profile_env).ok();
                        log::info!("Loaded profile env from {}", profile_env.display());
                    }
                }
            } else if let Some(ref root) = root_path {
                // No profile set (plain `bun run tauri dev`): load .env.production
                // as a non-overriding fallback so keys only present there
                // (e.g. TELEOP_API_URL) are available without requiring
                // TELEOP_PROFILE=production. Dev settings from root .env
                // (MINIO_ENDPOINT, DB, etc.) are NOT overwritten.
                let prod_env = root.join(".env.production");
                if prod_env.exists() {
                    dotenvy::from_path(&prod_env).ok();
                    log::info!("Loaded .env.production fallback from {}", prod_env.display());
                }
            }

            let app_data_dir = if profile.is_empty() {
                base_app_data_dir
            } else {
                log::info!("Using profile: {profile}");
                base_app_data_dir.join(format!("profiles/{profile}"))
            };
            std::fs::create_dir_all(&app_data_dir).ok();

            // Resolve recording storage path: env override or default
            let recording_path = match std::env::var("RECORDER_DATASET_ROOT") {
                Ok(p) if !p.is_empty() => std::path::PathBuf::from(p),
                _ => app_data_dir.join("recordings"),
            };
            std::fs::create_dir_all(&recording_path).ok();
            log::info!("Recording storage path: {}", recording_path.display());

            // Create shared application state
            let app_state = Arc::new(AppState::new(app_data_dir.clone(), recording_path));

            // Load persisted hardware profile from disk (if exists)
            if let Ok(Some(profile)) = hardware::HardwareProfile::load(&app_data_dir) {
                let mut hp = app_state.hardware_profile.lock();
                *hp = profile;
                log::info!("Loaded hardware profile from disk");
            }

            // Initialize local SQLite database for upload queue + offline sync.
            // Wrapped in a 10s timeout so the app never hangs on a slow filesystem.
            // Commands already handle missing DB via get_db().
            let db_path = app_data_dir.join("teleop_queue.db");
            let db_conn = match tauri::async_runtime::block_on(async {
                match tokio::time::timeout(
                    std::time::Duration::from_secs(10),
                    offline_queue::init_db(&db_path),
                ).await {
                    Ok(result) => result,
                    Err(_) => {
                        log::error!("DB init timed out after 10s");
                        Err("Database initialization timed out".into())
                    }
                }
            }) {
                Ok(conn) => Some(conn),
                Err(e) => {
                    log::error!("Failed to initialize local database: {e}");
                    None
                }
            };
            if let Some(conn) = db_conn {
                let mut db_guard = app_state.db.lock();
                *db_guard = Some(conn);
            }

            // DB warmup: load episodes + reconcile queues in a single async block.
            // Wrapped in a 10s timeout so the app window never appears hung on
            // a slow filesystem or large episode count. On timeout, the app is
            // still usable — just without history until the next refresh.
            {
                let s3_config = s3_pusher::S3Config::load(Some(&app_data_dir));

                // Log S3 config at startup for diagnosability
                {
                    if s3_config.is_configured() {
                        let masked_key = if s3_config.secret_key.len() > 4 {
                            format!("{}****", &s3_config.secret_key[..4])
                        } else {
                            "****".to_string()
                        };
                        log::info!(
                            "S3 config: endpoint={}, bucket={}, access_key={}, secret_key={}",
                            s3_config.endpoint, s3_config.bucket, s3_config.access_key, masked_key,
                        );
                    } else {
                        log::warn!(
                            "Storage not configured — uploads will wait for R2/MinIO credentials \
                             (env vars, Settings UI, or API auto-provision after approval)"
                        );
                    }
                }

                if let Ok(db) = app_state.get_db() {
                    let state_ref = app_state.clone();
                    let recording_path = app_state.recording_path.clone();

                    tauri::async_runtime::block_on(async {
                        match tokio::time::timeout(
                            std::time::Duration::from_secs(10),
                            async {
                                // Run episode load and queue reconciliation concurrently
                                let (episodes_result, _) = tokio::join!(
                                    crate::offline_queue::get_episodes(&db, None),
                                    async {
                                        if let Err(e) = crate::offline_queue::reconcile_upload_queue(&db).await {
                                            log::warn!("Upload queue reconciliation failed: {e}");
                                        }
                                        if let Err(e) = crate::offline_queue::reconcile_deletion_queue(&db).await {
                                            log::warn!("Deletion queue reconciliation failed: {e}");
                                        }
                                    },
                                );

                                let episodes = episodes_result.unwrap_or_else(|e| {
                                    log::warn!("Failed to load episodes from SQLite: {e}");
                                    Vec::new()
                                });
                                log::info!("Loaded {} episodes from SQLite", episodes.len());
                                {
                                    let mut ep_guard = state_ref.episodes.lock();
                                    *ep_guard = episodes;
                                }

                                // Re-enqueue orphaned episodes (after reconciliation).
                                // Skip if storage is not configured (bucket would be empty).
                                if s3_config.is_configured() {
                                    match crate::offline_queue::reenqueue_orphaned_episodes(
                                        &db, &recording_path, &s3_config.bucket,
                                    ).await {
                                        Ok(n) if n > 0 => log::info!("Re-enqueued {n} orphaned episodes"),
                                        Err(e) => log::warn!("Orphan re-enqueue failed: {e}"),
                                        _ => {}
                                    }
                                }
                            },
                        ).await {
                            Ok(()) => {}
                            Err(_) => {
                                log::warn!("Episode warmup timed out after 10s — proceeding with empty episode list");
                            }
                        }
                    });
                }
            }

            // Create command channel for IPC client
            let (cmd_tx, cmd_rx) = tokio::sync::mpsc::channel::<IpcCommand>(128);

            // Store the sender in AppState so Tauri commands can use it
            {
                let mut tx_guard = app_state.ipc_tx.lock();
                *tx_guard = Some(cmd_tx);
            }

            // GPU detection: runs in background on a blocking thread.
            // Completes well before the first heartbeat tick (5s).
            let gpu_state = app_state.clone();
            tauri::async_runtime::spawn(async move {
                let gpu_info = tokio::task::spawn_blocking(gpu_detect::detect_gpu)
                    .await
                    .unwrap_or_default();
                if gpu_info.available {
                    log::info!(
                        "GPU detected: {} ({}MB VRAM)",
                        gpu_info.name,
                        gpu_info.vram_total_mb
                    );
                } else {
                    log::info!("No NVIDIA GPU detected, eval features will be unavailable");
                }
                let mut gi = gpu_state.gpu_info.lock();
                *gi = gpu_info;
            });

            // Dora orphan cleanup: runs in background (best-effort)
            {
                let project_root = if let Ok(manifest_dir) = std::env::var("CARGO_MANIFEST_DIR") {
                    std::path::Path::new(&manifest_dir)
                        .parent()
                        .and_then(|p| p.parent())
                        .and_then(|p| p.parent())
                        .map(|p| p.to_path_buf())
                } else {
                    std::env::current_exe()
                        .ok()
                        .and_then(|exe| exe.parent().and_then(|p| p.parent()).map(|p| p.to_path_buf()))
                };

                tauri::async_runtime::spawn(async move {
                    dora_lifecycle::process::kill_orphan_processes().await;
                    if let Ok(dora_bin) = dora_lifecycle::process::resolve_dora_binary() {
                        if let Some(ref root) = project_root {
                            let env = dora_lifecycle::process::build_dora_env(root);
                            dora_lifecycle::process::cleanup_stale(&dora_bin, &env).await.ok();
                        }
                    }
                    log::info!("Orphan Dora process cleanup complete");
                });
            }

            // Create cancellation token for clean shutdown
            let cancel = CancellationToken::new();

            // Make AppState available to Tauri commands via .manage()
            app.manage(app_state.clone());

            // Spawn the IPC client task
            let app_handle = app.handle().clone();
            let state_clone = app_state.clone();
            let cancel_clone = cancel.clone();
            tauri::async_runtime::spawn(async move {
                ipc_client::run_ipc_client(app_handle, state_clone, cmd_rx, cancel_clone).await;
            });

            // Spawn the S3 upload background task
            let app_handle_s3 = app.handle().clone();
            let state_s3 = app_state.clone();
            let cancel_s3 = cancel.clone();
            tauri::async_runtime::spawn(async move {
                s3_pusher::run_upload_loop(app_handle_s3, state_s3, cancel_s3).await;
            });

            // Spawn the S3 deletion background task (10s interval)
            let app_handle_del = app.handle().clone();
            let state_del = app_state.clone();
            let cancel_del = cancel.clone();
            tauri::async_runtime::spawn(async move {
                s3_pusher::run_deletion_loop(app_handle_del, state_del, cancel_del).await;
            });

            // Spawn the disk cleanup background task (60s interval)
            let state_cleanup = app_state.clone();
            let cancel_cleanup = cancel.clone();
            tauri::async_runtime::spawn(async move {
                disk_cleanup::run_disk_cleanup_loop(state_cleanup, cancel_cleanup).await;
            });

            // Spawn the heartbeat background task (5s interval)
            let app_handle_hb = app.handle().clone();
            let state_hb = app_state.clone();
            let cancel_hb = cancel.clone();
            tauri::async_runtime::spawn(async move {
                heartbeat::heartbeat_loop(app_handle_hb, state_hb, cancel_hb).await;
            });

            // Spawn the offline sync drain task (30s interval)
            let app_handle_sync = app.handle().clone();
            let state_sync = app_state.clone();
            let cancel_sync = cancel.clone();
            tauri::async_runtime::spawn(async move {
                offline_sync::drain_pending_calls(app_handle_sync, state_sync, cancel_sync).await;
            });

            // Spawn the camera hotplug monitor
            let app_handle_hp = app.handle().clone();
            let cancel_hp = cancel.clone();
            tauri::async_runtime::spawn(async move {
                hardware::hotplug::run_hotplug_monitor(app_handle_hp, cancel_hp).await;
            });

            // Store cancel token for shutdown (dropped when app exits)
            app.manage(cancel);

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            // Auth commands
            commands::initialize_auth,
            commands::generate_identity,
            commands::check_approval_status,
            commands::operator_login,
            commands::operator_logout,
            commands::get_auth_state,
            commands::get_cached_operators,
            commands::remove_cached_operator,
            commands::switch_operator,
            // Server config commands
            commands::get_env_api_url,
            commands::get_configured_api_url,
            commands::update_api_url,
            // Storage config commands
            commands::get_storage_config,
            commands::update_storage_config,
            commands::provision_storage,
            commands::test_storage_connection,
            commands::test_persisted_storage,
            // Facility discovery commands
            commands::discover_facility,
            commands::get_facility_info,
            commands::enroll_station,
            commands::refresh_credentials,
            commands::get_facility_status,
            commands::clear_facility_config,
            // Connection commands
            commands::connect_dora,
            commands::disconnect_dora,
            commands::get_dora_status,
            // Lease commands
            commands::acquire_lease,
            commands::release_lease,
            // Camera commands
            commands::get_camera_frames,
            commands::get_preview_frames,
            // Teleop commands
            commands::enable_teleop,
            commands::disable_teleop,
            commands::emergency_stop,
            // Control mode commands
            commands::set_control_mode,
            // VLA model commands
            commands::load_model,
            commands::unload_model,
            // Recording commands
            commands::start_recording,
            commands::stop_recording,
            commands::discard_recording,
            // Task queue commands
            commands::fetch_collections,
            commands::get_qc_task_summary,
            commands::complete_collection,
            commands::resume_collection,
            commands::get_task_details,
            commands::select_task,
            commands::clear_task_context,
            commands::get_task_context,
            commands::set_use_pyrealsense,
            // Upload queue commands
            commands::get_upload_queue,
            commands::get_upload_queue_depth,
            commands::queue_episode_upload,
            commands::cancel_upload,
            commands::retry_failed_uploads,
            commands::upload_dataset_meta,
            commands::get_pending_sync_count,
            // Episode lifecycle commands
            commands::finalize_episode,
            commands::delete_episode,
            commands::restore_episode,
            commands::list_local_episodes,
            commands::get_effective_episode_count,
            commands::list_collection_episodes,
            // Trial commands
            commands::create_trial,
            commands::update_trial,
            // Connectivity commands
            commands::get_connectivity,
            // GPU commands
            commands::get_gpu_info,
            commands::get_gpu_live_stats,
            // Model cache commands
            commands::download_model,
            commands::cancel_model_download,
            commands::is_model_cached,
            commands::get_model_cache_status,
            commands::clear_model_cache,
            commands::clear_all_model_cache,
            // System commands
            commands::get_recording_path,
            commands::get_episode_thumbnail,
            commands::get_disk_usage,
            // Hardware commands
            commands::scan_hardware,
            commands::scan_single_camera,
            commands::refresh_hardware_state,
            commands::enable_can_interface,
            commands::enable_can_batch,
            commands::reset_can_usb,
            commands::set_can_role_override,
            commands::confirm_arm_type,
            commands::set_gripper_type,
            commands::set_arm_platform,
            commands::validate_camera_assignments,
            commands::assign_camera_role,
            commands::unassign_camera_role,
            commands::set_camera_assignment,
            commands::save_camera_settings,
            commands::quick_setup,
            commands::check_hardware_unchanged,
            commands::install_udev_rules,
            commands::get_hardware_profile,
            commands::mark_setup_complete,
            commands::sync_hardware_to_api,
            commands::start_camera_preview,
            commands::stop_camera_preview,
            commands::stop_all_camera_previews,
            // CAN diagnostics
            commands::diagnose_can_interface,
            // Trigger squeeze detection
            commands::listen_trigger_squeeze,
            // Bimanual arm identification
            commands::identify_bimanual_leaders,
            commands::identify_bimanual_followers,
            // Setup wizard
            commands::run_setup_wizard,
            // Dora session lifecycle commands
            commands::run_preflight_checks,
            commands::start_dora_session,
            commands::stop_dora_session,
            commands::restart_dora_session,
            commands::get_session_state,
            commands::get_session_yaml,
            commands::start_log_stream,
            commands::stop_log_stream,
            commands::get_dataflow_health,
            commands::get_node_list,
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app_handle, event| match event {
            // ── Close guard: confirm before quitting during active session/recording ──
            tauri::RunEvent::WindowEvent {
                event: tauri::WindowEvent::CloseRequested { api, .. },
                ..
            } => {
                let app_state: tauri::State<'_, Arc<AppState>> = app_handle.state();
                let is_recording = app_state.status.lock().recording.is_recording;
                let session_active = !matches!(
                    app_state.get_session_state(),
                    dora_lifecycle::DoraSessionState::Idle
                );

                if is_recording || session_active {
                    let msg = if is_recording {
                        "A recording is in progress. Closing will discard the current episode.\n\nClose anyway?"
                    } else {
                        "A Dora session is running. Closing will shut it down.\n\nClose anyway?"
                    };

                    let confirmed = rfd::MessageDialog::new()
                        .set_level(rfd::MessageLevel::Warning)
                        .set_title("Confirm Close")
                        .set_description(msg)
                        .set_buttons(rfd::MessageButtons::YesNo)
                        .show()
                        == rfd::MessageDialogResult::Yes;

                    if !confirmed {
                        api.prevent_close();
                    }
                }
            }

            // ── Exit: clean up Dora session + preview threads ──
            tauri::RunEvent::Exit => {
                let app_state: tauri::State<'_, Arc<AppState>> = app_handle.state();

                // Stop camera preview threads (V4L2 devices must be released)
                hardware::preview::stop_all_previews(&app_state.preview_threads, &app_state.preview_frames);

                // Shut down any running Dora session (daemon, dataflow, operators)
                let needs_cleanup = !matches!(
                    app_state.get_session_state(),
                    dora_lifecycle::DoraSessionState::Idle
                );

                if needs_cleanup {
                    log::info!("App exiting with active Dora session — shutting down");

                    // Cancel health monitor & log streams
                    if let Some(ref t) = *app_state.health_cancel.lock() {
                        t.cancel();
                    }
                    if let Some(ref t) = *app_state.log_cancel.lock() {
                        t.cancel();
                    }

                    // Run the full session stop sequence (IPC disconnect, dora stop,
                    // dora destroy, kill orphans). block_on is safe here because the
                    // Tokio runtime hasn't been dropped yet.
                    // Wrapped in a 20s wall-clock timeout so the app never hangs
                    // if Dora's RPC is unresponsive. Orphaned processes get cleaned
                    // up on next startup by the existing cleanup_stale call.
                    let ah = app_handle.clone();
                    let state_clone = (*app_state).clone();
                    let _ = tauri::async_runtime::block_on(async move {
                        match tokio::time::timeout(
                            std::time::Duration::from_secs(20),
                            dora_lifecycle::session::stop_session(&ah, &state_clone),
                        ).await {
                            Ok(result) => result,
                            Err(_) => {
                                log::warn!("Dora session cleanup timed out after 20s — forcing exit");
                                Ok(())
                            }
                        }
                    });

                    log::info!("Dora session cleanup complete");
                }
            }

            _ => {}
        });
}
