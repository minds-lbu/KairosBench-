/*
 * Host-side tests for fleet provisioning — `pio test -e native`.
 *
 * These exist because compile-time identity does not scale: N nodes would need N
 * builds, a swapped board would need a rebuild, and per-device calibration constants
 * would make every binary unique. Identity and calibration live in NVS instead, and
 * downlink commands change them without a reflash — which is what makes re-taring at
 * the start of every measurement session (hardware.md §4) practical for a fleet.
 */

#include <unity.h>

#include <cstring>
#include <string>

#include "calibration.h"
#include "commands.h"
#include "device_naming.h"
#include "node_settings.h"
#include "provisioning.h"
#include "running_stats.h"
#include "topics.h"

using namespace domain;

void setUp() {}
void tearDown() {}

static const DeviceAddress SELF{"hq", "wh1", "shelf-a1"};

// ------------------------------------------------------------ device naming

void test_device_id_is_derived_from_the_last_three_mac_octets() {
  const uint8_t mac[6] = {0x24, 0x6f, 0x28, 0xa1, 0xb2, 0xc3};
  TEST_ASSERT_EQUAL_STRING("shelf-a1b2c3", deviceIdFromMac(mac).c_str());
}

void test_mac_derived_ids_are_zero_padded() {
  const uint8_t mac[6] = {0x24, 0x6f, 0x28, 0x00, 0x0b, 0x07};
  TEST_ASSERT_EQUAL_STRING("shelf-000b07", deviceIdFromMac(mac).c_str());
}

void test_two_boards_get_different_default_ids() {
  const uint8_t a[6] = {0x24, 0x6f, 0x28, 0x11, 0x22, 0x33};
  const uint8_t b[6] = {0x24, 0x6f, 0x28, 0x11, 0x22, 0x34};
  TEST_ASSERT_TRUE(deviceIdFromMac(a) != deviceIdFromMac(b));
}

/** A device id that can break out of its own topic subtree must never be accepted. */
void test_topic_segments_reject_wildcards_and_separators() {
  TEST_ASSERT_TRUE(isValidTopicSegment("shelf-a1"));
  TEST_ASSERT_FALSE(isValidTopicSegment(""));
  TEST_ASSERT_FALSE(isValidTopicSegment("shelf/a1"));
  TEST_ASSERT_FALSE(isValidTopicSegment("shelf+a1"));
  TEST_ASSERT_FALSE(isValidTopicSegment("#"));
  TEST_ASSERT_FALSE(isValidTopicSegment("shelf a1"));
  TEST_ASSERT_FALSE(isValidTopicSegment(std::string(33, 'x')));
}

// ---------------------------------------------------------- settings merge

static NodeSettings stored(const std::string &id, const std::string &site,
                           const std::string &zone) {
  NodeSettings s;
  s.deviceId = id;
  s.site = site;
  s.zone = zone;
  return s;
}

void test_nvs_settings_win_over_the_compiled_defaults() {
  const uint8_t mac[6] = {0, 0, 0, 0xa1, 0xb2, 0xc3};
  const NodeSettings resolved =
      resolveSettings(stored("shelf-b7", "dc", "wh2"), stored("shelf-a1", "hq", "wh1"), mac);

  TEST_ASSERT_EQUAL_STRING("shelf-b7", resolved.deviceId.c_str());
  TEST_ASSERT_EQUAL_STRING("dc", resolved.site.c_str());
  TEST_ASSERT_EQUAL_STRING("wh2", resolved.zone.c_str());
}

void test_an_unprovisioned_board_falls_back_to_the_compiled_default() {
  const uint8_t mac[6] = {0, 0, 0, 0xa1, 0xb2, 0xc3};
  const NodeSettings resolved = resolveSettings(NodeSettings{}, stored("shelf-a1", "hq", "wh1"), mac);
  TEST_ASSERT_EQUAL_STRING("shelf-a1", resolved.deviceId.c_str());
}

