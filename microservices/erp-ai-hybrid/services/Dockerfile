# Shared multi-stage Dockerfile for all Java services.
# Build context = ./services ; pass --build-arg SERVICE=<module-dir>
FROM maven:3.9-eclipse-temurin-21 AS build
ARG SERVICE
WORKDIR /src
COPY ${SERVICE}/pom.xml ./pom.xml
RUN mvn -q -B dependency:go-offline || true
COPY ${SERVICE}/src ./src
RUN mvn -q -B -DskipTests package

FROM eclipse-temurin:21-jre
# OpenTelemetry zero-code instrumentation (auto traces + metrics for Spring, JDBC, Kafka, HTTP clients)
ADD https://github.com/open-telemetry/opentelemetry-java-instrumentation/releases/latest/download/opentelemetry-javaagent.jar /otel/opentelemetry-javaagent.jar
COPY --from=build /src/target/*.jar /app/app.jar
ENTRYPOINT ["java","-javaagent:/otel/opentelemetry-javaagent.jar","-jar","/app/app.jar"]
