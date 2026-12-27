{{/* Author: Animesh Kumar Dubey */}}
{{/* The environment of each part. */}}
{{- define "opspilot.env.common" -}}
{{- $c := .Values.config }}
{{- with $c.otelEndpoint }}
- {name: OTEL_ENABLED, value: "true"}
- {name: OTEL_LOGS_ENABLED, value: "true"}
- {name: OTEL_EXPORTER_OTLP_ENDPOINT, value: {{ . | quote }}}
{{- end }}
{{- if $c.redis.fromSecret }}
{{- include "opspilot.fromSecret" (dict "root" . "keys" (list "REDIS_URL")) }}
{{- else }}
- {name: REDIS_URL, value: {{ $c.redis.url | quote }}}
{{- end }}
- {name: OIDC_ISSUER_URI, value: {{ $c.oidc.issuerUri | quote }}}
- {name: OIDC_JWK_SET_URI, value: "{{ include "opspilot.realm" . }}/protocol/openid-connect/certs"}
- {name: OIDC_TOKEN_URI, value: "{{ include "opspilot.realm" . }}/protocol/openid-connect/token"}
{{- end }}

{{/* The secrets of those who may send events, and then the list that uses them. */}}
{{- define "opspilot.env.sources" -}}
{{- $sources := dict }}
{{- range $tenant := .root.Values.tenants }}
{{- $_ := set $sources (printf "anomaly-model-%s" $tenant) (dict "tenant" $tenant "secretKey" "ANOMALY_SOURCE_SECRET") }}
{{- end }}
{{- $sources = merge (dict) .root.Values.sources $sources }}
{{- $keys := list }}
{{- range $sources }}{{ $keys = append $keys .secretKey }}{{ end }}
{{- include "opspilot.fromSecret" (dict "root" .root "keys" ($keys | uniq | sortAlpha)) }}
{{- $list := dict }}
{{- range $name, $source := $sources }}
{{- $secret := printf "$(%s)" $source.secretKey }}
{{- $_ := set $list $name (ternary $secret (dict "tenant" $source.tenant "secret" $secret) (eq $.for "gateway")) }}
{{- end }}
- name: SPRING_APPLICATION_JSON
  value: {{ ternary (dict "gateway" (dict "signed" (dict "sources" $list))) (dict "opspilot" (dict "sources" $list)) (eq .for "gateway") | toJson | squote }}
{{- end }}

{{- define "opspilot.env.kafka" -}}
{{- $k := .Values.config.kafka }}
- {name: KAFKA_BOOTSTRAP_SERVERS, value: {{ $k.bootstrapServers | quote }}}
- {name: KAFKA_SECURITY_PROTOCOL, value: {{ $k.securityProtocol | quote }}}
{{- end }}

{{/* The Java client signs in with the libraries in the API's image. */}}
{{- define "opspilot.env.kafkaJava" -}}
{{- $k := .Values.config.kafka }}
{{- if hasPrefix "SASL" $k.securityProtocol }}
{{- if eq $k.mechanism "AWS_MSK_IAM" }}
- {name: SPRING_KAFKA_PROPERTIES_SASL_MECHANISM, value: AWS_MSK_IAM}
- {name: SPRING_KAFKA_PROPERTIES_SASL_JAAS_CONFIG, value: software.amazon.msk.auth.iam.IAMLoginModule required;}
- {name: SPRING_KAFKA_PROPERTIES_SASL_CLIENT_CALLBACK_HANDLER_CLASS, value: software.amazon.msk.auth.iam.IAMClientCallbackHandler}
{{- else if eq $k.mechanism "GCP_IAM" }}
- {name: SPRING_KAFKA_PROPERTIES_SASL_MECHANISM, value: OAUTHBEARER}
- {name: SPRING_KAFKA_PROPERTIES_SASL_JAAS_CONFIG, value: org.apache.kafka.common.security.oauthbearer.OAuthBearerLoginModule required;}
- {name: SPRING_KAFKA_PROPERTIES_SASL_LOGIN_CALLBACK_HANDLER_CLASS, value: com.google.cloud.hosted.kafka.auth.GcpLoginCallbackHandler}
{{- else }}
- {name: SPRING_KAFKA_PROPERTIES_SASL_MECHANISM, value: {{ $k.mechanism | quote }}}
- name: SPRING_KAFKA_PROPERTIES_SASL_JAAS_CONFIG
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" . }}, key: KAFKA_SASL_JAAS_CONFIG}}
{{- end }}
{{- end }}
{{- end }}

{{- define "opspilot.env.kafkaPython" -}}
{{- $k := .Values.config.kafka }}
{{- if hasPrefix "SASL" $k.securityProtocol }}
- {name: KAFKA_SASL_MECHANISM, value: {{ $k.mechanism | quote }}}
{{- if not (has $k.mechanism (list "AWS_MSK_IAM" "GCP_IAM")) }}
{{- include "opspilot.fromSecret" (dict "root" . "keys" (list "KAFKA_SASL_USERNAME" "KAFKA_SASL_PASSWORD")) }}
{{- end }}
{{- if eq $k.mechanism "AWS_MSK_IAM" }}
- {name: AWS_REGION, value: {{ .Values.config.audit.region | quote }}}
{{- end }}
{{- end }}
{{- end }}

