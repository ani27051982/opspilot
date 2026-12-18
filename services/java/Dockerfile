# Author: Animesh Kumar Dubey
FROM maven:3.9.9-eclipse-temurin-21 AS build
WORKDIR /src
# Maven Central answers HTTP 429 when many builds start at once: wait and retry.
ENV MAVEN_OPTS="-Daether.connector.http.retryHandler.count=8 -Daether.connector.http.retryHandler.interval=10000 -Daether.connector.http.retryHandler.intervalMax=120000 -Daether.connector.http.retryHandler.serviceUnavailable=429,500,502,503,504"
COPY pom.xml .
RUN mvn -q -DskipTests dependency:go-offline
COPY src ./src
RUN mvn -q package -DskipTests
FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /src/target/*.jar app.jar
USER 10001
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
