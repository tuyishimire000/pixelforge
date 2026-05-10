//! Incremental Parquet Writer for Robot State/Action Data
//!
//! Streams joint state and action data to Parquet in LeRobot v2.1 format.
//! Uses batch flushing (every BATCH_SIZE paired rows) so memory stays constant
//! regardless of recording length, and computes statistics online via Welford's
//! algorithm so finalization is near-instant.

use std::fs::{self, File};
use std::path::PathBuf;
use std::sync::Arc;

use arrow::array::{
    ArrayRef, BooleanArray, Float32Array, Float32Builder, Int64Array, ListBuilder, StructArray,
};
use arrow::datatypes::{DataType, Field, Schema};
use arrow::record_batch::RecordBatch;
use parquet::arrow::ArrowWriter;
use parquet::basic::Compression;
use parquet::file::properties::WriterProperties;
use tracing::debug;

use crate::RecorderError;

/// Number of paired (state+action) rows to buffer before flushing a batch to disk.
const BATCH_SIZE: usize = 2000;

/// Running statistics using Welford's online algorithm.
///
/// Computes mean, variance, min, max per dimension in a single pass with O(1) memory.
struct OnlineStats {
    dim: usize,
    count: u64,
    mean: Vec<f64>,
    m2: Vec<f64>,
    min: Vec<f64>,
    max: Vec<f64>,
}

impl OnlineStats {
    fn new(dim: usize) -> Self {
        Self {
            dim,
            count: 0,
            mean: vec![0.0; dim],
            m2: vec![0.0; dim],
            min: vec![f64::INFINITY; dim],
            max: vec![f64::NEG_INFINITY; dim],
        }
    }

    /// Update running statistics with a new observation.
    fn update(&mut self, values: &[f64]) {
        self.count = self.count.saturating_add(1);
        let n = self.count as f64;

        for i in 0..self.dim {
            let x = values.get(i).copied().unwrap_or(0.0);
            let delta = x - self.mean[i];
            self.mean[i] += delta / n;
            let delta2 = x - self.mean[i];
            self.m2[i] += delta * delta2;
            self.min[i] = self.min[i].min(x);
            self.max[i] = self.max[i].max(x);
        }
    }

    /// Produce the final statistics as a JSON value matching LeRobot v2.1 format.
    fn finish(&self) -> serde_json::Value {
        if self.count == 0 {
            return serde_json::json!({});
        }

        let n = self.count as f64;
        let stds: Vec<f64> = self.m2.iter().map(|m2| (m2 / n).sqrt()).collect();

        serde_json::json!({
            "mean": self.mean,
            "std": stds,
            "min": self.min,
            "max": self.max,
            "count": [self.count]
        })
    }
}

/// Statistics returned from a finalized episode.
pub struct EpisodeStats {
    pub rows_written: u64,
    pub state_stats: serde_json::Value,
    pub action_stats: serde_json::Value,
}

/// Incremental parquet writer that streams state+action rows to disk.
///
/// Rows are buffered in memory up to `BATCH_SIZE` paired rows, then flushed
/// as an Arrow RecordBatch. Statistics are computed online so finalization
/// only needs to flush the remaining partial batch and close the file.
pub struct ParquetWriter {
    writer: Option<ArrowWriter<File>>,
    schema: Arc<Schema>,
    output_path: PathBuf,

    state_buffer: Vec<Vec<f64>>,
    action_buffer: Vec<Vec<f64>>,

    state_dim: usize,
    action_dim: usize,
    fps: u32,
    video_paths: Vec<String>,

    episode_index: u32,
    global_index_offset: u64,
    task_index: u32,

    rows_written: u64,
    state_stats: OnlineStats,
    action_stats: OnlineStats,
}

impl ParquetWriter {
    /// Create a new incremental parquet writer.
    ///
    /// Opens the output file and ArrowWriter immediately so batches can be
    /// streamed during recording.
    pub fn new(
        output_path: PathBuf,
        state_dim: usize,
        action_dim: usize,
        fps: u32,
        camera_names: &[String],
        episode_index: u32,
        global_index_offset: u64,
        task_index: u32,
    ) -> Result<Self, RecorderError> {
        // Build schema
        let list_f32_type =
            DataType::List(Arc::new(Field::new("item", DataType::Float32, true)));
        let video_struct_type = DataType::Struct(
            vec![
                Field::new("path", DataType::Utf8, false),
                Field::new("timestamp", DataType::Float32, false),
            ]
            .into(),
        );

        let mut fields = vec![
            Field::new("timestamp", DataType::Float32, false),
            Field::new("frame_index", DataType::Int64, false),
            Field::new("episode_index", DataType::Int64, false),
            Field::new("index", DataType::Int64, false),
            Field::new("task_index", DataType::Int64, false),
            Field::new("next.done", DataType::Boolean, false),
            Field::new("observation.state", list_f32_type.clone(), false),
            Field::new("action", list_f32_type, false),
        ];

        let mut video_paths = Vec::new();
        for camera_name in camera_names {
            fields.push(Field::new(
                format!("observation.images.{}", camera_name),
                video_struct_type.clone(),
                false,
            ));
            video_paths.push(format!(
                "videos/chunk-000/observation.images.{}/episode_{:06}.mp4",
                camera_name, episode_index
            ));
        }

        let schema = Arc::new(Schema::new(fields));

        // Ensure parent directory exists
        if let Some(parent) = output_path.parent() {
            fs::create_dir_all(parent)?;
        }

        let file = File::create(&output_path)?;
        let props = WriterProperties::builder()
            .set_compression(Compression::SNAPPY)
            .set_writer_version(parquet::file::properties::WriterVersion::PARQUET_2_0)
            .set_statistics_enabled(parquet::file::properties::EnabledStatistics::Page)
            .build();

        let writer = ArrowWriter::try_new(file, schema.clone(), Some(props))
            .map_err(|e| RecorderError::Parquet(format!("Failed to create writer: {}", e)))?;

        Ok(Self {
            writer: Some(writer),
            schema,
            output_path,
            state_buffer: Vec::with_capacity(BATCH_SIZE),
            action_buffer: Vec::with_capacity(BATCH_SIZE),
            state_dim,
            action_dim,
            fps,
            video_paths,
            episode_index,
            global_index_offset,
            task_index,
            rows_written: 0,
            state_stats: OnlineStats::new(state_dim),
            action_stats: OnlineStats::new(action_dim),
        })
    }

