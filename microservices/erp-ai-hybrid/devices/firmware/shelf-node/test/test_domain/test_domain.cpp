/*
 * Host-side unit tests for lib/domain — `pio test -e native`, no board attached.
 *
 * These cover the parts of the firmware that can be silently wrong: calibration
 * arithmetic, the frozen wire contract, replay ordering, and backoff jitter. A
 * mistake in any of them produces plausible numbers rather than a crash, which is
 * exactly the failure mode a physical rig cannot be trusted to reveal.
 */

#include <unity.h>

#include <cstring>
#include <string>
#include <vector>

#include "backoff.h"
#include "calibration.h"
#include "envelope.h"
#include "iso8601.h"
#include "median_filter.h"
#include "publish_policy.h"
#include "quality.h"
#include "sample_buffer.h"
#include "sequence_counter.h"
#include "startup_phase.h"
#include "topics.h"
#include "trace_context.h"

using namespace domain;

void setUp() {}
void tearDown() {}

// ------------------------------------------------------------- calibration

static Calibration calibrated() {
  Calibration c;
  c.offsetRaw = 120000.0;
  c.scaleRawPerGram = 214.0;  // ~214 counts per gram
  return c;
}

void test_calibration_converts_raw_counts_to_grams() {
  Calibration c = calibrated();
  // 120000 + 214*500 = 227000 raw should read back as 500 g
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 500.0, c.grams(227000.0));
}

void test_calibration_reads_zero_at_the_tare_point() {
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 0.0, calibrated().grams(120000.0));
}

void test_calibration_handles_negative_span() {
  // stock removed below the tare point must read negative, not underflow
  TEST_ASSERT_DOUBLE_WITHIN(0.001, -100.0, calibrated().grams(120000.0 - 21400.0));
}

void test_an_uncalibrated_node_reports_uncalibrated_rather_than_lying() {
  Calibration c;  // no scale factor
  TEST_ASSERT_FALSE(c.calibrated());
  TEST_ASSERT_EQUAL(static_cast<int>(Quality::Uncalibrated),
                    static_cast<int>(c.qualityOr(Quality::Ok)));
  TEST_ASSERT_EQUAL(static_cast<int>(Quality::Ok),
                    static_cast<int>(calibrated().qualityOr(Quality::Ok)));
}

// ------------------------------------------------------------ median filter

void test_median_of_odd_window_is_the_middle_sample() {
  MedianFilter<5> f;
  for (int32_t v : {10, 90, 20, 30, 25}) f.push(v);
  TEST_ASSERT_TRUE(f.full());
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 25.0, f.median());
}

void test_median_of_even_window_averages_the_middle_pair() {
  MedianFilter<4> f;
  for (int32_t v : {10, 20, 30, 40}) f.push(v);
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 25.0, f.median());
}

/** The reason the filter is a median and not a mean. */
void test_median_rejects_a_single_corrupted_sample() {
  MedianFilter<5> f;
  for (int32_t v : {1000, 1002, 8388607, 1001, 999}) f.push(v);  // one full-scale garbage read
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 1001.0, f.median());
}

void test_median_window_slides_and_forgets_old_samples() {
  MedianFilter<3> f;
  for (int32_t v : {1, 2, 3, 100, 100, 100}) f.push(v);
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 100.0, f.median());
}

void test_median_is_available_before_the_window_fills() {
  MedianFilter<5> f;
  f.push(10);
  f.push(20);
  TEST_ASSERT_FALSE(f.full());
  TEST_ASSERT_EQUAL_UINT32(2, f.size());
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 15.0, f.median());
}

// ----------------------------------------------------------------- iso8601

void test_iso8601_matches_the_protocol_example() {
  // 2026-08-01T09:14:22.481Z — the example in device-protocol.md §1
  TEST_ASSERT_EQUAL_STRING("2026-08-01T09:14:22.481Z",
                           formatIso8601Millis(1785575662481ULL).c_str());
}