{{- define "opspilot.env.gateway" -}}
{{ include "opspilot.env.common" . | trim }}
{{- include "opspilot.env.sources" (dict "root" . "for" "gateway") }}
- {name: API_URL, value: {{ include "opspilot.url" (dict "root" . "component" "opspilot-api" "port" 8080) }}}
- {name: CONSOLE_URL, value: {{ include "opspilot.url" (dict "root" . "component" "console" "port" 8080) }}}
- {name: TRUSTED_PROXIES, value: {{ .Values.trustedProxies | quote }}}
{{- range $what, $limit := .Values.limits }}
- {name: LIMIT_{{ upper $what }}_RATE, value: {{ $limit.rate | quote }}}
- {name: LIMIT_{{ upper $what }}_BURST, value: {{ $limit.burst | quote }}}
{{- end }}
{{- end }}

{{- define "opspilot.env.opspilot-api" -}}
{{- $c := .Values.config }}
{{ include "opspilot.env.common" . | trim }}
{{ include "opspilot.env.kafka" . | trim }}
{{- include "opspilot.env.kafkaJava" . }}
{{- include "opspilot.env.sources" (dict "root" . "for" "api") }}
- {name: JDBC_DATABASE_URL, value: "jdbc:postgresql://{{ $c.database.host }}:{{ $c.database.port }}/{{ $c.database.name }}?sslmode={{ $c.database.sslMode }}"}
- {name: DATABASE_USER, value: {{ $c.database.user | quote }}}
- {name: DATABASE_POOL_SIZE, value: {{ $c.database.poolSize | quote }}}
- {name: AGENT_SERVICE_URL, value: {{ include "opspilot.url" (dict "root" . "component" "agent-service" "port" 8000) }}}
- {name: AGENT_SERVICE_CLIENT_REGISTRATION, value: agent-service}
- {name: POLICY_URL, value: {{ include "opspilot.url" (dict "root" . "component" "policy" "port" 8181) }}}
- {name: SANDBOX_URL, value: {{ include "opspilot.url" (dict "root" . "component" "sandbox" "port" 8092) }}}
# The same name after a restart, so that a pod continues its own changes.
- name: SAGA_EXECUTOR_ID
  valueFrom: {fieldRef: {fieldPath: metadata.name}}
- {name: AUDIT_ARCHIVE_ENABLED, value: {{ $c.audit.enabled | quote }}}
- {name: AUDIT_STORAGE, value: {{ $c.audit.storage | quote }}}
- {name: AUDIT_BUCKET, value: {{ $c.audit.bucket | quote }}}
- {name: AUDIT_S3_ENDPOINT, value: {{ $c.audit.endpoint | quote }}}
- {name: AUDIT_S3_REGION, value: {{ $c.audit.region | quote }}}
- {name: AUDIT_S3_PATH_STYLE, value: {{ $c.audit.pathStyle | quote }}}
- {name: AUDIT_KEEP_FOR, value: {{ $c.audit.keepFor | quote }}}
{{- include "opspilot.fromSecret" (dict "root" . "keys" (concat
  (list "DATABASE_PASSWORD" "SERVICE_CLIENT_SECRET" "COMMAND_PRIVATE_KEY")
  (ternary (list "AWS_ACCESS_KEY_ID" "AWS_SECRET_ACCESS_KEY") list $c.audit.keysFromSecret))) }}
{{- end }}

{{- define "opspilot.env.console" -}}
- {name: OIDC_URL, value: {{ .Values.config.oidc.publicUrl | quote }}}
{{- end }}