    /// Push a state observation. Takes ownership to avoid reallocation.
    pub fn push_state(&mut self, position: Vec<f64>) -> Result<(), RecorderError> {
        if position.len() != self.state_dim {
            return Err(RecorderError::Config(format!(
                "State dimension mismatch: expected {}, got {}",
                self.state_dim,
                position.len()
            )));
        }

        self.state_stats.update(&position);
        self.state_buffer.push(position);
        self.maybe_flush(false)
    }

    /// Push an action command. Takes ownership to avoid reallocation.
    pub fn push_action(&mut self, position: Vec<f64>) -> Result<(), RecorderError> {
        if position.len() != self.action_dim {
            return Err(RecorderError::Config(format!(
                "Action dimension mismatch: expected {}, got {}",
                self.action_dim,
                position.len()
            )));
        }

        self.action_stats.update(&position);
        self.action_buffer.push(position);
        self.maybe_flush(false)
    }

    fn maybe_flush(&mut self, is_final: bool) -> Result<(), RecorderError> {
        let paired = self.state_buffer.len().min(self.action_buffer.len());
        if paired == 0 {
            return Ok(());
        }
        if is_final {
            return self.flush_batch(paired, true);
        }
        // Mid-recording: only flush when we have MORE than BATCH_SIZE,
        // always keeping at least 1 row for finalize to mark done=true.
        if paired > BATCH_SIZE {
            self.flush_batch(BATCH_SIZE, false)
        } else {
            Ok(())
        }
    }

    /// Drain `n` paired rows from buffers and write a RecordBatch.
    fn flush_batch(&mut self, n: usize, is_final: bool) -> Result<(), RecorderError> {
        let states: Vec<Vec<f64>> = self.state_buffer.drain(..n).collect();
        let actions: Vec<Vec<f64>> = self.action_buffer.drain(..n).collect();

        let batch = self.build_record_batch(&states, &actions, is_final)?;

        let writer = self
            .writer
            .as_mut()
            .ok_or_else(|| RecorderError::InvalidState("Writer already closed".to_string()))?;

        writer
            .write(&batch)
            .map_err(|e| RecorderError::Parquet(format!("Failed to write batch: {}", e)))?;

        self.rows_written += n as u64;

        debug!(
            "Flushed {} rows to parquet (total: {})",
            n, self.rows_written
        );

        Ok(())
    }

    /// Build an Arrow RecordBatch from buffered state/action rows.
    fn build_record_batch(
        &self,
        states: &[Vec<f64>],
        actions: &[Vec<f64>],
        is_final: bool,
    ) -> Result<RecordBatch, RecorderError> {
        let n = states.len();
        let base_frame = self.rows_written;
        let base_global = self.global_index_offset + self.rows_written;

        let mut columns: Vec<ArrayRef> = Vec::new();

        // timestamp (relative: frame_index / fps)
        let timestamps: Vec<f32> = (0..n)
            .map(|i| (base_frame + i as u64) as f32 / self.fps as f32)
            .collect();
        columns.push(Arc::new(Float32Array::from(timestamps)));

        // frame_index
        let frame_indices: Vec<i64> = (0..n).map(|i| (base_frame + i as u64) as i64).collect();
        columns.push(Arc::new(Int64Array::from(frame_indices)));

        // episode_index
        columns.push(Arc::new(Int64Array::from(vec![
            self.episode_index as i64;
            n
        ])));

        // global index
        let global_indices: Vec<i64> =
            (0..n).map(|i| (base_global + i as u64) as i64).collect();
        columns.push(Arc::new(Int64Array::from(global_indices)));

        // task_index
        columns.push(Arc::new(Int64Array::from(vec![
            self.task_index as i64;
            n
        ])));

        // next.done — only the very last row of the very last batch is true
        let mut done = vec![false; n];
        if is_final && !done.is_empty() {
            done[n - 1] = true;
        }
        columns.push(Arc::new(BooleanArray::from(done)));

        // observation.state
        columns.push(build_list_f32_array(states, self.state_dim));

        // action
        columns.push(build_list_f32_array(actions, self.action_dim));

        // video reference columns
        for video_path in &self.video_paths {
            columns.push(build_video_struct_array(
                video_path,
                n,
                self.fps,
                base_frame,
            )?);
        }

        RecordBatch::try_new(self.schema.clone(), columns)
            .map_err(|e| RecorderError::Parquet(format!("Failed to create record batch: {}", e)))
    }