void test_iso8601_at_the_epoch() {
  TEST_ASSERT_EQUAL_STRING("1970-01-01T00:00:00.000Z", formatIso8601Millis(0).c_str());
}

void test_iso8601_pads_every_field() {
  // 2026-01-02T03:04:05.006Z — day 20455 since the epoch, 03:04:05 into it
  TEST_ASSERT_EQUAL_STRING("2026-01-02T03:04:05.006Z",
                           formatIso8601Millis(1767323045006ULL).c_str());
}

void test_iso8601_handles_a_leap_day() {
  // 2028-02-29T12:00:00.000Z
  TEST_ASSERT_EQUAL_STRING("2028-02-29T12:00:00.000Z",
                           formatIso8601Millis(1835438400000ULL).c_str());
}

// ----------------------------------------------------------- trace context

void test_traceparent_is_w3c_shaped() {
  TraceIds ids;
  for (int i = 0; i < 16; i++) ids.traceId[i] = static_cast<uint8_t>(i + 1);
  for (int i = 0; i < 8; i++) ids.spanId[i] = static_cast<uint8_t>(0xa0 + i);

  TEST_ASSERT_EQUAL_STRING(
      "00-0102030405060708090a0b0c0d0e0f10-a0a1a2a3a4a5a6a7-01",
      formatTraceparent(ids).c_str());
}

void test_an_all_zero_trace_id_is_invalid() {
  TraceIds zero;
  TEST_ASSERT_FALSE(isValid(zero));

  TraceIds traceOnly;
  traceOnly.traceId[3] = 0x7f;
  TEST_ASSERT_FALSE(isValid(traceOnly));  // span still zero

  traceOnly.spanId[1] = 0x01;
  TEST_ASSERT_TRUE(isValid(traceOnly));
}

// ---------------------------------------------------------------- envelope

static EnvelopeHeader header() {
  EnvelopeHeader h;
  h.deviceId = "shelf-a1";
  h.fwVersion = "0.3.1";
  h.site = "hq";
  h.zone = "wh1";
  h.seq = 10432;
  h.sentAtMillis = 1785575662481ULL;
  h.traceparent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01";
  return h;
}

/** The frozen contract. device-sim must produce the identical shape. */
void test_envelope_matches_the_protocol_v1_golden_shape() {
  Reading weight;
  weight.stream = "weight";
  weight.unit = "g";
  weight.value = 812.4;
  weight.decimals = 1;
  weight.quality = Quality::Ok;
  weight.samples = 9;

  const std::string expected =
      "{\"schema_version\":1,"
      "\"device_id\":\"shelf-a1\","
      "\"fw_version\":\"0.3.1\","
      "\"site\":\"hq\","
      "\"zone\":\"wh1\","
      "\"seq\":10432,"
      "\"sent_at\":\"2026-08-01T09:14:22.481Z\","
      "\"traceparent\":\"00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01\","
      "\"readings\":[{\"stream\":\"weight\",\"value\":812.4,\"unit\":\"g\","
      "\"quality\":\"ok\",\"samples\":9}]}";

  TEST_ASSERT_EQUAL_STRING(expected.c_str(), buildEnvelope(header(), {weight}).c_str());
}

void test_envelope_carries_a_non_numeric_rfid_reading_as_a_string() {
  Reading tag;
  tag.stream = "rfid_out";
  tag.unit = "epc";
  tag.numeric = false;
  tag.text = "E2004A1B";
  tag.quality = Quality::Ok;

  const std::string json = buildEnvelope(header(), {tag});
  TEST_ASSERT_NOT_NULL(strstr(json.c_str(), "\"value\":\"E2004A1B\""));
  TEST_ASSERT_NULL(strstr(json.c_str(), "\"samples\""));  // omitted when zero
}

