variable "twc_token" {
  description = "Timeweb Cloud API token (export TF_VAR_twc_token=...)"
  type        = string
  sensitive   = true
}

variable "project_name" {
  description = "Prefix for all cloud resources"
  type        = string
  default     = "fintech-lab"
}

variable "location" {
  description = "Timeweb Cloud region (ru-1 = SPb, ru-3 = Novosibirsk, etc.)"
  type        = string
  default     = "ru-1"
}

variable "k8s_version" {
  description = "Managed Kubernetes version"
  type        = string
  default     = "v1.36.8+k0s.0"
}

variable "k8s_nodes_count" {
  description = "Number of worker nodes in Kubernetes cluster (min 2 for HA)"
  type        = number
  default     = 2
}

variable "ssh_public_key_path" {
  description = "Path to local SSH public key for Jenkins VPS access"
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}

variable "db_user" {
  description = "PostgreSQL application username"
  type        = string
  default     = "fintech"
}

variable "db_password" {
  description = "PostgreSQL application password (export TF_VAR_db_password=...)"
  type        = string
  sensitive   = true
}

variable "db_name" {
  description = "PostgreSQL database name"
  type        = string
  default     = "fintech"
}