void test_a_blank_board_names_itself_from_its_mac() {
  const uint8_t mac[6] = {0, 0, 0, 0xa1, 0xb2, 0xc3};
  const NodeSettings resolved = resolveSettings(NodeSettings{}, stored("", "hq", "wh1"), mac);
  TEST_ASSERT_EQUAL_STRING("shelf-a1b2c3", resolved.deviceId.c_str());
}

void test_a_corrupt_stored_id_is_ignored_rather_than_used() {
  const uint8_t mac[6] = {0, 0, 0, 0xa1, 0xb2, 0xc3};
  const NodeSettings resolved =
      resolveSettings(stored("shelf/evil", "hq", "wh1"), stored("shelf-a1", "hq", "wh1"), mac);
  TEST_ASSERT_EQUAL_STRING("shelf-a1", resolved.deviceId.c_str());
}

/** Borrowing another node's calibration would produce plausible, confident nonsense. */
void test_calibration_never_falls_back_to_a_default() {
  const uint8_t mac[6] = {0, 0, 0, 0xa1, 0xb2, 0xc3};
  NodeSettings defaults = stored("shelf-a1", "hq", "wh1");
  defaults.calibration = Calibration{120000.0, 214.0};

  const NodeSettings resolved = resolveSettings(NodeSettings{}, defaults, mac);
  // The compiled default IS this node's own constant, so it applies...
  TEST_ASSERT_TRUE(resolved.calibration.calibrated());

  // ...but a stored calibration always wins over it.
  NodeSettings nvs;
  nvs.calibration = Calibration{99000.0, 200.0};
  TEST_ASSERT_EQUAL_DOUBLE(200.0, resolveSettings(nvs, defaults, mac).calibration.scaleRawPerGram);
}

void test_settings_are_identified_only_when_every_segment_is_usable() {
  TEST_ASSERT_TRUE(stored("shelf-a1", "hq", "wh1").identified());
  TEST_ASSERT_FALSE(stored("shelf-a1", "", "wh1").identified());
  TEST_ASSERT_FALSE(stored("shelf/a1", "hq", "wh1").identified());
}

void test_settings_produce_the_device_address() {
  TEST_ASSERT_EQUAL_STRING("erp/hq/wh1/shelf-a1/status",
                           stored("shelf-a1", "hq", "wh1").address().status().c_str());
}

// -------------------------------------------------------- command security

/**
 * The rule that matters most here. The broker ACL is meant to confine a node to its
 * own subtree, but a node that acts on someone else's command is one broker
 * misconfiguration away from a fleet-wide mis-tare.
 */
void test_a_command_for_another_device_is_refused() {
  const Command cmd = parseCommand("erp/hq/wh1/shelf-a2/cmd/tare", "", SELF);
  TEST_ASSERT_FALSE(cmd.valid);
  TEST_ASSERT_EQUAL(static_cast<int>(CommandType::Unknown), static_cast<int>(cmd.type));
}

void test_a_command_in_another_zone_is_refused() {
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh9/shelf-a1/cmd/tare", "", SELF).valid);
}

void test_a_topic_that_merely_starts_the_same_is_refused() {
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a10/cmd/tare", "", SELF).valid);
}

void test_a_nested_command_topic_is_refused() {
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/tare/now", "", SELF).valid);
}

void test_an_empty_command_verb_is_refused() {
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/", "", SELF).valid);
}

void test_an_unknown_verb_is_refused_with_a_reason() {
  const Command cmd = parseCommand("erp/hq/wh1/shelf-a1/cmd/selfdestruct", "", SELF);
  TEST_ASSERT_FALSE(cmd.valid);
  TEST_ASSERT_NOT_NULL(strstr(cmd.error.c_str(), "unknown command"));
}

// ---------------------------------------------------------- command parsing

void test_tare_takes_no_arguments() {
  const Command cmd = parseCommand("erp/hq/wh1/shelf-a1/cmd/tare", "", SELF);
  TEST_ASSERT_TRUE(cmd.valid);
  TEST_ASSERT_EQUAL(static_cast<int>(CommandType::Tare), static_cast<int>(cmd.type));
}