void test_envelope_batches_multiple_readings() {
  Reading weight;
  weight.stream = "weight";
  weight.unit = "g";
  weight.value = 100.0;
  weight.samples = 5;

  Reading temp;
  temp.stream = "temp_c";
  temp.unit = "C";
  temp.value = 6.2;

  const std::string json = buildEnvelope(header(), {weight, temp});
  TEST_ASSERT_NOT_NULL(strstr(json.c_str(), "\"stream\":\"weight\""));
  TEST_ASSERT_NOT_NULL(strstr(json.c_str(), "\"stream\":\"temp_c\""));
}

void test_envelope_reports_uncalibrated_quality() {
  Reading weight;
  weight.stream = "weight";
  weight.unit = "g";
  weight.quality = Quality::Uncalibrated;

  TEST_ASSERT_NOT_NULL(
      strstr(buildEnvelope(header(), {weight}).c_str(), "\"quality\":\"uncalibrated\""));
}

void test_envelope_escapes_characters_that_would_break_the_json() {
  EnvelopeHeader h = header();
  h.deviceId = "shelf\"a1\\";
  TEST_ASSERT_NOT_NULL(
      strstr(buildEnvelope(h, {}).c_str(), "\"device_id\":\"shelf\\\"a1\\\\\""));
}

void test_status_payload_says_online_or_offline() {
  TEST_ASSERT_NOT_NULL(
      strstr(buildStatus(header(), true, "connected").c_str(), "\"status\":\"online\""));
  TEST_ASSERT_NOT_NULL(
      strstr(buildStatus(header(), false, "lwt").c_str(), "\"status\":\"offline\""));
}

// ------------------------------------------------------------------ topics

void test_topics_follow_the_device_subtree() {
  DeviceAddress addr{"hq", "wh1", "shelf-a1"};
  TEST_ASSERT_EQUAL_STRING("erp/hq/wh1/shelf-a1/weight", addr.stream("weight").c_str());
  TEST_ASSERT_EQUAL_STRING("erp/hq/wh1/shelf-a1/status", addr.status().c_str());
  TEST_ASSERT_EQUAL_STRING("erp/hq/wh1/shelf-a1/cmd/tare", addr.command("tare").c_str());
}

// ----------------------------------------------------------------- backoff

void test_backoff_grows_exponentially_and_caps() {
  Backoff b(1000, 30000);
  // zero randomness isolates the deterministic half of each window
  TEST_ASSERT_EQUAL_UINT32(500, b.nextDelayMs(0));    // window 1000
  TEST_ASSERT_EQUAL_UINT32(1000, b.nextDelayMs(0));   // window 2000
  TEST_ASSERT_EQUAL_UINT32(2000, b.nextDelayMs(0));   // window 4000
  for (int i = 0; i < 12; i++) b.nextDelayMs(0);
  TEST_ASSERT_EQUAL_UINT32(15000, b.nextDelayMs(0));  // capped at 30000
}

/** Jitter is what stops a fleet reconnecting in lockstep. */
void test_backoff_jitter_stays_inside_the_window_and_never_hits_zero() {
  Backoff b(1000, 30000);
  const uint32_t delay = b.nextDelayMs(0xFFFFFFFFu);
  TEST_ASSERT_TRUE(delay >= 500);   // the fixed half: never a hot loop
  TEST_ASSERT_TRUE(delay <= 1000);  // never beyond the window
}

void test_backoff_resets_on_a_successful_connect() {
  Backoff b(1000, 30000);
  b.nextDelayMs(0);
  b.nextDelayMs(0);
  b.reset();
  TEST_ASSERT_EQUAL_UINT32(0, b.attempt());
  TEST_ASSERT_EQUAL_UINT32(500, b.nextDelayMs(0));
}

// ----------------------------------------------------------- sample buffer

static BufferedSample sampleWithSeq(uint32_t seq) {
  BufferedSample s;
  s.seq = seq;
  s.grams = static_cast<double>(seq);
  return s;
}

