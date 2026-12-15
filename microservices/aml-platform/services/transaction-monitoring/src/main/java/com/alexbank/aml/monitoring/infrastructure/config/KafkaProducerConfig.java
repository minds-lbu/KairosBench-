package com.alexbank.aml.monitoring.infrastructure.config;

import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.common.serialization.StringSerializer;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.core.DefaultKafkaProducerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.core.ProducerFactory;
import org.springframework.scheduling.annotation.EnableScheduling;

import java.util.HashMap;
import java.util.Map;

/**
 * The OutboxDispatcher sends pre-serialised JSON strings, so we use a
 * String value serialiser. This decouples the wire format from any
 * Java type — what's in the outbox is a JSON document and what goes to
 * Kafka is the same JSON document, byte-for-byte.
 *
 * @EnableScheduling activates the @Scheduled annotation on
 * OutboxDispatcher. Without this annotation, the dispatcher never runs.
 */
@Configuration
@EnableScheduling
class KafkaProducerConfig {

    @Bean
    ProducerFactory<String, String> producerFactory(
            @Value("${spring.kafka.bootstrap-servers}") String bootstrap) {
        Map<String, Object> props = new HashMap<>();
        props.put(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap);
        props.put(ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class);
        props.put(ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, StringSerializer.class);
        props.put(ProducerConfig.ACKS_CONFIG, "all");
        props.put(ProducerConfig.ENABLE_IDEMPOTENCE_CONFIG, true);
        return new DefaultKafkaProducerFactory<>(props);
    }

    /**
     * Observation is enabled explicitly because this template is constructed by
     * hand. Spring Boot's `spring.kafka.template.observation-enabled` property
     * only reaches the auto-configured KafkaTemplate, and this bean replaces it.
     *
     * Without it the producer emits no span and injects no `traceparent` header,
     * so the consumer on the other side starts a new trace. The AML services
     * talk to each other only over Kafka, so with observation off there is no
     * cross-service trace anywhere in the platform and Tempo's service graph
     * shows nothing but `user -> service` edges. That is what it showed on
     * 2026-08-26, which left the paper's cascade reachability analysis with no
     * call graph to restrict against.
     */
    @Bean
    KafkaTemplate<String, String> kafkaTemplate(ProducerFactory<String, String> pf) {
        KafkaTemplate<String, String> template = new KafkaTemplate<>(pf);
        template.setObservationEnabled(true);
        return template;
    }
}
