{{- define "openshell.keycloakUrl" -}}
{{- .Values.keycloak.url | default (printf "https://sso.%s" .Values.deployer.domain) | trimSuffix "/" -}}
{{- end -}}
{{- define "openshell.issuer" -}}
{{- printf "%s/realms/%s" (include "openshell.keycloakUrl" .) .Values.keycloak.realm -}}
{{- end -}}
{{- define "openshell.cliImage" -}}
{{- printf "image-registry.openshift-image-registry.svc:5000/%s/openshell-cli:%s" .Values.namespace .Values.gatewayVersion -}}
{{- end -}}