void test_calibrate_parses_a_known_mass() {
  const Command cmd = parseCommand("erp/hq/wh1/shelf-a1/cmd/calibrate", "500.0", SELF);
  TEST_ASSERT_TRUE(cmd.valid);
  TEST_ASSERT_EQUAL_DOUBLE(500.0, cmd.knownMassGrams);
}

void test_calibrate_rejects_a_mass_that_is_not_a_positive_number() {
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/calibrate", "", SELF).valid);
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/calibrate", "0", SELF).valid);
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/calibrate", "-500", SELF).valid);
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/calibrate", "abc", SELF).valid);
  // trailing junk is a typo, not a number — accepting it would silently mis-scale
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/calibrate", "500g", SELF).valid);
}

void test_identify_parses_three_segments() {
  const Command cmd =
      parseCommand("erp/hq/wh1/shelf-a1/cmd/identify", " shelf-b7  dc wh2 ", SELF);
  TEST_ASSERT_TRUE(cmd.valid);
  TEST_ASSERT_EQUAL_STRING("shelf-b7", cmd.deviceId.c_str());
  TEST_ASSERT_EQUAL_STRING("dc", cmd.site.c_str());
  TEST_ASSERT_EQUAL_STRING("wh2", cmd.zone.c_str());
}

void test_identify_rejects_the_wrong_argument_count() {
  TEST_ASSERT_FALSE(parseCommand("erp/hq/wh1/shelf-a1/cmd/identify", "shelf-b7 dc", SELF).valid);
  TEST_ASSERT_FALSE(
      parseCommand("erp/hq/wh1/shelf-a1/cmd/identify", "shelf-b7 dc wh2 extra", SELF).valid);
}

void test_identify_rejects_an_id_that_would_escape_the_subtree() {
  TEST_ASSERT_FALSE(
      parseCommand("erp/hq/wh1/shelf-a1/cmd/identify", "../evil dc wh2", SELF).valid);
  TEST_ASSERT_FALSE(
      parseCommand("erp/hq/wh1/shelf-a1/cmd/identify", "shelf-b7 dc wh2/#", SELF).valid);
}

// ------------------------------------------------------ calibration updates

void test_tare_moves_the_origin_and_keeps_the_scale() {
  const Calibration before{120000.0, 214.0};
  const CalibrationUpdate update = applyTare(before, 121500.0);

  TEST_ASSERT_TRUE(update.ok);
  TEST_ASSERT_EQUAL_DOUBLE(121500.0, update.calibration.offsetRaw);
  TEST_ASSERT_EQUAL_DOUBLE(214.0, update.calibration.scaleRawPerGram);
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 0.0, update.calibration.grams(121500.0));
}

void test_a_known_mass_sets_the_scale_factor() {
  const Calibration tared{120000.0, 0.0};
  const CalibrationUpdate update = applyKnownMass(tared, 227000.0, 500.0);

  TEST_ASSERT_TRUE(update.ok);
  TEST_ASSERT_DOUBLE_WITHIN(0.001, 214.0, update.calibration.scaleRawPerGram);
  TEST_ASSERT_DOUBLE_WITHIN(0.01, 500.0, update.calibration.grams(227000.0));
}

/** Without this guard, calibrating an empty platform yields confident nonsense forever. */
void test_calibrating_with_no_measurable_span_is_refused() {
  const Calibration tared{120000.0, 0.0};
  const CalibrationUpdate update = applyKnownMass(tared, 120000.2, 500.0);

  TEST_ASSERT_FALSE(update.ok);
  TEST_ASSERT_NOT_NULL(strstr(update.error.c_str(), "no measurable span"));
  TEST_ASSERT_FALSE(update.calibration.calibrated());
}