void test_buffer_replays_oldest_first_preserving_seq() {
  SampleBuffer<8> buf;
  for (uint32_t seq = 1; seq <= 3; seq++) buf.push(sampleWithSeq(seq));

  BufferedSample out;
  for (uint32_t expected = 1; expected <= 3; expected++) {
    TEST_ASSERT_TRUE(buf.pop(out));
    TEST_ASSERT_EQUAL_UINT32(expected, out.seq);
  }
  TEST_ASSERT_TRUE(buf.empty());
  TEST_ASSERT_FALSE(buf.pop(out));
}

/** Overflow drops the OLDEST — the newest still describes the shelf. */
void test_buffer_drops_the_oldest_when_full_and_counts_it() {
  SampleBuffer<3> buf;
  for (uint32_t seq = 1; seq <= 5; seq++) buf.push(sampleWithSeq(seq));

  TEST_ASSERT_TRUE(buf.full());
  TEST_ASSERT_EQUAL_UINT32(2, buf.dropped());

  BufferedSample out;
  buf.pop(out);
  TEST_ASSERT_EQUAL_UINT32(3, out.seq);  // 1 and 2 evicted
}

void test_buffer_meets_the_store_and_forward_capacity_contract() {
  // device-protocol.md §5 item 1 requires at least 500
  SampleBuffer<512> buf;
  TEST_ASSERT_TRUE(buf.capacity() >= 500);
  for (uint32_t seq = 1; seq <= 512; seq++) buf.push(sampleWithSeq(seq));
  TEST_ASSERT_TRUE(buf.full());
  TEST_ASSERT_EQUAL_UINT32(0, buf.dropped());
}

void test_buffer_peek_does_not_consume() {
  SampleBuffer<4> buf;
  buf.push(sampleWithSeq(7));
  BufferedSample out;
  TEST_ASSERT_TRUE(buf.peek(out));
  TEST_ASSERT_EQUAL_UINT32(7, out.seq);
  TEST_ASSERT_EQUAL_UINT32(1, buf.size());
}

// ---------------------------------------------------------- publish policy

void test_the_first_reading_always_publishes() {
  PublishPolicy policy(15.0, 30000);
  TEST_ASSERT_TRUE(policy.shouldPublish(500.0, 0));
}

void test_a_move_beyond_the_deadband_publishes() {
  PublishPolicy policy(15.0, 30000);
  policy.recordPublished(500.0, 0);
  TEST_ASSERT_FALSE(policy.shouldPublish(510.0, 1000));  // inside the deadband
  TEST_ASSERT_TRUE(policy.shouldPublish(516.0, 1000));
  TEST_ASSERT_TRUE(policy.shouldPublish(484.0, 1000));   // symmetric
}

void test_the_heartbeat_publishes_a_still_shelf() {
  PublishPolicy policy(15.0, 30000);
  policy.recordPublished(500.0, 0);
  TEST_ASSERT_FALSE(policy.shouldPublish(500.0, 29999));
  TEST_ASSERT_TRUE(policy.shouldPublish(500.0, 30000));
}

// ----------------------------------------------------------- startup phase

/**
 * Pinned because the domain is compiled twice — host toolchain for these tests,
 * Xtensa/RISC-V for the board. A standard-library hash could differ between them and
 * the test would pass while the device chose different offsets.
 */
void test_the_stable_hash_is_pinned_across_toolchains() {
  TEST_ASSERT_EQUAL_UINT32(1269239136u, stableHash32("shelf-a1"));
}

void test_phase_offsets_are_pinned() {
  TEST_ASSERT_EQUAL_UINT32(15250u, phaseOffsetMs("shelf-a1", 30000, phase::HEARTBEAT));
  TEST_ASSERT_EQUAL_UINT32(537u, phaseOffsetMs("shelf-a1", 5000, phase::CONNECT));
}

void test_a_device_gets_the_same_slot_on_every_boot() {
  TEST_ASSERT_EQUAL_UINT32(phaseOffsetMs("shelf-a1", 30000, phase::HEARTBEAT),
                           phaseOffsetMs("shelf-a1", 30000, phase::HEARTBEAT));
}

