package com.alexbank.aiops.stream.topology;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.TopologyTestDriver;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Properties;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Drives the real feature-extraction topology. The property under test: every
 * (service, metric) window reaches aiops.features exactly once, complete, after
 * it closes -- not once per cache flush as a running partial aggregate.
 */
class FeatureExtractionTopologyTest {

    private static final Instant T0 = Instant.parse("2026-11-05T12:00:00Z");

    private final ObjectMapper mapper = new ObjectMapper()
            .registerModule(new JavaTimeModule())
            .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);

    private TopologyTestDriver driver;
    private TestInputTopic<String, String> in;
    private TestOutputTopic<String, String> out;

    @BeforeEach
    void setUp() {
        StreamsBuilder builder = new StreamsBuilder();
        new FeatureExtractionTopology().featureExtractionStream(builder);
        Properties props = new Properties();
        props.put(StreamsConfig.APPLICATION_ID_CONFIG, "feature-extraction-test");
        props.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "dummy:9092");
        // The deployment's flush cadence: before the fix, each flush emitted.
        props.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, "5000");
        driver = new TopologyTestDriver(builder.build(), props, T0);
        in = driver.createInputTopic("aiops.telemetry.metrics",
                new StringSerializer(), new StringSerializer(), T0, java.time.Duration.ZERO);
        out = driver.createOutputTopic("aiops.features",
                new StringDeserializer(), new StringDeserializer());
    }

    @AfterEach
    void tearDown() {
        driver.close();
    }

    private void send(String service, String metric, double value, Instant at) throws Exception {
        String json = mapper.writeValueAsString(Map.of(
                "service", service, "timestamp", at.toString(), "metricName", metric,
                "value", value, "labels", Map.of()));
        in.pipeInput(service, json, at);
    }

    @Test
    void emitsEachWindowOnceAfterItCloses() throws Exception {
        // Two polls 30 s apart inside the first window, several series each, with
        // wall-clock time advanced between them as a real commit cycle would.
        for (int poll = 0; poll < 2; poll++) {
            Instant at = T0.plusSeconds(5 + 30L * poll);
            for (int series = 0; series < 4; series++) {
                send("case-management", "process_cpu_usage", 0.1 * (series + 1), at);
            }
            driver.advanceWallClockTime(java.time.Duration.ofSeconds(30));
        }
        assertTrue(out.isEmpty(), "an open window must not be emitted");

        // The next poll lands in the following window; stream time passes the end
        // of the first, which closes it.
        send("case-management", "process_cpu_usage", 0.9, T0.plusSeconds(65));
        driver.advanceWallClockTime(java.time.Duration.ofSeconds(30));

        List<String> emitted = out.readValuesToList();
        assertEquals(1, emitted.size(), "exactly one record per closed window");
        Map<?, ?> rec = mapper.readValue(emitted.get(0), Map.class);
        assertEquals(8, ((Number) rec.get("sampleCount")).intValue(), "window is complete");
        assertEquals(0.25, ((Number) rec.get("avgValue")).doubleValue(), 1e-9);
        assertEquals("case-management", rec.get("service"));
    }
}
