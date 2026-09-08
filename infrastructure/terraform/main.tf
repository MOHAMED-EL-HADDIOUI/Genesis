terraform {
  required_version = ">= 1.6"
  required_providers {
    docker = { source = "kreuzwerker/docker", version = "~> 3.0" }
  }
}

variable "environment" {
  description = "staging or prod"
  type        = string
  default     = "staging"
}

variable "api_image" {
  description = "Genesis API image"
  type        = string
  default     = "genesis-api:latest"
}

variable "web_image" {
  description = "Genesis web image"
  type        = string
  default     = "genesis-web:latest"
}

variable "database_url" {
  description = "Database URL (sqlite path or postgres DSN)"
  type        = string
  default     = "sqlite:////data/genesis.db"
  sensitive   = true
}

provider "docker" {}

resource "docker_image" "api" {
  name = var.api_image
}

resource "docker_container" "api" {
  name  = "genesis-api-${var.environment}"
  image = docker_image.api.image_id
  ports { internal = 8000, external = var.environment == "prod" ? 8000 : 8001 }
  env = ["DATABASE_URL=${var.database_url}"]
}
