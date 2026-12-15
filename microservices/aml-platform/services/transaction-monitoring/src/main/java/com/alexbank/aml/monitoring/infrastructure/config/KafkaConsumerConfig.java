package com.alexbank.aml.monitoring.infrastructure.config;

import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.config.ConcurrentKafkaListenerContainerFactory;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.DefaultKafkaConsumerFactory;
import org.springframework.kafka.listener.ContainerProperties;
import org.springframework.kafka.support.serializer.JsonDeserializer;

import java.util.HashMap;
import java.util.Map;

/**
 * Consumer side of Transaction Monitoring.
 *
 * NOTE ON COUPLING: this service now consumes from Case Management, having
 * previously only produced to it. That is a deliberate new dependency, and it
 * is worth being explicit about why it is acceptable.
 *
 * The obligation ledger needs to know when a Case was opened, and only Case
 * Management knows that. The alternative — Case Management tracking the
 * deadline — cannot work, because the failure being detected includes "the
 * alert never reached Case Management at all", which Case Management is by
 * definition unable to observe.
 *
 * The coupling stays loose: we consume the public event, not a shared type,
 * and we tolerate the event never arriving (that IS the signal). Nothing in
 * the evaluate path blocks on it.
 */
@Configuration
class KafkaConsumerConfig {

    @Bean
    ConsumerFactory<String, Map<String, Object>> caseEventConsumerFactory(
            @Value("${spring.kafka.bootstrap-servers}") String bootstrap) {
        Map<String, Object> props = new HashMap<>();
        props.put(ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap);
        props.put(ConsumerConfig.GROUP_ID_CONFIG, "transaction-monitoring-obligations");
        props.put(ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest");
        props.put(ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, false);
        props.put(ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG, StringDeserializer.class);
        props.put(ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG, JsonDeserializer.class);
        props.put(JsonDeserializer.TRUSTED_PACKAGES, "*");
        props.put(JsonDeserializer.VALUE_DEFAULT_TYPE, "java.util.HashMap");
        props.put(JsonDeserializer.USE_TYPE_INFO_HEADERS, false);
        return new DefaultKafkaConsumerFactory<>(props);
    }

    @Bean(name = "caseEventListenerContainerFactory")
    ConcurrentKafkaListenerContainerFactory<String, Map<String, Object>>
            caseEventListenerContainerFactory(
                    ConsumerFactory<String, Map<String, Object>> caseEventConsumerFactory) {
        ConcurrentKafkaListenerContainerFactory<String, Map<String, Object>> factory =
                new ConcurrentKafkaListenerContainerFactory<>();
        factory.setConsumerFactory(caseEventConsumerFactory);
        // Commit per record, after the listener returns — at-least-once.
        // Redelivery is expected and the discharge path is idempotent.
        factory.getContainerProperties().setAckMode(ContainerProperties.AckMode.RECORD);
        // The consumer side of the same trace. Set here rather than through
        // `spring.kafka.listener.observation-enabled`, which only configures the
        // auto-configured factory; this bean is built by hand. Without it the
        // listener never continues the producer's trace, so the two halves of
        // every cross-service interaction sit in separate traces and Tempo can
        // draw no edge between the services.
        factory.getContainerProperties().setObservationEnabled(true);
        return factory;
    }
}
