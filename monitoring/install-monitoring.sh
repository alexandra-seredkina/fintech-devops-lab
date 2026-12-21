#!/usr/bin/env bash
set -euo pipefail

: "${TELEGRAM_BOT_TOKEN:?Set TELEGRAM_BOT_TOKEN before running}"
: "${TELEGRAM_CHAT_ID:?Set TELEGRAM_CHAT_ID before running}"
export GRAFANA_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-fintech-demo-pass}"

kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

envsubst < monitoring/values-prometheus.yaml > /tmp/values-prometheus-rendered.yaml

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring \
  -f /tmp/values-prometheus-rendered.yaml

rm -f /tmp/values-prometheus-rendered.yaml

helm upgrade --install loki grafana/loki-stack \
  -n monitoring \
  --set promtail.enabled=true \
  --set loki.persistence.enabled=false

kubectl apply -f monitoring/alert-rules.yaml

echo "Monitoring stack installed!"
echo "Port-forward Grafana: kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80"
