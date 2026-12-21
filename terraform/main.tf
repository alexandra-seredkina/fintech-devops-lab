# ==============================================================================
# 1. Private Network (VPC) & SSH Key
# ==============================================================================
resource "twc_vpc" "fintech_vpc" {
  name        = "${var.project_name}-vpc"
  description = "Private VPC for FinTech Zero-Downtime Lab"
  subnet_v4   = "10.20.0.0/24"
  location    = var.location
}

resource "twc_ssh_key" "admin_key" {
  name = "${var.project_name}-admin-key"
  body = trimspace(file(pathexpand(var.ssh_public_key_path)))
}

# ==============================================================================
# 2. Managed Kubernetes Cluster (2+ Worker Nodes for High Availability)
# ==============================================================================
data "twc_k8s_preset" "master_preset" {
  location = var.location
  type     = "master"
}

data "twc_k8s_preset" "worker_preset" {
  location = var.location
  type     = "worker"
  cpu      = 2
  ram      = 4 * 1024
}

resource "twc_k8s_cluster" "fintech_k8s" {
  name           = "${var.project_name}-k8s"
  description    = "HA Kubernetes cluster for FinTech payment aggregator"
  version        = var.k8s_version
  network_driver = "calico"
  network_id     = twc_vpc.fintech_vpc.id
  preset_id      = data.twc_k8s_preset.master_preset.id
}

resource "twc_k8s_node_group" "workers" {
  cluster_id = twc_k8s_cluster.fintech_k8s.id
  name       = "${var.project_name}-workers"
  preset_id  = data.twc_k8s_preset.worker_preset.id
  node_count = var.k8s_nodes_count
}

# ==============================================================================
# 3. Managed PostgreSQL (HA Cluster: Master + Replicas inside Private VPC)
# ==============================================================================
data "twc_database_preset" "postgres_preset" {
  location = var.location
  type     = "postgres"
  ram      = 2 * 1024
  disk     = 20 * 1024
}

resource "twc_database_cluster" "postgres" {
  name                         = "${var.project_name}-pg"
  type                         = "postgres17"
  preset_id                    = data.twc_database_preset.postgres_preset.id
  replications                 = 3
  is_external_ip               = false
  is_secure_connection_enabled = true

  network {
    id = twc_vpc.fintech_vpc.id
  }
}

resource "twc_database_user" "fintech_user" {
  cluster_id = twc_database_cluster.postgres.id
  login      = var.db_user
  password   = var.db_password
  privileges = ["SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "INDEX", "REFERENCES"]
}

resource "twc_database_instance" "fintech_db" {
  cluster_id = twc_database_cluster.postgres.id
  name       = var.db_name
}

# ==============================================================================
# 4. Managed Apache Kafka (Payment Buffer + Retry + DLQ Topics in Private VPC)
# ==============================================================================
data "twc_database_preset" "kafka_preset" {
  location = var.location
  type     = "kafka"
}

resource "twc_database_cluster" "kafka" {
  name           = "${var.project_name}-kafka"
  type           = "kafka"
  preset_id      = data.twc_database_preset.kafka_preset.id
  is_external_ip = false

  network {
    id = twc_vpc.fintech_vpc.id
  }
}

resource "twc_database_instance" "topic_created" {
  cluster_id = twc_database_cluster.kafka.id
  name       = "payments.created"
}

resource "twc_database_instance" "topic_retry" {
  cluster_id = twc_database_cluster.kafka.id
  name       = "payments.retry"
}

resource "twc_database_instance" "topic_dlq" {
  cluster_id = twc_database_cluster.kafka.id
  name       = "payments.dlq"
}

# ==============================================================================
# 5. Jenkins DevSecOps Server (VPS + cloud-init auto-setup)
# ==============================================================================
data "twc_configurator" "jenkins_cfg" {
  location    = var.location
  preset_type = "standard"
}

data "twc_os" "ubuntu" {
  name    = "ubuntu"
  version = "24.04"
}

resource "twc_server" "jenkins" {
  name         = "${var.project_name}-jenkins"
  os_id        = data.twc_os.ubuntu.id
  ssh_keys_ids = [twc_ssh_key.admin_key.id]

  configuration {
    configurator_id = data.twc_configurator.jenkins_cfg.id
    cpu             = 2
    ram             = 4096
    disk            = 40960
  }

  local_network {
    id = twc_vpc.fintech_vpc.id
  }

  cloud_init = file("${path.module}/cloud-init/jenkins.yaml")
}
