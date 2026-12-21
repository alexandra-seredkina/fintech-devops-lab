output "vpc_id" {
  description = "Private VPC ID"
  value       = twc_vpc.fintech_vpc.id
}

output "k8s_cluster_id" {
  description = "Managed Kubernetes cluster ID"
  value       = twc_k8s_cluster.fintech_k8s.id
}

output "jenkins_ip" {
  description = "Public IP of Jenkins DevSecOps VPS"
  value       = try(twc_server.jenkins.ips[0].ip, "pending")
}

output "jenkins_url" {
  description = "Jenkins Web UI URL"
  value       = "http://${try(twc_server.jenkins.ips[0].ip, "pending")}:8080"
}

output "postgres_cluster_id" {
  description = "Managed PostgreSQL cluster ID"
  value       = twc_database_cluster.postgres.id
}

output "kafka_cluster_id" {
  description = "Managed Apache Kafka cluster ID"
  value       = twc_database_cluster.kafka.id
}