void test_offsets_stay_inside_the_window() {
  for (int i = 0; i < 50; i++) {
    const std::string id = "shelf-" + std::to_string(i);
    TEST_ASSERT_TRUE(phaseOffsetMs(id, 30000, phase::HEARTBEAT) < 30000u);
  }
  TEST_ASSERT_EQUAL_UINT32(0u, phaseOffsetMs("shelf-a1", 0, phase::HEARTBEAT));
}

/** Connect and heartbeat must not land together, or the stagger buys nothing. */
void test_the_two_salts_are_independent() {
  TEST_ASSERT_TRUE(phaseOffsetMs("shelf-a1", 30000, phase::CONNECT) !=
                   phaseOffsetMs("shelf-a1", 30000, phase::HEARTBEAT));
}

void test_a_fleet_spreads_across_the_interval() {
  bool bucket[10] = {false};
  for (int i = 0; i < 50; i++) {
    char id[16];
    std::snprintf(id, sizeof(id), "shelf-%02d", i);
    bucket[phaseOffsetMs(id, 30000, phase::HEARTBEAT) / 3000] = true;
  }
  int used = 0;
  for (bool b : bucket) used += b ? 1 : 0;
  TEST_ASSERT_TRUE(used >= 6);   // a rack of 50 must not collapse into a couple of slots
}

// ------------------------------------------------- publish policy staggering

void test_the_first_publish_is_never_delayed_by_the_phase() {
  PublishPolicy policy(15.0, 30000, 10000);
  TEST_ASSERT_TRUE(policy.shouldPublish(500.0, 0));   // announce promptly regardless
}

void test_the_phase_pulls_the_first_heartbeat_earlier() {
  PublishPolicy policy(15.0, 30000, 10000);
  policy.recordPublished(500.0, 1000);               // anchor moves back by the phase
  TEST_ASSERT_FALSE(policy.shouldPublish(500.0, 20999));
  TEST_ASSERT_TRUE(policy.shouldPublish(500.0, 21000));
}

void test_the_phase_applies_only_once() {
  PublishPolicy policy(15.0, 30000, 10000);
  policy.recordPublished(500.0, 1000);
  policy.recordPublished(500.0, 21000);              // subsequent beats are unshifted
  TEST_ASSERT_FALSE(policy.shouldPublish(500.0, 50999));
  TEST_ASSERT_TRUE(policy.shouldPublish(500.0, 51000));
}

void test_zero_phase_behaves_as_before() {
  PublishPolicy policy(15.0, 30000, 0);
  policy.recordPublished(500.0, 0);
  TEST_ASSERT_FALSE(policy.shouldPublish(500.0, 29999));
  TEST_ASSERT_TRUE(policy.shouldPublish(500.0, 30000));
}

// -------------------------------------------------------- sequence counter

void test_sequence_is_strictly_monotonic() {
  SequenceCounter seq(32);
  seq.restore(0);
  TEST_ASSERT_EQUAL_UINT32(1, seq.next());
  TEST_ASSERT_EQUAL_UINT32(2, seq.next());
  TEST_ASSERT_EQUAL_UINT32(3, seq.next());
}

void test_sequence_reserves_a_block_rather_than_writing_every_number() {
  SequenceCounter seq(32);
  seq.restore(100);

  seq.next();  // 101 — caught up with the mark, so NVS must move
  TEST_ASSERT_TRUE(seq.needsPersist());
  const uint32_t mark = seq.highWaterToPersist();
  TEST_ASSERT_EQUAL_UINT32(133, mark);
  seq.markPersisted(mark);

  for (int i = 0; i < 20; i++) seq.next();
  TEST_ASSERT_FALSE(seq.needsPersist());  // still inside the reserved block
}