{{/* The agent service, the tools and the workers use the same stores. Call with (dict "root" $ "part" name). */}}
{{- define "opspilot.env.agents" -}}
{{- $c := .root.Values.config }}
{{- $reads := has .part (list "agent-service" "tools" "investigator" "anomaly-watcher") }}
{{ include "opspilot.env.common" .root | trim }}
{{ include "opspilot.env.kafka" .root | trim }}
{{- include "opspilot.env.kafkaPython" .root }}
{{- include "opspilot.fromSecret" (dict "root" .root "keys" (list "DATABASE_PASSWORD" "NEO4J_PASSWORD")) }}
- {name: DATABASE_URL, value: "postgresql://{{ $c.database.user }}:$(DATABASE_PASSWORD)@{{ $c.database.host }}:{{ $c.database.port }}/{{ $c.database.name }}?sslmode={{ $c.database.sslMode }}"}
- {name: NEO4J_URL, value: {{ $c.neo4j.url | quote }}}
- {name: NEO4J_USER, value: {{ $c.neo4j.user | quote }}}
# Who only looks gets the user who can change nothing.
- name: CLICKHOUSE_PASSWORD
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" .root }}, key: {{ ternary "CLICKHOUSE_READER_PASSWORD" "CLICKHOUSE_PASSWORD" $reads }}}}
- {name: CLICKHOUSE_URL, value: "{{ $c.clickhouse.protocol }}://{{ ternary $c.clickhouse.reader $c.clickhouse.user $reads }}:$(CLICKHOUSE_PASSWORD)@{{ $c.clickhouse.host }}:{{ $c.clickhouse.port }}/{{ $c.clickhouse.name }}"}
- {name: VECTOR_STORE, value: {{ $c.vectorStore.kind | quote }}}
{{- if eq $c.vectorStore.kind "pinecone" }}
- {name: PINECONE_INDEX, value: {{ required "config.vectorStore.pineconeIndex is needed" $c.vectorStore.pineconeIndex | quote }}}
{{- include "opspilot.fromSecret" (dict "root" .root "keys" (list "PINECONE_API_KEY")) }}
{{- end }}
{{- if has .part (list "agent-service" "history-worker") }}
{{- if $c.lakehouse.host }}
- {name: DATABRICKS_HOST, value: {{ $c.lakehouse.host | quote }}}
- {name: DATABRICKS_HTTP_PATH, value: {{ required "config.lakehouse.httpPath is needed" $c.lakehouse.httpPath | quote }}}
- {name: DATABRICKS_TABLE, value: {{ $c.lakehouse.table | quote }}}
- {name: DATABRICKS_CLIENT_ID, value: {{ required "config.lakehouse.clientId is needed" $c.lakehouse.clientId | quote }}}
{{- include "opspilot.fromSecret" (dict "root" .root "keys" (list "DATABRICKS_CLIENT_SECRET")) }}
{{- else }}
- {name: LAKEHOUSE_URL, value: /data/lakehouse}
{{- end }}
{{- end }}
{{- if eq .part "tools" }}
- {name: OIDC_AUDIENCE, value: opspilot-tools}
{{- end }}
{{- if eq .part "investigator" }}
- {name: SERVICE_CLIENT_ID, value: opspilot-agents}
- name: SERVICE_CLIENT_SECRET
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" .root }}, key: AGENTS_CLIENT_SECRET}}
- {name: TOOLS_URL, value: "{{ include "opspilot.url" (dict "root" .root "component" "tools" "port" 8000) }}/mcp"}
- {name: MODEL_URL, value: "{{ include "opspilot.url" (dict "root" .root "component" "ai-gateway" "port" 1975) }}/v1"}
- {name: TOKENS_PER_TENANT_HOUR, value: {{ .root.Values.models.tokensPerTenantHour | quote }}}
{{- end }}
{{- if eq .part "anomaly-watcher" }}
- {name: PLATFORM_URL, value: {{ include "opspilot.url" (dict "root" .root "component" "gateway" "port" 8080) }}}
- {name: SOURCE_NAME, value: anomaly-model}
- name: SOURCE_SECRET
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" .root }}, key: ANOMALY_SOURCE_SECRET}}
{{- end }}
{{- end }}

{{- define "opspilot.env.ai-gateway" -}}
{{- if not .Values.models.standIn }}
{{- range $side := list "primary" "backup" }}
{{- $m := index $.Values.models $side }}
- {name: {{ upper $side }}_HOST, value: {{ $m.host | quote }}}
- {name: {{ upper $side }}_PATH, value: {{ $m.path | quote }}}
- {name: {{ upper $side }}_MODEL, value: {{ $m.model | quote }}}
- name: {{ upper $side }}_API_KEY
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" $ }}, key: {{ $m.secretKey }}}}
{{- end }}
{{- end }}
{{- end }}

{{- define "opspilot.env.sandbox" -}}
{{- $s := .Values.sandbox }}
- {name: COMMAND_PUBLIC_KEY, value: {{ required "sandbox.publicKey is needed: python -m app.signing makes the pair" $s.publicKey | quote }}}
{{- if $s.namespace }}
- {name: SANDBOX_TARGET, value: kubernetes}
- {name: SANDBOX_NAMESPACE, value: {{ $s.namespace | quote }}}
{{- else }}
- {name: PLATFORM_URL, value: {{ include "opspilot.url" (dict "root" . "component" "gateway" "port" 8080) }}}
- {name: SOURCE_NAME, value: estate}
# Its telemetry belongs to the same company as its alerts.
- {name: TENANT, value: {{ (required "sources.estate is needed for the made-up services" .Values.sources.estate).tenant | quote }}}
- name: SOURCE_SECRET
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" . }}, key: {{ (required "sources.estate is needed for the made-up services" .Values.sources.estate).secretKey }}}}
- {name: TELEMETRY_URL, value: {{ required "sandbox.telemetryUrl is needed" $s.telemetryUrl | quote }}}
- {name: HISTORY_MINUTES, value: "120"}
- {name: FAULT_EVERY_SECONDS, value: {{ $s.faultEverySeconds | quote }}}
{{- end }}
{{- end }}
