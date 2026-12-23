{{/* Author: Animesh Kumar Dubey */}}
{{- define "opspilot.name" -}}
{{- if .Values.fullnameOverride }}{{ .Values.fullnameOverride }}
{{- else if contains .Chart.Name .Release.Name }}{{ .Release.Name }}
{{- else }}{{ printf "%s-%s" .Release.Name .Chart.Name | trunc 40 | trimSuffix "-" }}{{ end }}
{{- end }}

{{- define "opspilot.secret" -}}
{{- .Values.secrets.existingSecret | default (printf "%s-secrets" (include "opspilot.name" .)) }}
{{- end }}

{{/* Call with (dict "root" $ "component" "gateway"). Without a component: for the whole release. */}}
{{- define "opspilot.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- with .component }}
app.kubernetes.io/component: {{ . }}
{{- end }}
{{- end }}

{{- define "opspilot.labels" -}}
{{ include "opspilot.selector" . }}
app.kubernetes.io/version: {{ .root.Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .root.Chart.Name .root.Chart.Version }}
{{- end }}

{{/* metadata of an object. Call with (dict "root" $ "component" "gateway"), or with "suffix". */}}
{{- define "opspilot.metadata" -}}
name: {{ include "opspilot.name" .root }}{{ with .component | default .suffix }}-{{ . }}{{ end }}
labels:
  {{- include "opspilot.labels" . | nindent 2 }}
{{- end }}

{{- define "opspilot.url" -}}
http://{{ include "opspilot.name" .root }}-{{ .component }}:{{ .port }}
{{- end }}

{{- define "opspilot.fromSecret" -}}
{{- range $key := .keys }}
- name: {{ $key }}
  valueFrom: {secretKeyRef: {name: {{ include "opspilot.secret" $.root }}, key: {{ $key }}}}
{{- end }}
{{- end }}

{{- define "opspilot.realm" -}}
{{- .Values.config.oidc.internalUri | default .Values.config.oidc.issuerUri | trimSuffix "/" }}
{{- end }}
