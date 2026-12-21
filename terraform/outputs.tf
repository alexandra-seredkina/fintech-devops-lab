output "vpc_id" {
  description = "Private VPC ID"
  value       = twc_vpc.fintech_vpc.id
}

output "k8s_cluster_id" {
  description = "Managed Kubernetes cluster ID"
  value       = twc_k8s_cluster.fintech_k8s.id
}

output "kubeconfig" {
  description = "Kubernetes kubeconfig (save via: terraform output -raw kubeconfig > ../kubeconfig.yaml)"
  value       = twc_k8s_cluster.fintech_k8s.kubeconfig
  sensitive   = true
}

output "jenkins_ip" {
  description = "Public IP of Jenkins DevSecOps VPS"
  value       = coalesce(twc_server.jenkins.main_ipv4, "pending")
}

output "jenkins_url" {
  description = "Jenkins Web UI URL"
  value       = "http://${coalesce(twc_server.jenkins.main_ipv4, "pending")}:8080"
}

output "postgres_cluster_id" {
  description = "Managed PostgreSQL HA cluster ID"
  value       = twc_database_cluster.postgres.id
}

output "postgres_networks" {
  description = "Managed PostgreSQL network addresses"
  value       = twc_database_cluster.postgres.networks
}

output "kafka_cluster_id" {
  description = "Managed Apache Kafka cluster ID"
  value       = twc_database_cluster.kafka.id
}

output "kafka_networks" {
  description = "Managed Kafka network addresses"
  value       = twc_database_cluster.kafka.networks
}