    /// Flush remaining rows, close writer, return episode statistics.
    pub fn finalize(&mut self) -> Result<EpisodeStats, RecorderError> {
        // Warn if buffers are imbalanced — orphaned rows will be silently discarded
        let state_remaining = self.state_buffer.len();
        let action_remaining = self.action_buffer.len();
        if state_remaining != action_remaining {
            tracing::warn!(
                state_buffered = state_remaining,
                action_buffered = action_remaining,
                orphaned = state_remaining.abs_diff(action_remaining),
                path = %self.output_path.display(),
                "Buffer imbalance at finalize — orphaned rows will be discarded"
            );
        }

        // Flush any remaining paired rows
        self.maybe_flush(true)?;

        // Close the writer
        let writer = self
            .writer
            .take()
            .ok_or_else(|| RecorderError::InvalidState("Writer already closed".to_string()))?;

        writer
            .close()
            .map_err(|e| RecorderError::Parquet(format!("Failed to close writer: {}", e)))?;

        debug!(
            "Finalized parquet: {} rows written to {}",
            self.rows_written,
            self.output_path.display()
        );

        Ok(EpisodeStats {
            rows_written: self.rows_written,
            state_stats: self.state_stats.finish(),
            action_stats: self.action_stats.finish(),
        })
    }

    /// Discard the current recording — drop writer and delete partial file.
    pub fn discard(&mut self) {
        // Drop the writer (closes file handle)
        self.writer.take();

        // Delete partial parquet file
        if self.output_path.exists() {
            let _ = fs::remove_file(&self.output_path);
        }
    }

    /// Number of rows written so far (flushed + buffered).
    pub fn row_count(&self) -> u64 {
        self.rows_written + self.state_buffer.len().min(self.action_buffer.len()) as u64
    }

    /// Estimated memory usage in bytes (buffers only — flushed data is on disk).
    pub fn memory_usage(&self) -> usize {
        let state_bytes = self.state_buffer.len() * self.state_dim * 8;
        let action_bytes = self.action_buffer.len() * self.action_dim * 8;
        state_bytes + action_bytes
    }
}

/// Build a list<float32> Arrow array from position vectors.
fn build_list_f32_array(rows: &[Vec<f64>], dim: usize) -> ArrayRef {
    let mut builder = ListBuilder::new(Float32Builder::new());

    for row in rows {
        let values = builder.values();
        for j in 0..dim {
            values.append_value(row.get(j).copied().unwrap_or(0.0) as f32);
        }
        builder.append(true);
    }

    Arc::new(builder.finish())
}

/// Build a struct{path: utf8, timestamp: float32} array for video references.
fn build_video_struct_array(
    video_path: &str,
    num_frames: usize,
    fps: u32,
    base_frame: u64,
) -> Result<ArrayRef, RecorderError> {
    let paths: Vec<&str> = vec![video_path; num_frames];
    let timestamps: Vec<f32> = (0..num_frames)
        .map(|i| (base_frame + i as u64) as f32 / fps as f32)
        .collect();

    let path_array: ArrayRef = Arc::new(arrow::array::StringArray::from(paths));
    let timestamp_array: ArrayRef = Arc::new(Float32Array::from(timestamps));

    let struct_fields = vec![
        Field::new("path", DataType::Utf8, false),
        Field::new("timestamp", DataType::Float32, false),
    ];

    let arr = StructArray::try_new(struct_fields.into(), vec![path_array, timestamp_array], None)
        .map_err(|e| RecorderError::Parquet(format!("Failed to create video struct array: {}", e)))?;
    Ok(Arc::new(arr))
}

#[cfg(test)]
mod tests {
    use super::*;
    use arrow::array::Array;
    use tempfile::tempdir;

    fn make_writer(dir: &std::path::Path, state_dim: usize, action_dim: usize) -> ParquetWriter {
        let path = dir.join("data/chunk-000/episode_000000.parquet");
        ParquetWriter::new(
            path,
            state_dim,
            action_dim,
            30,
            &["wrist".to_string(), "env1".to_string()],
            0,
            0,
            0,
        )
        .unwrap()
    }

    #[test]
    fn test_writer_creation() {
        let tmp = tempdir().unwrap();
        let writer = make_writer(tmp.path(), 7, 7);
        assert_eq!(writer.row_count(), 0);
    }

    #[test]
    fn test_push_state_and_action() {
        let tmp = tempdir().unwrap();
        let mut writer = make_writer(tmp.path(), 7, 7);

        writer.push_state(vec![0.0; 7]).unwrap();
        writer.push_action(vec![0.0; 7]).unwrap();
        assert_eq!(writer.row_count(), 1);
    }

    #[test]
    fn test_dimension_mismatch() {
        let tmp = tempdir().unwrap();
        let mut writer = make_writer(tmp.path(), 7, 7);

        assert!(writer.push_state(vec![0.0; 5]).is_err());
        assert!(writer.push_action(vec![0.0; 5]).is_err());
    }

    #[test]
    fn test_finalize_writes_parquet() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = ParquetWriter::new(
            path.clone(),
            7,
            7,
            30,
            &["wrist".to_string(), "env1".to_string()],
            0,
            0,
            0,
        )
        .unwrap();