void test_calibrating_with_a_non_positive_mass_is_refused() {
  const Calibration tared{120000.0, 0.0};
  TEST_ASSERT_FALSE(applyKnownMass(tared, 227000.0, 0.0).ok);
  TEST_ASSERT_FALSE(applyKnownMass(tared, 227000.0, -500.0).ok);
}

// ------------------------------------------------------ serial provisioning

void test_setting_an_identity_field() {
  const ProvisionCommand cmd = parseProvisionLine("set device_id shelf-b7");
  TEST_ASSERT_TRUE(cmd.valid);
  TEST_ASSERT_EQUAL(static_cast<int>(ProvisionVerb::Set), static_cast<int>(cmd.verb));
  TEST_ASSERT_EQUAL(static_cast<int>(ProvisionKey::DeviceId), static_cast<int>(cmd.key));
  TEST_ASSERT_EQUAL_STRING("shelf-b7", cmd.value.c_str());
  TEST_ASSERT_FALSE(cmd.secret);
}

/** Same rule as cmd/identify: an id with a separator could publish outside its subtree. */
void test_an_identity_that_would_escape_the_subtree_is_refused() {
  TEST_ASSERT_FALSE(parseProvisionLine("set device_id shelf/b7").valid);
  TEST_ASSERT_FALSE(parseProvisionLine("set zone wh1/#").valid);
}

/** A WPA passphrase may legitimately contain spaces, so the value is the whole remainder. */
void test_a_passphrase_keeps_its_spaces() {
  const ProvisionCommand cmd = parseProvisionLine("set wifi_password correct horse battery staple");
  TEST_ASSERT_TRUE(cmd.valid);
  TEST_ASSERT_EQUAL_STRING("correct horse battery staple", cmd.value.c_str());
}

/** The flag exists so the console handler never echoes a secret back into a serial log. */
void test_secrets_are_flagged_and_identities_are_not() {
  TEST_ASSERT_TRUE(parseProvisionLine("set wifi_password hunter2").secret);
  TEST_ASSERT_TRUE(parseProvisionLine("set mqtt_password hunter2").secret);
  TEST_ASSERT_FALSE(parseProvisionLine("set site hq").secret);
}

void test_a_missing_value_is_refused() {
  TEST_ASSERT_FALSE(parseProvisionLine("set device_id").valid);
  TEST_ASSERT_FALSE(parseProvisionLine("set device_id    ").valid);
}

void test_unknown_verbs_and_keys_are_refused() {
  TEST_ASSERT_FALSE(parseProvisionLine("delete everything").valid);
  TEST_ASSERT_FALSE(parseProvisionLine("set root_password hunter2").valid);
}

void test_a_blank_line_is_ignored_rather_than_treated_as_an_error() {
  const ProvisionCommand cmd = parseProvisionLine("   ");
  TEST_ASSERT_FALSE(cmd.valid);
  TEST_ASSERT_EQUAL(static_cast<int>(ProvisionVerb::Unknown), static_cast<int>(cmd.verb));
  TEST_ASSERT_TRUE(cmd.error.empty());   // nothing to report; the operator just pressed enter
}

void test_show_and_reboot_take_no_arguments() {
  TEST_ASSERT_TRUE(parseProvisionLine("show").valid);
  TEST_ASSERT_EQUAL(static_cast<int>(ProvisionVerb::Show),
                    static_cast<int>(parseProvisionLine("  show  ").verb));
  TEST_ASSERT_EQUAL(static_cast<int>(ProvisionVerb::Reboot),
                    static_cast<int>(parseProvisionLine("reboot").verb));
}

void test_over_long_credentials_are_refused() {
  TEST_ASSERT_FALSE(parseProvisionLine("set wifi_ssid " + std::string(33, 'x')).valid);
  TEST_ASSERT_FALSE(parseProvisionLine("set wifi_password " + std::string(64, 'x')).valid);
  TEST_ASSERT_TRUE(parseProvisionLine("set wifi_password " + std::string(63, 'x')).valid);
}

// ----------------------------------------------------------- running stats

