terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

variable "origin_verify_secret" {
  description = "Shared secret CloudFront sends as X-Origin-Verify; ALB listener rules require it. Set in a gitignored *.tfvars file, never commit the value."
  type        = string
  sensitive   = true
}

provider "aws" {
  region = "eu-north-1"
}

data "aws_vpc" "existing" {
  id = "vpc-02cb2df1fcebb2cfe"
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.existing.id]
  }
}

locals {
  services = toset([
    "product-service",
    "search-service",
    "user-service",
    "cart-service",
    "checkout-service",
    "payment-service",
    "order-status-service",
    "inventory-service",
  ])
}

resource "aws_ecr_repository" "service" {
  for_each = local.services

  name                 = "ecom-sd/${each.key}"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_security_group" "alb" {
  name        = "ecom-sd-alb-sg"
  description = "Load balancer SG"
  vpc_id      = data.aws_vpc.existing.id

  ingress {
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    prefix_list_ids = ["pl-fab65393"] # com.amazonaws.global.cloudfront.origin-facing
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_security_group" "ecs" {
  name        = "ecom-sd-ecs-sg"
  description = "ECS task SG"
  vpc_id      = data.aws_vpc.existing.id

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_security_group_rule" "ecs_from_alb" {
  type                     = "ingress"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = aws_security_group.ecs.id
  source_security_group_id = aws_security_group.alb.id
}

resource "aws_security_group_rule" "ecs_from_ecs" {
  type                     = "ingress"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = aws_security_group.ecs.id
  source_security_group_id = aws_security_group.ecs.id
}

resource "aws_security_group" "mysql" {
  name        = "ecom-sd-mysql-sg"
  description = "Mysql database sg"
  vpc_id      = data.aws_vpc.existing.id

  ingress {
    description     = "MySQL from ECS"
    from_port       = 3306
    to_port         = 3306
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_security_group" "postgres" {
  name        = "ecom-sd-postgres-sg"
  description = "Postgress database sg"
  vpc_id      = data.aws_vpc.existing.id

  ingress {
    description     = "PostgreSQL from ECS"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_security_group" "mongo" {
  name        = "ecom-sd-mongo-sg"
  description = "Mongo database sg"
  vpc_id      = data.aws_vpc.existing.id

  ingress {
    description     = "MongoDB from ECS"
    from_port       = 27017
    to_port         = 27017
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Project = "ecom-sd"
  }
}

locals {
  # Secret name kept as "postgress" (typo) to match the resource already created in AWS.
  secrets = {
    jwt              = { name = "ecom-sd/jwt-secret", description = "JWT secret " }
    internal_api_key = { name = "ecom-sd/internal-api-key", description = "internal-api-key" }
    mysql            = { name = "ecom-sd/mysql", description = "mysql database credentials" }
    postgres         = { name = "ecom-sd/postgress", description = "postgress db" }
    mongo            = { name = "ecom-sd/mongo", description = "mongo database" }
  }
}

resource "aws_secretsmanager_secret" "this" {
  for_each = local.secrets

  name        = each.value.name
  description = each.value.description

  tags = {
    Project = "ecom-sd"
  }
}

data "aws_iam_policy_document" "ecs_execution_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ecs_execution" {
  name               = "ecom-sd-ecs-execution-role"
  description        = "Allows ECS tasks to call AWS services on your behalf."
  assume_role_policy = data.aws_iam_policy_document.ecs_execution_assume_role.json

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_iam_role_policy_attachment" "ecs_execution_managed" {
  role       = aws_iam_role.ecs_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "ecs_execution_secrets" {
  statement {
    sid       = "VisualEditor0"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [for s in aws_secretsmanager_secret.this : s.arn]
  }
}

resource "aws_iam_role_policy" "ecs_execution_secrets" {
  name   = "secretsmanager-access"
  role   = aws_iam_role.ecs_execution.id
  policy = data.aws_iam_policy_document.ecs_execution_secrets.json
}

resource "aws_iam_role" "ecs_task" {
  name               = "ecom-sd-ecs-task-role"
  description        = "Allows ECS tasks to call AWS services on your behalf."
  assume_role_policy = data.aws_iam_policy_document.ecs_execution_assume_role.json

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_db_instance" "mysql" {
  identifier     = "ecom-sd-mysql"
  engine         = "mysql"
  engine_version = "8.4.13"
  instance_class = "db.t4g.micro"

  allocated_storage = 20
  storage_type      = "gp2"
  storage_encrypted = true

  username = "mysqldatabase"
  # password is managed outside Terraform (set to match secret ecom-sd/mysql); ignored below
  password = "managed-outside-terraform"

  vpc_security_group_ids = [aws_security_group.mysql.id]

  publicly_accessible = false
  multi_az            = false

  backup_retention_period = 1
  deletion_protection     = false
  skip_final_snapshot     = true
  copy_tags_to_snapshot   = true

  tags = {
    Project = "ecom-sd"
  }

  lifecycle {
    ignore_changes = [password]
  }
}

resource "aws_db_instance" "postgres" {
  identifier     = "ecom-sd-postgres"
  engine         = "postgres"
  engine_version = "18.3"
  instance_class = "db.t4g.micro"

  allocated_storage = 20
  storage_type      = "gp2"
  storage_encrypted = true

  username = "postgresdatabase"
  # password is managed outside Terraform (set to match secret ecom-sd/postgres); ignored below
  password = "managed-outside-terraform"

  vpc_security_group_ids = [aws_security_group.postgres.id]

  publicly_accessible = false
  multi_az            = false

  backup_retention_period = 0
  deletion_protection     = false
  skip_final_snapshot     = true
  copy_tags_to_snapshot   = true

  performance_insights_enabled = true

  tags = {
    Project = "ecom-sd"
  }

  lifecycle {
    ignore_changes = [password]
  }
}

resource "aws_ecs_cluster" "this" {
  name = "ecom-sd-cluster"

  configuration {
    execute_command_configuration {
      logging = "DEFAULT"
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "product_service" {
  name              = "/ecs/ecom-sd/product-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "product_service" {
  family                   = "ecom-sd-product-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name             = "product-service"
      image            = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/product-service@sha256:82464facac06a51ab71c4f0765fcb6c01fba003d51b2167700e79bf11fedf390"
      essential        = true
      environmentFiles = []
      mountPoints      = []
      systemControls   = []
      ulimits          = []
      volumesFrom      = []
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "product-service-8000-tcp"
        }
      ]
      environment = [
        { name = "MONGO_URL", value = "mongodb://mongo:27017" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.product_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
          "awslogs-create-group"  = "true"
        }
        secretOptions = []
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}
resource "aws_service_discovery_http_namespace" "this" {
  name = "ecom-sd"

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "search_service" {
  name              = "/ecs/ecom-sd/search"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "search_service" {
  family                   = "ecom-sd-search-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name             = "search-service"
      image            = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/search-service@sha256:0eeea132a511389eb6dd04d663616056a7a83e4d516af73b53d611f05ec2708f"
      essential        = true
      environmentFiles = []
      mountPoints      = []
      systemControls   = []
      ulimits          = []
      volumesFrom      = []
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "search-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      environment = [
        { name = "MONGO_URL", value = "mongodb://mongo:27017" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.search_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
          "awslogs-create-group"  = "true"
        }
        secretOptions = []
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_target_group" "search" {
  name                 = "ecom-sd-search-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_listener_rule" "search" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 10

  condition {
    http_request_method { values = ["GET"] }
  }
  condition {
    path_pattern { values = ["/v1/product/search", "/v1/product/search/*"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.search.arn
  }

  tags = { Name = "search", Project = "ecom-sd" }
}

resource "aws_ecs_service" "search_service" {
  name            = "search-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.search_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.search.arn
    container_name   = "search-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.search_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
        "awslogs-create-group"  = "true"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "user_service" {
  name              = "/ecs/ecom-sd/user-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "user_service" {
  family                   = "ecom-sd-user-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name           = "user-service"
      image          = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/user-service:v1"
      essential      = true
      mountPoints    = []
      systemControls = []
      volumesFrom    = []
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "user-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      environment = []
      secrets = [
        { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.this["mysql"].arn}:users_db_url::" },
        { name = "JWT_SECRET", valueFrom = "${aws_secretsmanager_secret.this["jwt"].arn}:JWT_SECRET::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.user_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
          "awslogs-create-group"  = "true"
        }
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_target_group" "user" {
  name                 = "ecom-sd-user-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_listener_rule" "user_post" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 30

  condition {
    http_request_method { values = ["POST"] }
  }
  condition {
    path_pattern { values = ["/v1/user/register", "/v1/user/login"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.user.arn
  }

  tags = { Name = "user-post", Project = "ecom-sd" }
}

resource "aws_lb_listener_rule" "user_get" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 31

  condition {
    http_request_method { values = ["GET"] }
  }
  condition {
    path_pattern { values = ["/v1/user/me"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.user.arn
  }

  tags = { Name = "user-get", Project = "ecom-sd" }
}

resource "aws_ecs_service" "user_service" {
  name            = "user-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.user_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.user.arn
    container_name   = "user-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.user_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
        "awslogs-create-group"  = "true"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "inventory_service" {
  name              = "/ecs/ecom-sd/inventory-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "inventory_service" {
  family                   = "ecom-sd-inventory-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name      = "inventory-service"
      image     = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/inventory-service:v1"
      essential = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "inventory-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      environment = [
        { name = "PRODUCT_SERVICE_URL", value = "http://product-service:8000" }
      ]
      secrets = [
        { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.this["postgres"].arn}:inventory_db_url::" },
        { name = "INTERNAL_API_KEY", valueFrom = "${aws_secretsmanager_secret.this["internal_api_key"].arn}:INTERNAL_API_KEY::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.inventory_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_target_group" "inventory" {
  name                 = "ecom-sd-inventory-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_listener_rule" "inventory" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 50

  condition {
    http_request_method { values = ["GET"] }
  }
  condition {
    path_pattern { values = ["/v1/inventory"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.inventory.arn
  }

  tags = { Name = "inventory", Project = "ecom-sd" }
}

resource "aws_ecs_service" "inventory_service" {
  name            = "inventory-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.inventory_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.inventory.arn
    container_name   = "inventory-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "inventory-service-8000-tcp"
      discovery_name = "inventory-service"
      client_alias {
        port     = 8000
        dns_name = "inventory-service"
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.inventory_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "payment_service" {
  name              = "/ecs/ecom-sd/payment-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "payment_service" {
  family                   = "ecom-sd-payment-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name      = "payment-service"
      image     = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/payment-service:v1"
      essential = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "payment-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      secrets = [
        { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.this["postgres"].arn}:payment_db_url::" },
        { name = "JWT_SECRET", valueFrom = "${aws_secretsmanager_secret.this["jwt"].arn}:JWT_SECRET::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.payment_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_service" "payment_service" {
  name            = "payment-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.payment_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "payment-service-8000-tcp"
      discovery_name = "payment-service"
      client_alias {
        port     = 8000
        dns_name = "payment-service"
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.payment_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "order_status_service" {
  name              = "/ecs/ecom-sd/order-status-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "order_status_service" {
  family                   = "ecom-sd-order-status-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name      = "order-status-service"
      image     = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/order-status-service:v1"
      essential = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "order-status-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      secrets = [
        { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.this["mysql"].arn}:orders_db_url::" },
        { name = "JWT_SECRET", valueFrom = "${aws_secretsmanager_secret.this["jwt"].arn}:JWT_SECRET::" },
        { name = "INTERNAL_API_KEY", valueFrom = "${aws_secretsmanager_secret.this["internal_api_key"].arn}:INTERNAL_API_KEY::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.order_status_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_target_group" "orders" {
  name                 = "ecom-sd-orders-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_listener_rule" "block_by_key" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 5

  condition {
    path_pattern { values = ["/v1/orders/by-key*"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type = "fixed-response"
    fixed_response {
      content_type = "application/json"
      message_body = "{\"detail\":\"Not Found\"}"
      status_code  = "404"
    }
  }

  tags = { Name = "block-by-key", Project = "ecom-sd" }
}

resource "aws_lb_listener_rule" "orders" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 60

  condition {
    http_request_method { values = ["GET"] }
  }
  condition {
    path_pattern { values = ["/v1/orders", "/v1/orders/*"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.orders.arn
  }

  tags = { Name = "orders", Project = "ecom-sd" }
}

resource "aws_ecs_service" "order_status_service" {
  name            = "order-status-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.order_status_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.orders.arn
    container_name   = "order-status-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "order-status-service-8000-tcp"
      discovery_name = "order-status-service"
      client_alias {
        port     = 8000
        dns_name = "order-status-service"
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.order_status_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "cart_service" {
  name              = "/ecs/ecom-sd/cart-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "cart_service" {
  family                   = "ecom-sd-cart-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name      = "cart-service"
      image     = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/cart-service:v1"
      essential = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "cart-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      environment = [
        { name = "PRODUCT_SERVICE_URL", value = "http://product-service:8000" },
        { name = "INVENTORY_SERVICE_URL", value = "http://inventory-service:8000" },
      ]
      secrets = [
        { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.this["postgres"].arn}:cart_db_url::" },
        { name = "JWT_SECRET", valueFrom = "${aws_secretsmanager_secret.this["jwt"].arn}:JWT_SECRET::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.cart_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_target_group" "cart" {
  name                 = "ecom-sd-cart-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_listener_rule" "cart" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 40

  condition {
    path_pattern { values = ["/v1/cart", "/v1/cart/*"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.cart.arn
  }

  tags = { Name = "cart", Project = "ecom-sd" }
}

resource "aws_ecs_service" "cart_service" {
  name            = "cart-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.cart_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.cart.arn
    container_name   = "cart-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "cart-service-8000-tcp"
      discovery_name = "cart-service"
      client_alias {
        port     = 8000
        dns_name = "cart-service"
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.cart_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "checkout_service" {
  name              = "/ecs/ecom-sd/checkout-service"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "checkout_service" {
  family                   = "ecom-sd-checkout-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name      = "checkout-service"
      image     = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/checkout-service:v1"
      essential = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
          name          = "checkout-service-8000-tcp"
          appProtocol   = "http"
        }
      ]
      environment = [
        { name = "CART_SERVICE_URL", value = "http://cart-service:8000" },
        { name = "PRODUCT_SERVICE_URL", value = "http://product-service:8000" },
        { name = "INVENTORY_SERVICE_URL", value = "http://inventory-service:8000" },
        { name = "ORDER_STATUS_SERVICE_URL", value = "http://order-status-service:8000" },
        { name = "PAYMENT_SERVICE_URL", value = "http://payment-service:8000" },
      ]
      secrets = [
        { name = "JWT_SECRET", valueFrom = "${aws_secretsmanager_secret.this["jwt"].arn}:JWT_SECRET::" },
        { name = "INTERNAL_API_KEY", valueFrom = "${aws_secretsmanager_secret.this["internal_api_key"].arn}:INTERNAL_API_KEY::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.checkout_service.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_target_group" "checkout" {
  name                 = "ecom-sd-checkout-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb_listener_rule" "checkout" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 70

  condition {
    http_request_method { values = ["POST"] }
  }
  condition {
    path_pattern { values = ["/v1/checkout"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.checkout.arn
  }

  tags = { Name = "checkout", Project = "ecom-sd" }
}

resource "aws_ecs_service" "checkout_service" {
  name            = "checkout-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.checkout_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.checkout.arn
    container_name   = "checkout-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.checkout_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_lb" "this" {
  name                       = "ecom-sd-alb"
  load_balancer_type         = "application"
  internal                   = false
  subnets                    = data.aws_subnets.default.ids
  security_groups            = [aws_security_group.alb.id]
  idle_timeout               = 60
  drop_invalid_header_fields = true
  tags                       = { Project = "ecom-sd" }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "application/json"
      message_body = "{\"detail\":\"Not Found\"}"
      status_code  = "404"
    }
  }
}

resource "aws_lb_listener_rule" "product" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 20

  condition {
    http_request_method { values = ["GET"] }
  }
  condition {
    path_pattern { values = ["/v1/product", "/v1/product/*"] }
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [var.origin_verify_secret]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.product.arn
  }

  tags = { Name = "product", Project = "ecom-sd" }
}

resource "aws_lb_target_group" "product" {
  name                 = "ecom-sd-product-tg"
  port                 = 8000
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "ip"
  ip_address_type      = "ipv4"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    protocol            = "HTTP"
    path                = "/health"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_cloudwatch_log_group" "mongo" {
  name              = "/ecs/ecom-sd/mongo"
  retention_in_days = 7

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_task_definition" "mongo" {
  family                   = "ecom-sd-mongo"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "512"
  memory                   = "1024"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([
    {
      name             = "mongo"
      image            = "mongo:7"
      essential        = true
      environment      = []
      environmentFiles = []
      mountPoints      = []
      systemControls   = []
      ulimits          = []
      volumesFrom      = []
      portMappings = [
        {
          containerPort = 27017
          hostPort      = 27017
          protocol      = "tcp"
          name          = "mongo-27017-tcp"
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.mongo.name
          "awslogs-region"        = "eu-north-1"
          "awslogs-stream-prefix" = "ecs"
          "awslogs-create-group"  = "true"
        }
        secretOptions = []
      }
    }
  ])

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_service" "mongo" {
  name            = "mongo"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.mongo.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.mongo.id]
    assign_public_ip = true
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "mongo-27017-tcp"
      discovery_name = "mongo"
      client_alias {
        port     = 27017
        dns_name = "mongo"
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.mongo.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
        "awslogs-create-group"  = "true"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}

resource "aws_ecs_service" "product_service" {
  name            = "product-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.product_service.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  availability_zone_rebalancing = "ENABLED"
  enable_ecs_managed_tags       = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.product.arn
    container_name   = "product-service"
    container_port   = 8000
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "product-service-8000-tcp"
      discovery_name = "product-service"
      client_alias {
        port     = 8000
        dns_name = "product-service"
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.product_service.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
        "awslogs-create-group"  = "true"
      }
    }
  }

  tags = {
    Project = "ecom-sd"
  }
}