        for i in 0..10 {
            let pos: Vec<f64> = (0..7).map(|j| (i * 7 + j) as f64 * 0.1).collect();
            writer.push_state(pos.clone()).unwrap();
            writer.push_action(pos).unwrap();
        }

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, 10);
        assert!(path.exists());

        // Read back and verify schema
        let file = File::open(&path).unwrap();
        let reader =
            parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file).unwrap();
        let arrow_schema = reader.schema();

        assert!(arrow_schema.field_with_name("timestamp").is_ok());
        assert!(arrow_schema.field_with_name("frame_index").is_ok());
        assert!(arrow_schema.field_with_name("episode_index").is_ok());
        assert!(arrow_schema.field_with_name("index").is_ok());
        assert!(arrow_schema.field_with_name("task_index").is_ok());
        assert!(arrow_schema.field_with_name("next.done").is_ok());
        assert!(arrow_schema.field_with_name("observation.state").is_ok());
        assert!(arrow_schema.field_with_name("action").is_ok());
        assert!(arrow_schema
            .field_with_name("observation.images.wrist")
            .is_ok());
        assert!(arrow_schema
            .field_with_name("observation.images.env1")
            .is_ok());

        // Verify types
        let ts_field = arrow_schema.field_with_name("timestamp").unwrap();
        assert_eq!(*ts_field.data_type(), DataType::Float32);

        let state_field = arrow_schema.field_with_name("observation.state").unwrap();
        assert!(matches!(state_field.data_type(), DataType::List(_)));

        let action_field = arrow_schema.field_with_name("action").unwrap();
        assert!(matches!(action_field.data_type(), DataType::List(_)));

        let task_field = arrow_schema.field_with_name("task_index").unwrap();
        assert_eq!(*task_field.data_type(), DataType::Int64);
    }

    #[test]
    fn test_global_index_offset() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000001.parquet");
        let mut writer = ParquetWriter::new(
            path.clone(),
            7,
            7,
            30,
            &["wrist".to_string()],
            1,
            300, // Previous episode had 300 frames
            0,
        )
        .unwrap();

        for _ in 0..5 {
            writer.push_state(vec![0.1; 7]).unwrap();
            writer.push_action(vec![0.1; 7]).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader =
            parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
                .unwrap()
                .build()
                .unwrap();

        for batch in reader {
            let batch = batch.unwrap();
            let index_col = batch
                .column_by_name("index")
                .unwrap()
                .as_any()
                .downcast_ref::<Int64Array>()
                .unwrap();

            assert_eq!(index_col.value(0), 300);
            assert_eq!(index_col.value(4), 304);
        }
    }

    #[test]
    fn test_relative_timestamps() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer =
            ParquetWriter::new(path.clone(), 7, 7, 30, &[], 0, 0, 0).unwrap();

        for _ in 0..3 {
            writer.push_state(vec![0.1; 7]).unwrap();
            writer.push_action(vec![0.1; 7]).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader =
            parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
                .unwrap()
                .build()
                .unwrap();

        for batch in reader {
            let batch = batch.unwrap();
            let ts_col = batch
                .column_by_name("timestamp")
                .unwrap()
                .as_any()
                .downcast_ref::<Float32Array>()
                .unwrap();

            assert!((ts_col.value(0) - 0.0).abs() < 0.001);
            assert!((ts_col.value(1) - 1.0 / 30.0).abs() < 0.001);
            assert!((ts_col.value(2) - 2.0 / 30.0).abs() < 0.001);
        }
    }

    #[test]
    fn test_incremental_flush() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer =
            ParquetWriter::new(path.clone(), 3, 3, 30, &[], 0, 0, 0).unwrap();

        // Push more than BATCH_SIZE rows
        for i in 0..(BATCH_SIZE + 500) {
            let v = vec![i as f64; 3];
            writer.push_state(v.clone()).unwrap();
            writer.push_action(v).unwrap();
        }

        // Should have flushed one batch already (flush triggers at paired > BATCH_SIZE)
        assert!(writer.rows_written >= BATCH_SIZE as u64);
        // Total row_count includes buffered
        assert_eq!(writer.row_count(), (BATCH_SIZE + 500) as u64);

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, (BATCH_SIZE + 500) as u64);

        // Verify file has all rows
        let file = File::open(&path).unwrap();
        let reader =
            parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
                .unwrap()
                .build()
                .unwrap();

        let total: usize = reader.map(|b| b.unwrap().num_rows()).sum();
        assert_eq!(total, BATCH_SIZE + 500);
    }

    #[test]
    fn test_next_done_across_batches() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer =
            ParquetWriter::new(path.clone(), 3, 3, 30, &[], 0, 0, 0).unwrap();

        // Push exactly BATCH_SIZE + 1 rows so we get two batches
        for i in 0..(BATCH_SIZE + 1) {
            let v = vec![i as f64; 3];
            writer.push_state(v.clone()).unwrap();
            writer.push_action(v).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader =
            parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
                .unwrap()
                .build()
                .unwrap();

        let mut all_done: Vec<bool> = Vec::new();
        for batch in reader {
            let batch = batch.unwrap();
            let done_col = batch
                .column_by_name("next.done")
                .unwrap()
                .as_any()
                .downcast_ref::<BooleanArray>()
                .unwrap();
            for i in 0..done_col.len() {
                all_done.push(done_col.value(i));
            }
        }

        assert_eq!(all_done.len(), BATCH_SIZE + 1);
        // Only the very last row should be true
        for (i, &d) in all_done.iter().enumerate() {
            if i == BATCH_SIZE {
                assert!(d, "Last row should be done=true");
            } else {
                assert!(!d, "Row {} should be done=false", i);
            }
        }
    }

    #[test]
    fn test_online_stats_match_two_pass() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer =
            ParquetWriter::new(path, 3, 3, 30, &[], 0, 0, 0).unwrap();

        let data = vec![
            vec![1.0, 2.0, 3.0],
            vec![3.0, 4.0, 5.0],
            vec![5.0, 6.0, 7.0],
        ];

        for row in &data {
            writer.push_state(row.clone()).unwrap();
            writer.push_action(row.clone()).unwrap();
        }

        let stats = writer.finalize().unwrap();
        let state_stats = stats.state_stats.as_object().unwrap();

        let mean = state_stats["mean"].as_array().unwrap();
        assert!((mean[0].as_f64().unwrap() - 3.0).abs() < 1e-10);
        assert!((mean[1].as_f64().unwrap() - 4.0).abs() < 1e-10);
        assert!((mean[2].as_f64().unwrap() - 5.0).abs() < 1e-10);

        let min = state_stats["min"].as_array().unwrap();
        assert!((min[0].as_f64().unwrap() - 1.0).abs() < 1e-10);

        let max = state_stats["max"].as_array().unwrap();
        assert!((max[0].as_f64().unwrap() - 5.0).abs() < 1e-10);

        let count = state_stats["count"].as_array().unwrap();
        assert_eq!(count[0].as_u64().unwrap(), 3);

        // Verify std (population std for [1,3,5] = sqrt(8/3) ≈ 1.6329931...)
        let std_vals = state_stats["std"].as_array().unwrap();
        let expected_std = (8.0_f64 / 3.0).sqrt();
        assert!(
            (std_vals[0].as_f64().unwrap() - expected_std).abs() < 1e-10,
            "std mismatch: got {}, expected {}",
            std_vals[0].as_f64().unwrap(),
            expected_std
        );
    }

    #[test]
    fn test_buffer_imbalance_discards_orphans() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer =
            ParquetWriter::new(path.clone(), 3, 3, 30, &[], 0, 0, 0).unwrap();

        // Push 5 paired rows + 1 extra unpaired state row
        for _ in 0..5 {
            writer.push_state(vec![1.0; 3]).unwrap();
            writer.push_action(vec![1.0; 3]).unwrap();
        }
        writer.push_state(vec![9.0; 3]).unwrap(); // orphaned — no matching action

        let stats = writer.finalize().unwrap();
        // Only 5 paired rows should have been written; the orphan is discarded
        assert_eq!(stats.rows_written, 5);
    }

    #[test]
    fn test_discard_deletes_file() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer =
            ParquetWriter::new(path.clone(), 3, 3, 30, &[], 0, 0, 0).unwrap();

        writer.push_state(vec![1.0; 3]).unwrap();
        writer.push_action(vec![1.0; 3]).unwrap();
        assert!(path.exists());

        writer.discard();
        assert!(!path.exists());
    }

    #[test]
    fn test_global_index_across_batches() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = ParquetWriter::new(
            path.clone(),
            3,
            3,
            30,
            &[],
            0,
            100, // offset
            0,
        )
        .unwrap();

        // Push enough for 2 batches
        let total = BATCH_SIZE + 10;
        for i in 0..total {
            let v = vec![i as f64; 3];
            writer.push_state(v.clone()).unwrap();
            writer.push_action(v).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader =
            parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
                .unwrap()
                .build()
                .unwrap();

        let mut all_indices: Vec<i64> = Vec::new();
        for batch in reader {
            let batch = batch.unwrap();
            let idx_col = batch
                .column_by_name("index")
                .unwrap()
                .as_any()
                .downcast_ref::<Int64Array>()
                .unwrap();
            for i in 0..idx_col.len() {
                all_indices.push(idx_col.value(i));
            }
        }

        assert_eq!(all_indices.len(), total);
        // First row should be offset=100, last should be 100+total-1
        assert_eq!(all_indices[0], 100);
        assert_eq!(all_indices[total - 1], 100 + total as i64 - 1);
        // Indices should be strictly sequential
        for i in 1..all_indices.len() {
            assert_eq!(all_indices[i], all_indices[i - 1] + 1);
        }
    }

    #[test]
    fn test_bimanual_14dof_roundtrip() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = ParquetWriter::new(
            path.clone(),
            14,
            14,
            30,
            &["left_wrist".to_string()],
            0,
            0,
            0,
        )
        .unwrap();

        // Push 10 frames of 14-DOF data (7 left + 7 right)
        for i in 0..10 {
            let state: Vec<f64> = (0..14).map(|j| (i * 14 + j) as f64 * 0.01).collect();
            let action: Vec<f64> = (0..14).map(|j| (i * 14 + j) as f64 * 0.02).collect();
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, 10);

        // Verify stats have 14-element vectors
        let state_stats = stats.state_stats.as_object().unwrap();
        let mean = state_stats["mean"].as_array().unwrap();
        assert_eq!(mean.len(), 14);
        let min = state_stats["min"].as_array().unwrap();
        assert_eq!(min.len(), 14);
        let max = state_stats["max"].as_array().unwrap();
        assert_eq!(max.len(), 14);
        let std_vals = state_stats["std"].as_array().unwrap();
        assert_eq!(std_vals.len(), 14);
        let count = state_stats["count"].as_array().unwrap();
        assert_eq!(count[0].as_u64().unwrap(), 10);

        // Read back and verify list lengths in parquet
        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();

        for batch in reader {
            let batch = batch.unwrap();
            let state_col = batch
                .column_by_name("observation.state")
                .unwrap()
                .as_any()
                .downcast_ref::<arrow::array::ListArray>()
                .unwrap();

            // Each row should have 14 elements
            for i in 0..state_col.len() {
                let list = state_col.value(i);
                assert_eq!(list.len(), 14, "Row {} state list length mismatch", i);
            }
        }
    }

    #[test]
    fn test_exact_batch_size_has_done_flag() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = ParquetWriter::new(path.clone(), 3, 3, 30, &[], 0, 0, 0).unwrap();

        for i in 0..BATCH_SIZE {
            let v = vec![i as f64; 3];
            writer.push_state(v.clone()).unwrap();
            writer.push_action(v).unwrap();
        }

        // Should NOT have flushed mid-recording (paired == BATCH_SIZE, not >)
        assert_eq!(writer.rows_written, 0);

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, BATCH_SIZE as u64);

        // Verify last row has done=true
        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap().build().unwrap();
        let mut all_done: Vec<bool> = Vec::new();
        for batch in reader {
            let batch = batch.unwrap();
            let done_col = batch.column_by_name("next.done").unwrap()
                .as_any().downcast_ref::<BooleanArray>().unwrap();
            for i in 0..done_col.len() {
                all_done.push(done_col.value(i));
            }
        }
        assert_eq!(all_done.len(), BATCH_SIZE);
        assert!(all_done[BATCH_SIZE - 1], "Last row should be done=true");
        for i in 0..BATCH_SIZE - 1 {
            assert!(!all_done[i], "Row {} should be done=false", i);
        }
    }

    #[test]
    fn test_triple_batch_size_has_done_flag() {
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = ParquetWriter::new(path.clone(), 3, 3, 30, &[], 0, 0, 0).unwrap();

        let total = BATCH_SIZE * 3;
        for i in 0..total {
            let v = vec![i as f64; 3];
            writer.push_state(v.clone()).unwrap();
            writer.push_action(v).unwrap();
        }

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, total as u64);

        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap().build().unwrap();
        let mut all_done: Vec<bool> = Vec::new();
        for batch in reader {
            let batch = batch.unwrap();
            let done_col = batch.column_by_name("next.done").unwrap()
                .as_any().downcast_ref::<BooleanArray>().unwrap();
            for i in 0..done_col.len() {
                all_done.push(done_col.value(i));
            }
        }
        assert_eq!(all_done.len(), total);
        assert!(all_done[total - 1], "Last row should be done=true");
        for i in 0..total - 1 {
            assert!(!all_done[i], "Row {} should be done=false", i);
        }
    }

    #[test]
    fn test_bimanual_dimension_mismatch() {
        let tmp = tempdir().unwrap();
        let mut writer = make_writer(tmp.path(), 14, 14);

        // Push 7-DOF data to a 14-DOF writer — should error
        let result = writer.push_state(vec![0.0; 7]);
        assert!(result.is_err());
        let err_msg = result.unwrap_err().to_string();
        assert!(
            err_msg.contains("expected 14") && err_msg.contains("got 7"),
            "Unexpected error: {}",
            err_msg
        );

        let result = writer.push_action(vec![0.0; 7]);
        assert!(result.is_err());
    }

    /// Helper: create a bimanual writer with 3 cameras (left_wrist, right_wrist, env)
    fn make_bimanual_writer(dir: &std::path::Path, episode_index: u32, global_offset: u64, task_index: u32) -> ParquetWriter {
        let path = dir.join(format!("data/chunk-000/episode_{:06}.parquet", episode_index));
        ParquetWriter::new(
            path,
            14,
            14,
            30,
            &["left_wrist".to_string(), "right_wrist".to_string(), "env".to_string()],
            episode_index,
            global_offset,
            task_index,
        )
        .unwrap()
    }

    /// Simulate a bimanual recording: left arm uses indices 0..7, right arm uses 7..14.
    /// Returns (state, action) pair for frame `i`.
    fn bimanual_frame(i: usize) -> (Vec<f64>, Vec<f64>) {
        let state: Vec<f64> = (0..14).map(|j| {
            if j < 7 {
                // Left arm: slowly increasing
                (i as f64 * 0.01) + (j as f64 * 0.1)
            } else {
                // Right arm: mirrored, offset by pi
                (i as f64 * 0.01) + ((j - 7) as f64 * 0.1) + std::f64::consts::PI
            }
        }).collect();
        let action: Vec<f64> = (0..14).map(|j| {
            if j < 7 {
                (i as f64 * 0.02) + (j as f64 * 0.05)
            } else {
                (i as f64 * 0.02) + ((j - 7) as f64 * 0.05) + 1.0
            }
        }).collect();
        (state, action)
    }

    #[test]
    fn test_bimanual_3_camera_schema() {
        // Bimanual setup has 3 cameras — verify all video reference columns exist
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        let (state, action) = bimanual_frame(0);
        writer.push_state(state).unwrap();
        writer.push_action(action).unwrap();

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap();
        let schema = reader.schema();

        // All 3 camera columns should be present
        assert!(schema.field_with_name("observation.images.left_wrist").is_ok());
        assert!(schema.field_with_name("observation.images.right_wrist").is_ok());
        assert!(schema.field_with_name("observation.images.env").is_ok());

        // Each should be a struct{path, timestamp}
        for cam in &["left_wrist", "right_wrist", "env"] {
            let field = schema.field_with_name(&format!("observation.images.{}", cam)).unwrap();
            assert!(
                matches!(field.data_type(), DataType::Struct(_)),
                "Camera {} should be a struct type, got {:?}", cam, field.data_type()
            );
        }
    }

    #[test]
    fn test_bimanual_short_recording_not_zero_bytes() {
        // Reproduces the original bug scenario: 3-5 second bimanual recording
        // at 30fps = 90-150 frames. All data stays in memory (under BATCH_SIZE=2000).
        // After finalize, the parquet must have non-zero size and correct row count.
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        let num_frames = 150; // ~5 seconds at 30fps
        for i in 0..num_frames {
            let (state, action) = bimanual_frame(i);
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        // Before finalize: nothing flushed (150 < BATCH_SIZE=2000)
        assert_eq!(writer.rows_written, 0, "should not have flushed mid-recording");
        assert_eq!(writer.row_count(), num_frames as u64);

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, num_frames as u64);

        // The file must exist and be non-zero — this is what the upload queue checks
        assert!(path.exists());
        let file_size = fs::metadata(&path).unwrap().len();
        assert!(
            file_size > 8,
            "Parquet file should be larger than header-only (got {} bytes)", file_size
        );
    }

    #[test]
    fn test_bimanual_data_roundtrip() {
        // Verify actual values survive the f64→f32 roundtrip with left/right
        // arm data correctly positioned in the 14-element vectors.
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        let num_frames = 5;
        let mut expected_states: Vec<Vec<f64>> = Vec::new();
        let mut expected_actions: Vec<Vec<f64>> = Vec::new();

        for i in 0..num_frames {
            let (state, action) = bimanual_frame(i);
            expected_states.push(state.clone());
            expected_actions.push(action.clone());
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();

        for batch in reader {
            let batch = batch.unwrap();
            assert_eq!(batch.num_rows(), num_frames);

            let state_col = batch.column_by_name("observation.state").unwrap()
                .as_any().downcast_ref::<arrow::array::ListArray>().unwrap();
            let action_col = batch.column_by_name("action").unwrap()
                .as_any().downcast_ref::<arrow::array::ListArray>().unwrap();

            for row in 0..num_frames {
                let state_list = state_col.value(row);
                let state_arr = state_list.as_any().downcast_ref::<Float32Array>().unwrap();
                assert_eq!(state_arr.len(), 14, "Row {} state should have 14 elements", row);

                let action_list = action_col.value(row);
                let action_arr = action_list.as_any().downcast_ref::<Float32Array>().unwrap();
                assert_eq!(action_arr.len(), 14, "Row {} action should have 14 elements", row);

                // Verify values survive f64→f32 roundtrip (within f32 precision)
                for j in 0..14 {
                    let state_err = (state_arr.value(j) as f64 - expected_states[row][j]).abs();
                    assert!(
                        state_err < 1e-4,
                        "Row {} state[{}]: expected {}, got {} (err={})",
                        row, j, expected_states[row][j], state_arr.value(j), state_err
                    );

                    let action_err = (action_arr.value(j) as f64 - expected_actions[row][j]).abs();
                    assert!(
                        action_err < 1e-4,
                        "Row {} action[{}]: expected {}, got {} (err={})",
                        row, j, expected_actions[row][j], action_arr.value(j), action_err
                    );
                }

                // Verify left arm (0..7) and right arm (7..14) are distinct
                // Right arm state has pi offset, so values should differ significantly
                let left_0 = state_arr.value(0) as f64;
                let right_0 = state_arr.value(7) as f64;
                assert!(
                    (right_0 - left_0).abs() > 3.0,
                    "Left and right arm state should differ (left={}, right={})",
                    left_0, right_0
                );
            }
        }
    }

    #[test]
    fn test_bimanual_per_dimension_stats() {
        // Verify stats are computed independently per dimension — left arm and
        // right arm dimensions should have different means/min/max.
        let tmp = tempdir().unwrap();
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        for i in 0..100 {
            let (state, action) = bimanual_frame(i);
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        let stats = writer.finalize().unwrap();
        let state_stats = stats.state_stats.as_object().unwrap();

        let mean = state_stats["mean"].as_array().unwrap();
        assert_eq!(mean.len(), 14);

        // Left arm dim 0 mean vs right arm dim 7 mean — should differ by ~pi
        let left_mean = mean[0].as_f64().unwrap();
        let right_mean = mean[7].as_f64().unwrap();
        let mean_diff = (right_mean - left_mean).abs();
        assert!(
            (mean_diff - std::f64::consts::PI).abs() < 0.1,
            "Right arm mean should differ from left by ~pi (diff={:.4})",
            mean_diff
        );

        // Min/max: left dim 0 range should be [~0.0, ~0.99], right dim 7 should be [~pi, ~pi+0.99]
        let min = state_stats["min"].as_array().unwrap();
        let max = state_stats["max"].as_array().unwrap();
        assert!(min[0].as_f64().unwrap() < 0.01, "Left min should be near 0");
        assert!(min[7].as_f64().unwrap() > 3.0, "Right min should be near pi");
        assert!(max[0].as_f64().unwrap() < max[7].as_f64().unwrap(), "Right max > left max");

        // Std should be similar for corresponding left/right dimensions
        // (same linear ramp, just offset)
        let std_vals = state_stats["std"].as_array().unwrap();
        let left_std = std_vals[0].as_f64().unwrap();
        let right_std = std_vals[7].as_f64().unwrap();
        assert!(
            (left_std - right_std).abs() < 0.01,
            "Left/right std should be similar (left={:.6}, right={:.6})",
            left_std, right_std
        );
    }

    #[test]
    fn test_bimanual_incremental_flush_across_batches() {
        // Long bimanual recording that triggers mid-recording flush.
        // Verifies 14-DOF data survives batch boundaries correctly.
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        let total = BATCH_SIZE + 500;
        for i in 0..total {
            let (state, action) = bimanual_frame(i);
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        // Should have flushed at least one batch mid-recording
        assert!(
            writer.rows_written >= BATCH_SIZE as u64,
            "Should have flushed at least one batch (wrote {})",
            writer.rows_written
        );

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, total as u64);

        // Read back and verify all rows present with correct dimensions
        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();

        let mut total_rows = 0usize;
        let mut all_done: Vec<bool> = Vec::new();
        for batch in reader {
            let batch = batch.unwrap();
            total_rows += batch.num_rows();

            // Verify 14-DOF dimensions in every batch
            let state_col = batch.column_by_name("observation.state").unwrap()
                .as_any().downcast_ref::<arrow::array::ListArray>().unwrap();
            for i in 0..state_col.len() {
                assert_eq!(state_col.value(i).len(), 14);
            }

            let action_col = batch.column_by_name("action").unwrap()
                .as_any().downcast_ref::<arrow::array::ListArray>().unwrap();
            for i in 0..action_col.len() {
                assert_eq!(action_col.value(i).len(), 14);
            }

            let done_col = batch.column_by_name("next.done").unwrap()
                .as_any().downcast_ref::<BooleanArray>().unwrap();
            for i in 0..done_col.len() {
                all_done.push(done_col.value(i));
            }
        }

        assert_eq!(total_rows, total);
        // Only the very last row should be done=true
        assert!(all_done[total - 1], "Last row should be done=true");
        for i in 0..total - 1 {
            assert!(!all_done[i], "Row {} should be done=false", i);
        }
    }

    #[test]
    fn test_bimanual_video_paths_per_camera() {
        // Verify each camera gets the correct video path reference in the parquet.
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000002.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 2, 0, 0);

        for i in 0..3 {
            let (state, action) = bimanual_frame(i);
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();

        for batch in reader {
            let batch = batch.unwrap();

            for (cam, expected_prefix) in [
                ("left_wrist", "videos/chunk-000/observation.images.left_wrist/episode_000002.mp4"),
                ("right_wrist", "videos/chunk-000/observation.images.right_wrist/episode_000002.mp4"),
                ("env", "videos/chunk-000/observation.images.env/episode_000002.mp4"),
            ] {
                let col_name = format!("observation.images.{}", cam);
                let struct_col = batch.column_by_name(&col_name).unwrap()
                    .as_any().downcast_ref::<StructArray>().unwrap();
                let path_col = struct_col.column_by_name("path").unwrap()
                    .as_any().downcast_ref::<arrow::array::StringArray>().unwrap();
                let ts_col = struct_col.column_by_name("timestamp").unwrap()
                    .as_any().downcast_ref::<Float32Array>().unwrap();

                for i in 0..batch.num_rows() {
                    assert_eq!(path_col.value(i), expected_prefix, "Camera {} path mismatch at row {}", cam, i);
                    // Timestamp should be frame_index / fps
                    let expected_ts = i as f32 / 30.0;
                    assert!(
                        (ts_col.value(i) - expected_ts).abs() < 1e-6,
                        "Camera {} timestamp mismatch at row {}: expected {}, got {}",
                        cam, i, expected_ts, ts_col.value(i)
                    );
                }
            }
        }
    }

    #[test]
    fn test_bimanual_finalize_zero_rows() {
        // Edge case: finalize with no state/action pushed.
        // Parquet should be a valid file with 0 rows (header + footer only).
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        let stats = writer.finalize().unwrap();
        assert_eq!(stats.rows_written, 0);

        assert!(path.exists());
        let file_size = fs::metadata(&path).unwrap().len();
        // Valid parquet with 0 rows: has magic bytes + footer but no row groups
        assert!(file_size >= 8, "Empty parquet should have at least magic + footer ({} bytes)", file_size);

        // Should be readable
        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();
        let total: usize = reader.map(|b| b.unwrap().num_rows()).sum();
        assert_eq!(total, 0);
    }

    #[test]
    fn test_bimanual_second_episode_indices() {
        // Verify episode_index, global_index, and task_index are correct
        // for a non-first episode (episode 3, global offset 900, task 2).
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000003.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 3, 900, 2);

        let num_frames = 10;
        for i in 0..num_frames {
            let (state, action) = bimanual_frame(i);
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }

        writer.finalize().unwrap();

        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();

        for batch in reader {
            let batch = batch.unwrap();
            assert_eq!(batch.num_rows(), num_frames);

            let ep_col = batch.column_by_name("episode_index").unwrap()
                .as_any().downcast_ref::<Int64Array>().unwrap();
            let idx_col = batch.column_by_name("index").unwrap()
                .as_any().downcast_ref::<Int64Array>().unwrap();
            let task_col = batch.column_by_name("task_index").unwrap()
                .as_any().downcast_ref::<Int64Array>().unwrap();
            let frame_col = batch.column_by_name("frame_index").unwrap()
                .as_any().downcast_ref::<Int64Array>().unwrap();

            for i in 0..num_frames {
                assert_eq!(ep_col.value(i), 3, "episode_index should be 3");
                assert_eq!(task_col.value(i), 2, "task_index should be 2");
                assert_eq!(frame_col.value(i), i as i64, "frame_index should be {}", i);
                assert_eq!(idx_col.value(i), 900 + i as i64, "global index should be {}", 900 + i);
            }
        }
    }

    #[test]
    fn test_bimanual_buffer_imbalance() {
        // Bimanual: push more states than actions (simulates right arm dropping packets)
        let tmp = tempdir().unwrap();
        let path = tmp.path().join("data/chunk-000/episode_000000.parquet");
        let mut writer = make_bimanual_writer(tmp.path(), 0, 0, 0);

        // 10 paired rows
        for i in 0..10 {
            let (state, action) = bimanual_frame(i);
            writer.push_state(state).unwrap();
            writer.push_action(action).unwrap();
        }
        // 3 orphaned states (no matching actions)
        for i in 10..13 {
            let (state, _) = bimanual_frame(i);
            writer.push_state(state).unwrap();
        }

        let stats = writer.finalize().unwrap();
        // Only 10 paired rows should be written; orphans discarded
        assert_eq!(stats.rows_written, 10);

        let file = File::open(&path).unwrap();
        let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
            .unwrap()
            .build()
            .unwrap();
        let total: usize = reader.map(|b| b.unwrap().num_rows()).sum();
        assert_eq!(total, 10);
    }
}