/** The property that matters: a crash must never let a number be reused. */
void test_after_an_unclean_reboot_the_next_seq_beats_every_number_handed_out() {
  SequenceCounter before(32);
  before.restore(100);
  before.next();
  const uint32_t persisted = before.highWaterToPersist();
  before.markPersisted(persisted);

  uint32_t lastHandedOut = 0;
  for (int i = 0; i < 10; i++) lastHandedOut = before.next();  // ...then power is cut

  SequenceCounter after(32);
  after.restore(persisted);  // all NVS knows about
  TEST_ASSERT_TRUE(after.next() > lastHandedOut);
}

// -------------------------------------------------------------------- main

int main(int, char **) {
  UNITY_BEGIN();

  RUN_TEST(test_calibration_converts_raw_counts_to_grams);
  RUN_TEST(test_calibration_reads_zero_at_the_tare_point);
  RUN_TEST(test_calibration_handles_negative_span);
  RUN_TEST(test_an_uncalibrated_node_reports_uncalibrated_rather_than_lying);

  RUN_TEST(test_median_of_odd_window_is_the_middle_sample);
  RUN_TEST(test_median_of_even_window_averages_the_middle_pair);
  RUN_TEST(test_median_rejects_a_single_corrupted_sample);
  RUN_TEST(test_median_window_slides_and_forgets_old_samples);
  RUN_TEST(test_median_is_available_before_the_window_fills);

  RUN_TEST(test_iso8601_matches_the_protocol_example);
  RUN_TEST(test_iso8601_at_the_epoch);
  RUN_TEST(test_iso8601_pads_every_field);
  RUN_TEST(test_iso8601_handles_a_leap_day);

  RUN_TEST(test_traceparent_is_w3c_shaped);
  RUN_TEST(test_an_all_zero_trace_id_is_invalid);

  RUN_TEST(test_envelope_matches_the_protocol_v1_golden_shape);
  RUN_TEST(test_envelope_carries_a_non_numeric_rfid_reading_as_a_string);
  RUN_TEST(test_envelope_batches_multiple_readings);
  RUN_TEST(test_envelope_reports_uncalibrated_quality);
  RUN_TEST(test_envelope_escapes_characters_that_would_break_the_json);
  RUN_TEST(test_status_payload_says_online_or_offline);

  RUN_TEST(test_topics_follow_the_device_subtree);

  RUN_TEST(test_backoff_grows_exponentially_and_caps);
  RUN_TEST(test_backoff_jitter_stays_inside_the_window_and_never_hits_zero);
  RUN_TEST(test_backoff_resets_on_a_successful_connect);

  RUN_TEST(test_buffer_replays_oldest_first_preserving_seq);
  RUN_TEST(test_buffer_drops_the_oldest_when_full_and_counts_it);
  RUN_TEST(test_buffer_meets_the_store_and_forward_capacity_contract);
  RUN_TEST(test_buffer_peek_does_not_consume);

  RUN_TEST(test_the_first_reading_always_publishes);
  RUN_TEST(test_a_move_beyond_the_deadband_publishes);
  RUN_TEST(test_the_heartbeat_publishes_a_still_shelf);

  RUN_TEST(test_the_stable_hash_is_pinned_across_toolchains);
  RUN_TEST(test_phase_offsets_are_pinned);
  RUN_TEST(test_a_device_gets_the_same_slot_on_every_boot);
  RUN_TEST(test_offsets_stay_inside_the_window);
  RUN_TEST(test_the_two_salts_are_independent);
  RUN_TEST(test_a_fleet_spreads_across_the_interval);

  RUN_TEST(test_the_first_publish_is_never_delayed_by_the_phase);
  RUN_TEST(test_the_phase_pulls_the_first_heartbeat_earlier);
  RUN_TEST(test_the_phase_applies_only_once);
  RUN_TEST(test_zero_phase_behaves_as_before);

  RUN_TEST(test_sequence_is_strictly_monotonic);
  RUN_TEST(test_sequence_reserves_a_block_rather_than_writing_every_number);
  RUN_TEST(test_after_an_unclean_reboot_the_next_seq_beats_every_number_handed_out);

  return UNITY_END();
}