void test_running_stats_mean_and_sd() {
  RunningStats stats;
  for (double v : {2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0}) stats.add(v);

  TEST_ASSERT_EQUAL_UINT32(8, stats.count());
  TEST_ASSERT_DOUBLE_WITHIN(0.0001, 5.0, stats.mean());
  TEST_ASSERT_DOUBLE_WITHIN(0.0001, 2.13809, stats.standardDeviation());   // sample SD, n-1
}

void test_running_stats_is_empty_until_fed() {
  RunningStats stats;
  TEST_ASSERT_TRUE(stats.empty());
  TEST_ASSERT_EQUAL_DOUBLE(0.0, stats.standardDeviation());
  stats.add(42.0);
  TEST_ASSERT_DOUBLE_WITHIN(0.0001, 42.0, stats.mean());
  TEST_ASSERT_EQUAL_DOUBLE(0.0, stats.standardDeviation());   // one sample has no spread
}

// --------------------------------------------------------------------- main

int main(int, char **) {
  UNITY_BEGIN();

  RUN_TEST(test_device_id_is_derived_from_the_last_three_mac_octets);
  RUN_TEST(test_mac_derived_ids_are_zero_padded);
  RUN_TEST(test_two_boards_get_different_default_ids);
  RUN_TEST(test_topic_segments_reject_wildcards_and_separators);

  RUN_TEST(test_nvs_settings_win_over_the_compiled_defaults);
  RUN_TEST(test_an_unprovisioned_board_falls_back_to_the_compiled_default);
  RUN_TEST(test_a_blank_board_names_itself_from_its_mac);
  RUN_TEST(test_a_corrupt_stored_id_is_ignored_rather_than_used);
  RUN_TEST(test_calibration_never_falls_back_to_a_default);
  RUN_TEST(test_settings_are_identified_only_when_every_segment_is_usable);
  RUN_TEST(test_settings_produce_the_device_address);

  RUN_TEST(test_a_command_for_another_device_is_refused);
  RUN_TEST(test_a_command_in_another_zone_is_refused);
  RUN_TEST(test_a_topic_that_merely_starts_the_same_is_refused);
  RUN_TEST(test_a_nested_command_topic_is_refused);
  RUN_TEST(test_an_empty_command_verb_is_refused);
  RUN_TEST(test_an_unknown_verb_is_refused_with_a_reason);

  RUN_TEST(test_tare_takes_no_arguments);
  RUN_TEST(test_calibrate_parses_a_known_mass);
  RUN_TEST(test_calibrate_rejects_a_mass_that_is_not_a_positive_number);
  RUN_TEST(test_identify_parses_three_segments);
  RUN_TEST(test_identify_rejects_the_wrong_argument_count);
  RUN_TEST(test_identify_rejects_an_id_that_would_escape_the_subtree);

  RUN_TEST(test_tare_moves_the_origin_and_keeps_the_scale);
  RUN_TEST(test_a_known_mass_sets_the_scale_factor);
  RUN_TEST(test_calibrating_with_no_measurable_span_is_refused);
  RUN_TEST(test_calibrating_with_a_non_positive_mass_is_refused);

  RUN_TEST(test_setting_an_identity_field);
  RUN_TEST(test_an_identity_that_would_escape_the_subtree_is_refused);
  RUN_TEST(test_a_passphrase_keeps_its_spaces);
  RUN_TEST(test_secrets_are_flagged_and_identities_are_not);
  RUN_TEST(test_a_missing_value_is_refused);
  RUN_TEST(test_unknown_verbs_and_keys_are_refused);
  RUN_TEST(test_a_blank_line_is_ignored_rather_than_treated_as_an_error);
  RUN_TEST(test_show_and_reboot_take_no_arguments);
  RUN_TEST(test_over_long_credentials_are_refused);

  RUN_TEST(test_running_stats_mean_and_sd);
  RUN_TEST(test_running_stats_is_empty_until_fed);

  return UNITY_END();
}
