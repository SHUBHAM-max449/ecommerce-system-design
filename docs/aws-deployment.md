# AWS Deployment: End to End, from the ALB to the Databases

Region `eu-north-1`, account `898123864521`, VPC `vpc-02cb2df1fcebb2cfe` (read-only data source). Every resource is tagged `Project = ecom-sd`.

This document describes the full target deployment. Section 0 lists what is already in [infra/main.tf](../infra/main.tf) and what is still missing.

---

## 0. Current state vs target

| Part | In `main.tf` | Still to do |
|---|---|---|
| ECR repos (8) | yes | push images for all 8 services |
| Security groups (alb, ecs, mysql, postgres, mongo) | yes | ALB ingress limited to CloudFront (section 10) |
| Secrets Manager (5 secrets) | yes (containers only) | add the JSON keys from section 4 |
| IAM execution + task role | yes | nothing |
| RDS MySQL 8.4 / PostgreSQL 18 | yes | create the 5 logical databases (section 5) |
| ECS cluster + Service Connect namespace `ecom-sd` | yes | nothing |
| Mongo on Fargate | yes | optional EFS persistence (section 6) |
| product-service | task + service | Service Connect `service` block (other services can't reach it yet), ALB attachment |
| other 7 services | no | task definitions + services (section 8) |
| ALB, target groups, listener rules | no | section 2 and 3 |
| S3 + CloudFront frontend | no | section 10 |

---

## 1. Request path

```mermaid
flowchart LR
  B[Browser] -->|HTTPS| CF[CloudFront]
  CF -->|"default: /*"| S3[(S3 private bucket<br/>React build)]
  CF -->|"/v1/*  HTTP + X-Origin-Verify"| ALB[ALB :80<br/>ecom-sd-alb]
  ALB -->|GET /v1/product/search*| SS[search-service]
  ALB -->|GET /v1/product*| PS[product-service]
  ALB -->|/v1/user/*| US[user-service]
  ALB -->|/v1/cart*| CS[cart-service]
  ALB -->|GET /v1/inventory| IS[inventory-service]
  ALB -->|GET /v1/orders*| OS[order-status-service]
  ALB -->|POST /v1/checkout| CO[checkout-service]
  CO -.Service Connect.-> CS & PS & IS & OS & PAY[payment-service]
  CS -.-> PS & IS
  IS -.-> PS
  PS & SS --> M[(mongo task :27017)]
  US & OS --> MY[(RDS MySQL<br/>users_db, orders_db)]
  CS & PAY & IS --> PG[(RDS Postgres<br/>cart_db, payment_db, inventory_db)]
```

- Solid arrows from the ALB: public traffic, path + method routing.
- Dotted arrows: service-to-service calls over ECS Service Connect (`http://<service>:8000`). They never pass through the ALB, so internal endpoints (`reserve`, `commit`, `release`, `sync`, `PUT /v1/inventory/{id}`, `POST /v1/orders`, `PATCH /v1/orders/{id}/status`, `GET /v1/orders/by-key`) and the whole payment-service stay off the internet.

Step by step for one checkout click:
1. Browser `POST https://<cf-domain>/v1/checkout` with `Authorization: Bearer <jwt>`.
2. CloudFront matches behavior `/v1/*`, does not cache, forwards all headers except `Host`, adds `X-Origin-Verify: <secret>`, sends to ALB over HTTP :80.
3. ALB SG accepts only the CloudFront prefix list. Listener rule checks the `X-Origin-Verify` header, then `POST` + `/v1/checkout`, forwards to target group `ecom-sd-checkout-tg`.
4. Target group picks a healthy task IP on port 8000 (target type `ip`, awsvpc).
5. ECS SG allows 8000 from the ALB SG. The Service Connect Envoy sidecar is transparent for inbound ALB traffic; uvicorn handles the request.
6. checkout-service calls `http://cart-service:8000/v1/cart`, `http://product-service:8000/...`, `http://inventory-service:8000/v1/inventory/reserve` (with `X-Internal-Key`), `http://order-status-service:8000/v1/orders`, `http://payment-service:8000/v1/payment`. Envoy resolves each alias to a healthy task in the namespace `ecom-sd`. ECS SG rule `ecs_from_ecs` allows 8000 between tasks.
7. Each of those services talks to its own database: RDS endpoints on 3306/5432 (DB SG allows only the ECS SG), Mongo via Service Connect alias `mongo:27017` (mongo SG allows only the ECS SG).
8. Response goes back the same path. Container stdout goes to CloudWatch Logs `/ecs/ecom-sd/<service>`.

---

## 2. Application Load Balancer

### 2.1 Networking
- Scheme `internet-facing`, IP type `ipv4`.
- Subnets: the default VPC public subnets (`data.aws_subnets.default.ids`), must cover at least 2 AZs.
- Security group `ecom-sd-alb-sg`: today `80` from `0.0.0.0/0`. After CloudFront is in place, replace with the CloudFront managed prefix list (section 10.4).
- Idle timeout 60 s (checkout runs several calls in series; raise to 120 s if checkout gets slow).
- `drop_invalid_header_fields = true`.
- Deletion protection off (the project must be destroyable).

### 2.2 Listener
- One listener `HTTP :80`. TLS is terminated at CloudFront, so there is no ACM certificate on the ALB. (If you ever call the ALB directly over the internet, add an `HTTPS :443` listener with an ACM certificate and a redirect on 80.)
- **Default action: fixed response `404`, `application/json`, body `{"detail":"Not Found"}`.** Anything not explicitly allowed below is rejected at the edge.

### 2.3 Target groups (one per public service)

Same settings for all seven:

| Setting | Value | Why |
|---|---|---|
| Target type | `ip` | Fargate `awsvpc` tasks register by IP |
| Protocol / port | `HTTP` / `8000` | every container listens on 8000 |
| VPC | `vpc-02cb2df1fcebb2cfe` | |
| Health check path | `/health` | every service has `GET /health` |
| Matcher | `200` | |
| Interval / timeout | 15 s / 5 s | |
| Healthy / unhealthy threshold | 2 / 3 | |
| Deregistration delay | 30 s | faster deploys than the 300 s default |
| Name | `ecom-sd-<short>-tg` (max 32 chars) | |

Short names: `product`, `search`, `user`, `cart`, `inventory`, `orders`, `checkout`. payment-service gets **no** target group.

---

## 3. Listener rules (allow-list)

ALB rules are evaluated by priority, lowest first. Each rule allows max 5 condition values in total, which is why some routes are split.

Every rule below also has the condition `http-header X-Origin-Verify = <secret>` once CloudFront exists (section 10.4). That counts as one value.

| Prio | Conditions | Action |
|---|---|---|
| 5 | path `/v1/orders/by-key*` | fixed 404 (internal, defense in depth) |
| 10 | method `GET`; path `/v1/product/search`, `/v1/product/search/*` | forward `search-tg` |
| 20 | method `GET`; path `/v1/product`, `/v1/product/*` | forward `product-tg` |
| 30 | method `POST`; path `/v1/user/register`, `/v1/user/login` | forward `user-tg` |
| 31 | method `GET`; path `/v1/user/me` | forward `user-tg` |
| 40 | path `/v1/cart`, `/v1/cart/*` (any method, see 8.5) | forward `cart-tg` |
| 50 | method `GET`; path `/v1/inventory` | forward `inventory-tg` |
| 60 | method `GET`; path `/v1/orders`, `/v1/orders/*` | forward `orders-tg` |
| 70 | method `POST`; path `/v1/checkout` | forward `checkout-tg` |
| default | | fixed 404 |

Why this matters:
- `POST/PATCH/DELETE /v1/product*` have **no auth in product-service** ([services/product-service/app/main.py](../services/product-service/app/main.py)). Only `GET` is routed, so nobody on the internet can change the catalogue.
- `POST /v1/orders`, `PATCH /v1/orders/{id}/status`, `PUT /v1/inventory/{id}`, `/v1/inventory/reserve|commit|release|sync` all fall to the default 404. They still require `X-Internal-Key` inside the service.
- Path patterns are case-sensitive and match the path only (query strings like `?ids=` are ignored), so `GET /v1/inventory?ids=a,b` matches rule 50.

---

## 4. Secrets Manager layout

The services read one `DATABASE_URL` each, plus `JWT_SECRET` / `INTERNAL_API_KEY`. ECS can inject a single JSON key of a secret with `valueFrom = "<secret-arn>:<json-key>::"`, so store ready-made URLs as keys.

| Secret | JSON keys |
|---|---|
| `ecom-sd/jwt-secret` | `JWT_SECRET` (64+ random chars) |
| `ecom-sd/internal-api-key` | `INTERNAL_API_KEY` (64+ random chars) |
| `ecom-sd/mysql` | `username`, `password`, `host`, `users_db_url`, `orders_db_url` |
| `ecom-sd/postgress` | `username`, `password`, `host`, `cart_db_url`, `payment_db_url`, `inventory_db_url` |
| `ecom-sd/mongo` | `username`, `password` (used once Mongo auth is on) |

URL formats (URL-encode the password if it has `@ : / ? #`):

```
mysql+pymysql://mysqldatabase:<pw>@<mysql-endpoint>:3306/users_db
mysql+pymysql://mysqldatabase:<pw>@<mysql-endpoint>:3306/orders_db
postgresql+psycopg://postgresdatabase:<pw>@<pg-endpoint>:5432/cart_db?sslmode=require
postgresql+psycopg://postgresdatabase:<pw>@<pg-endpoint>:5432/payment_db?sslmode=require
postgresql+psycopg://postgresdatabase:<pw>@<pg-endpoint>:5432/inventory_db?sslmode=require
```

Generate secrets:
```bash
openssl rand -base64 48 | tr -d '\n/+=' | cut -c1-64
```

Write one:
```bash
aws secretsmanager put-secret-value --region eu-north-1 \
  --secret-id ecom-sd/jwt-secret \
  --secret-string '{"JWT_SECRET":"<value>"}'
```

The execution role already has `secretsmanager:GetSecretValue` on all five ARNs; nothing else is needed (secrets use the AWS-managed KMS key).

Notes:
- RDS PostgreSQL 15+ sets `rds.force_ssl = 1`, so non-SSL connections are rejected. `sslmode=require` makes it explicit.
- RDS MySQL 8.4 uses `caching_sha2_password`. PyMySQL needs the `cryptography` package for that; confirm it is in the user-service and order-status-service `requirements.txt`, otherwise the first connection fails with `RuntimeError: 'cryptography' package is required`.

---

## 5. RDS: create the logical databases

The RDS instances exist, but local init scripts ([docker/mysql/init/01-create-databases.sql](../docker/mysql/init/01-create-databases.sql), [docker/postgres/init/01-create-databases.sql](../docker/postgres/init/01-create-databases.sql)) don't run on RDS. Tables are created by the services themselves (`Base.metadata.create_all` on startup), but the **databases** must exist first.

RDS is private (`publicly_accessible = false`, SG only allows the ECS SG), so run a one-off Fargate task inside the ECS SG.

MySQL:
```bash
aws ecs run-task --region eu-north-1 --cluster ecom-sd-cluster --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[<subnet-a>,<subnet-b>],securityGroups=[<ecs-sg-id>],assignPublicIp=ENABLED}" \
  --task-definition <a-temporary-task-def-with-image-mysql:8.4> \
  --overrides '{"containerOverrides":[{"name":"db-init","command":["sh","-c","mysql -h <mysql-endpoint> -u mysqldatabase -p\"$PW\" -e \"CREATE DATABASE IF NOT EXISTS users_db; CREATE DATABASE IF NOT EXISTS orders_db;\""],"environment":[{"name":"PW","value":"<pw>"}]}]}'
```

PostgreSQL (image `postgres:18`):
```sh
for db in cart_db payment_db inventory_db; do
  PGPASSWORD="$PW" psql "host=<pg-endpoint> user=postgresdatabase dbname=postgres sslmode=require" \
    -c "CREATE DATABASE $db"
done
```

Better than passing the password in `environment`: give the temporary task definition `secrets = [{ name = "PW", valueFrom = "<arn>:password::" }]`. Delete the temporary task definition afterwards (or keep it out of Terraform and deregister it).

Check the output in the task's CloudWatch log stream.

---

## 6. MongoDB on Fargate

Already defined in Terraform (`aws_ecs_service.mongo`):
- Image `mongo:7`, 0.5 vCPU / 1 GB, SG `ecom-sd-mongo-sg` (27017 from ECS SG).
- Service Connect `service` block: port name `mongo-27017-tcp`, alias `mongo:27017`. Clients use `MONGO_URL=mongodb://mongo:27017`.

Important details:
- **Storage is ephemeral.** A task restart wipes the data. product-service re-seeds on startup (`SEED_ON_STARTUP=true`), so the catalogue comes back, but any products created later are lost. For durability add EFS: an `aws_efs_file_system` + mount targets in each subnet, an SG allowing 2049 from the mongo SG, a task `volume { efs_volume_configuration { ... transit_encryption = "ENABLED" } }` and a mount point at `/data/db`. Keep `desired_count = 1` (two mongods must never share one data dir).
- **Startup order:** product-service and search-service connect lazily, but start mongo first so the product seed works on the first boot.
- **Auth is off.** It is only reachable from the ECS SG. To enable auth, set `MONGO_INITDB_ROOT_USERNAME/PASSWORD` from `ecom-sd/mongo` as `secrets` on the mongo container, and change `MONGO_URL` to `mongodb://<u>:<p>@mongo:27017/?authSource=admin`, injected as a secret, not plain env.

---

## 7. ECS Service Connect

Namespace: `aws_service_discovery_http_namespace.this` (`ecom-sd`). Every service joins it with `service_connect_configuration { enabled = true, namespace = ... }`.

- A service that **calls** others only needs `enabled + namespace` (client mode).
- A service that **is called** also needs a `service` block:

```hcl
service {
  port_name      = "<svc>-8000-tcp"   # must equal portMappings[].name in the task definition
  discovery_name = "<svc>"
  client_alias {
    port     = 8000
    dns_name = "<svc>"                # gives http://<svc>:8000
  }
}
```

Who needs a `service` block:

| Service | Called by | `service` block |
|---|---|---|
| mongo | product, search | yes (exists) |
| product-service | cart, inventory, checkout | **yes, missing today** |
| inventory-service | cart, checkout | yes |
| cart-service | checkout | yes |
| order-status-service | checkout | yes |
| payment-service | checkout | yes |
| user-service, search-service, checkout-service | nobody | no (client only) |

Ordering detail: Service Connect only resolves aliases for services that already existed when the calling task started. So deploy callees first (section 9). If you add a new alias later, force a new deployment of the callers (`aws ecs update-service --force-new-deployment`).

Service Connect adds an Envoy sidecar to each task. It uses some of the task's CPU/memory; 256 CPU / 512 MB is still enough for these services.

---

## 8. Per-service task definitions and services

### 8.1 Common task settings

| Setting | Value |
|---|---|
| `requires_compatibilities` | `FARGATE` |
| `network_mode` | `awsvpc` |
| `cpu` / `memory` | `256` / `512` |
| `runtime_platform` | `LINUX` / `X86_64` (build images for `linux/amd64`) |
| `execution_role_arn` | `ecom-sd-ecs-execution-role` (pull ECR, read secrets, write logs) |
| `task_role_arn` | `ecom-sd-ecs-task-role` (no permissions; the app calls no AWS APIs) |
| image | `898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/<svc>:<git-sha>` (repos are IMMUTABLE, so never `latest`) |
| port mapping | `8000/tcp`, name `<svc>-8000-tcp` |
| logs | `awslogs`, group `/ecs/ecom-sd/<svc>`, prefix `ecs`, retention 7 days |

### 8.2 Common service settings

| Setting | Value |
|---|---|
| `launch_type` | `FARGATE` |
| `desired_count` | 1 (2 for production-like HA) |
| subnets | `data.aws_subnets.default.ids` |
| `assign_public_ip` | `true` (default VPC has no NAT; tasks need a route out to ECR, Secrets Manager and CloudWatch) |
| security group | `ecom-sd-ecs-sg` |
| `deployment_circuit_breaker` | enable + rollback |
| `deployment_minimum_healthy_percent` / `maximum_percent` | 100 / 200 (rolling, zero downtime) |
| `health_check_grace_period_seconds` | 60 (only for services with a `load_balancer` block) |
| `load_balancer` | `target_group_arn`, `container_name = <svc>`, `container_port = 8000` |
| `depends_on` | the listener rule, so the TG is attached to the ALB before the service registers |

Public IPs on tasks are safe here: the ECS SG has no ingress from the internet, only from the ALB SG and itself.

### 8.3 Environment and secrets per service

`S:` = injected from Secrets Manager (`secrets` in the container definition). Plain values go in `environment`.

| Service | ALB TG | SC alias | Environment | Secrets |
|---|---|---|---|---|
| product-service | product | `product-service` | `MONGO_URL=mongodb://mongo:27017`, `SEED_ON_STARTUP=true` | – |
| search-service | search | – | `MONGO_URL=mongodb://mongo:27017` | – |
| user-service | user | – | – | `DATABASE_URL` ← mysql:`users_db_url`; `JWT_SECRET` ← jwt-secret:`JWT_SECRET` |
| cart-service | cart | `cart-service` | `PRODUCT_SERVICE_URL=http://product-service:8000`, `INVENTORY_SERVICE_URL=http://inventory-service:8000` | `DATABASE_URL` ← postgress:`cart_db_url`; `JWT_SECRET` |
| payment-service | – | `payment-service` | – | `DATABASE_URL` ← postgress:`payment_db_url`; `JWT_SECRET` |
| order-status-service | orders | `order-status-service` | – | `DATABASE_URL` ← mysql:`orders_db_url`; `JWT_SECRET`; `INTERNAL_API_KEY` |
| inventory-service | inventory | `inventory-service` | `PRODUCT_SERVICE_URL=http://product-service:8000` | `DATABASE_URL` ← postgress:`inventory_db_url`; `INTERNAL_API_KEY` |
| checkout-service | checkout | – | `CART_SERVICE_URL=http://cart-service:8000`, `PRODUCT_SERVICE_URL=http://product-service:8000`, `INVENTORY_SERVICE_URL=http://inventory-service:8000`, `ORDER_STATUS_SERVICE_URL=http://order-status-service:8000`, `PAYMENT_SERVICE_URL=http://payment-service:8000` | `JWT_SECRET`; `INTERNAL_API_KEY` |

Background loops (inventory hold sweeper, order-status fulfilment timer) run inside the app process. With `desired_count > 1` they run in every task; that is safe only because the SQL updates are conditional/atomic. Keep 1 task each until that is verified.

### 8.4 Terraform for the seven remaining services

Replace the hand-written product-service task/service with one `for_each` block (import the existing ones under the new addresses with `terraform state mv`).

```hcl
locals {
  ecr   = "898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd"
  sec   = { for k, s in aws_secretsmanager_secret.this : k => s.arn }

  app = {
    "product-service" = {
      tag = "<sha>", tg = "product", alias = true
      env = { MONGO_URL = "mongodb://mongo:27017", SEED_ON_STARTUP = "true" }
      secrets = {}
    }
    "search-service" = {
      tag = "<sha>", tg = "search", alias = false
      env = { MONGO_URL = "mongodb://mongo:27017" }
      secrets = {}
    }
    "user-service" = {
      tag = "<sha>", tg = "user", alias = false
      env = {}
      secrets = {
        DATABASE_URL = "${local.sec.mysql}:users_db_url::"
        JWT_SECRET   = "${local.sec.jwt}:JWT_SECRET::"
      }
    }
    "cart-service" = {
      tag = "<sha>", tg = "cart", alias = true
      env = {
        PRODUCT_SERVICE_URL   = "http://product-service:8000"
        INVENTORY_SERVICE_URL = "http://inventory-service:8000"
      }
      secrets = {
        DATABASE_URL = "${local.sec.postgres}:cart_db_url::"
        JWT_SECRET   = "${local.sec.jwt}:JWT_SECRET::"
      }
    }
    "payment-service" = {
      tag = "<sha>", tg = null, alias = true
      env = {}
      secrets = {
        DATABASE_URL = "${local.sec.postgres}:payment_db_url::"
        JWT_SECRET   = "${local.sec.jwt}:JWT_SECRET::"
      }
    }
    "order-status-service" = {
      tag = "<sha>", tg = "orders", alias = true
      env = {}
      secrets = {
        DATABASE_URL     = "${local.sec.mysql}:orders_db_url::"
        JWT_SECRET       = "${local.sec.jwt}:JWT_SECRET::"
        INTERNAL_API_KEY = "${local.sec.internal_api_key}:INTERNAL_API_KEY::"
      }
    }
    "inventory-service" = {
      tag = "<sha>", tg = "inventory", alias = true
      env = { PRODUCT_SERVICE_URL = "http://product-service:8000" }
      secrets = {
        DATABASE_URL     = "${local.sec.postgres}:inventory_db_url::"
        INTERNAL_API_KEY = "${local.sec.internal_api_key}:INTERNAL_API_KEY::"
      }
    }
    "checkout-service" = {
      tag = "<sha>", tg = "checkout", alias = false
      env = {
        CART_SERVICE_URL         = "http://cart-service:8000"
        PRODUCT_SERVICE_URL      = "http://product-service:8000"
        INVENTORY_SERVICE_URL    = "http://inventory-service:8000"
        ORDER_STATUS_SERVICE_URL = "http://order-status-service:8000"
        PAYMENT_SERVICE_URL      = "http://payment-service:8000"
      }
      secrets = {
        JWT_SECRET       = "${local.sec.jwt}:JWT_SECRET::"
        INTERNAL_API_KEY = "${local.sec.internal_api_key}:INTERNAL_API_KEY::"
      }
    }
  }
}

resource "aws_cloudwatch_log_group" "app" {
  for_each          = local.app
  name              = "/ecs/ecom-sd/${each.key}"
  retention_in_days = 7
  tags              = { Project = "ecom-sd" }
}

resource "aws_ecs_task_definition" "app" {
  for_each                 = local.app
  family                   = "ecom-sd-${each.key}"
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

  container_definitions = jsonencode([{
    name         = each.key
    image        = "${local.ecr}/${each.key}:${each.value.tag}"
    essential    = true
    portMappings = [{ containerPort = 8000, protocol = "tcp", name = "${each.key}-8000-tcp" }]
    environment  = [for k, v in each.value.env : { name = k, value = v }]
    secrets      = [for k, v in each.value.secrets : { name = k, valueFrom = v }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app[each.key].name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "ecs"
      }
    }
  }])

  tags = { Project = "ecom-sd" }
}

resource "aws_ecs_service" "app" {
  for_each        = local.app
  name            = each.key
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.app[each.key].arn
  desired_count   = 1
  launch_type     = "FARGATE"

  enable_ecs_managed_tags            = true
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = each.value.tg == null ? null : 60

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true
  }

  dynamic "load_balancer" {
    for_each = each.value.tg == null ? [] : [each.value.tg]
    content {
      target_group_arn = aws_lb_target_group.app[load_balancer.value].arn
      container_name   = each.key
      container_port   = 8000
    }
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    dynamic "service" {
      for_each = each.value.alias ? [1] : []
      content {
        port_name      = "${each.key}-8000-tcp"
        discovery_name = each.key
        client_alias {
          port     = 8000
          dns_name = each.key
        }
      }
    }
  }

  depends_on = [aws_lb_listener.http, aws_ecs_service.mongo]
  tags       = { Project = "ecom-sd" }
}
```

### 8.5 Terraform for the ALB

```hcl
resource "random_password" "origin_verify" {
  length  = 48
  special = false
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

locals {
  tgs = toset(["product", "search", "user", "cart", "inventory", "orders", "checkout"])
}

resource "aws_lb_target_group" "app" {
  for_each             = local.tgs
  name                 = "ecom-sd-${each.key}-tg"
  port                 = 8000
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = data.aws_vpc.existing.id
  deregistration_delay = 30

  health_check {
    path                = "/health"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = { Project = "ecom-sd" }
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

locals {
  rules = {
    block_by_key = { prio = 5,  tg = null,        methods = null,                             paths = ["/v1/orders/by-key*"] }
    search       = { prio = 10, tg = "search",    methods = ["GET"],                          paths = ["/v1/product/search", "/v1/product/search/*"] }
    product      = { prio = 20, tg = "product",   methods = ["GET"],                          paths = ["/v1/product", "/v1/product/*"] }
    user_post    = { prio = 30, tg = "user",      methods = ["POST"],                         paths = ["/v1/user/register", "/v1/user/login"] }
    user_get     = { prio = 31, tg = "user",      methods = ["GET"],                          paths = ["/v1/user/me"] }
    cart         = { prio = 40, tg = "cart",      methods = null,                             paths = ["/v1/cart", "/v1/cart/*"] }
    inventory    = { prio = 50, tg = "inventory", methods = ["GET"],                          paths = ["/v1/inventory"] }
    orders       = { prio = 60, tg = "orders",    methods = ["GET"],                          paths = ["/v1/orders", "/v1/orders/*"] }
    checkout     = { prio = 70, tg = "checkout",  methods = ["POST"],                         paths = ["/v1/checkout"] }
  }
}

resource "aws_lb_listener_rule" "app" {
  for_each     = local.rules
  listener_arn = aws_lb_listener.http.arn
  priority     = each.value.prio

  condition {
    path_pattern { values = each.value.paths }
  }

  dynamic "condition" {
    for_each = each.value.methods == null ? [] : [1]
    content {
      http_request_method { values = each.value.methods }
    }
  }

  # Only CloudFront knows this header value. Add once CloudFront exists.
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [random_password.origin_verify.result]
    }
  }

  dynamic "action" {
    for_each = each.value.tg == null ? [] : [1]
    content {
      type             = "forward"
      target_group_arn = aws_lb_target_group.app[each.value.tg].arn
    }
  }

  dynamic "action" {
    for_each = each.value.tg == null ? [1] : []
    content {
      type = "fixed-response"
      fixed_response {
        content_type = "application/json"
        message_body = "{\"detail\":\"Not Found\"}"
        status_code  = "404"
      }
    }
  }

  tags = { Project = "ecom-sd" }
}
```

Condition-value limit (5 per rule): cart with 4 methods + paths + header would exceed it, so cart has no method condition. cart-service only defines GET/POST/PATCH/DELETE; other methods get 405 from FastAPI.

`random_password` needs the `hashicorp/random` provider in `required_providers`.

---

## 9. Build, push and deploy order

### 9.1 Build and push (on an Apple Silicon Mac)

Fargate is `X86_64`, so build for `linux/amd64`, otherwise tasks fail with `exec format error`.

```bash
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
REG=898123864521.dkr.ecr.eu-north-1.amazonaws.com
TAG=$(git rev-parse --short HEAD)

aws ecr get-login-password --region eu-north-1 | docker login --username AWS --password-stdin $REG

for s in product-service search-service user-service cart-service checkout-service \
         payment-service order-status-service inventory-service; do
  docker buildx build --platform linux/amd64 -t $REG/ecom-sd/$s:$TAG --push services/$s
done
```

Tags are immutable: a second push of the same tag fails. Commit, then build with the new SHA. Put that SHA in `local.app[*].tag` and `terraform apply`.

### 9.2 Order

1. Secrets filled (section 4), databases created (section 5).
2. `mongo` service running and healthy.
3. `product-service` (with its new Service Connect alias). Wait until its seed log line appears.
4. `search-service`, `user-service`.
5. `inventory-service` (syncs stock from product-service on startup), `payment-service`, `order-status-service`.
6. `cart-service`.
7. `checkout-service` (last, so all its aliases already exist).
8. ALB, target groups, listener and rules. (With Terraform the `depends_on` takes care of this; the TGs must exist before services with a `load_balancer` block.)

Check each step:
```bash
aws ecs describe-services --region eu-north-1 --cluster ecom-sd-cluster \
  --services <svc> --query 'services[0].{run:runningCount,want:desiredCount,events:events[:3].message}'
aws elbv2 describe-target-health --region eu-north-1 --target-group-arn <tg-arn>
aws logs tail /ecs/ecom-sd/<svc> --region eu-north-1 --since 10m --follow
```

### 9.3 Deploying a new version
1. Commit, build, push with the new SHA.
2. Update the tag in Terraform, `terraform apply`. ECS registers a new task definition revision and does a rolling deploy: start new task → passes TG health check → old task drained (30 s) → stopped.
3. If the new task keeps failing, the circuit breaker rolls back to the previous revision automatically.

---

## 10. Frontend: S3 + CloudFront in front of the ALB

### 10.1 S3
- Bucket `ecom-sd-frontend-<account-id>`, Block Public Access on (all four), SSE-S3, `force_destroy = true` (so `terraform destroy` works).
- Bucket policy: allow `s3:GetObject` only for principal `cloudfront.amazonaws.com` with condition `AWS:SourceArn = <distribution-arn>` (Origin Access Control).
- Upload: `cd frontend && npm ci && npm run build && aws s3 sync dist/ s3://<bucket>/ --delete`.
- Cache headers: `index.html` → `no-cache`; hashed `assets/*` → `max-age=31536000, immutable`.

### 10.2 CloudFront distribution
Origins:
1. `s3` – S3 REST endpoint with an OAC (`signing_behavior = always`, `sigv4`).
2. `alb` – ALB DNS name, `origin_protocol_policy = http-only`, port 80, custom header `X-Origin-Verify: <random_password>`, read timeout 60 s.

Behaviors:

| Path | Origin | Methods | Cache policy | Origin request policy |
|---|---|---|---|---|
| `/v1/*` | alb | all 7 (`GET HEAD OPTIONS PUT POST PATCH DELETE`) | `Managed-CachingDisabled` | `Managed-AllViewerExceptHostHeader` (passes `Authorization`, query strings, body) |
| default `*` | s3 | `GET HEAD` | `Managed-CachingOptimized` | none |

Viewer protocol policy: `redirect-to-https` on both. Default root object `index.html`. Price class `PriceClass_100`.

### 10.3 SPA routing without breaking API 404s
Don't use distribution-wide custom error responses (403/404 → `/index.html`). They also apply to the `/v1/*` behavior, so a real API 404 ("Product not found") would come back as HTML with status 200.

Instead attach a CloudFront Function (viewer-request) to the **default behavior only**:

```js
function handler(event) {
  var req = event.request;
  // Paths without a file extension are React routes.
  if (!req.uri.includes('.')) {
    req.uri = '/index.html';
  }
  return req;
}
```

### 10.4 Lock the ALB to CloudFront
1. ALB SG ingress: replace `0.0.0.0/0` with the managed prefix list `com.amazonaws.global.cloudfront.origin-facing` (`data "aws_ec2_managed_prefix_list"`). Port 80.
2. Every listener rule requires `X-Origin-Verify` (section 8.5). Other CloudFront distributions (anyone's) pass the SG but not the header → default 404.

Because the frontend uses relative URLs (`fetch('/v1/...')`), the browser only ever talks to the CloudFront domain. No CORS configuration is needed.

---

## 11. Security summary (who can reach what)

| From → To | Allowed by |
|---|---|
| Internet → CloudFront | HTTPS only (redirect) |
| CloudFront → S3 | OAC + bucket policy with SourceArn |
| CloudFront → ALB :80 | ALB SG prefix list + `X-Origin-Verify` header |
| ALB → tasks :8000 | `ecs_from_alb` rule; only allow-listed method/path pairs |
| task → task :8000 | `ecs_from_ecs` rule; internal routes also need `X-Internal-Key` |
| tasks → mongo :27017 | mongo SG from ECS SG |
| tasks → RDS :3306 / :5432 | mysql / postgres SG from ECS SG; RDS not public; storage encrypted |
| tasks → ECR / Secrets / Logs | public IP + execution role |
| user auth | JWT (`JWT_SECRET` shared by user, cart, payment, order-status, checkout) |

Known gaps to close later: Mongo without auth or persistence, ALB on HTTP inside AWS (CloudFront → ALB hop is unencrypted), single-AZ RDS, no WAF, product write endpoints have no auth (only blocked at the ALB).

---

## 12. End-to-end test on AWS

```bash
CF=https://<distribution>.cloudfront.net

curl -s "$CF/v1/product/search?q=phone" | head -c 300
curl -s "$CF/v1/product/<product_id>"
curl -s "$CF/v1/inventory?ids=<product_id>"

curl -s -X POST "$CF/v1/user/register" -H 'content-type: application/json' \
  -d '{"name":"Test","email":"t@example.com","password":"Passw0rd!"}'
TOKEN=$(curl -s -X POST "$CF/v1/user/login" -H 'content-type: application/json' \
  -d '{"email":"t@example.com","password":"Passw0rd!"}' | jq -r .access_token)

curl -s -X POST "$CF/v1/cart/add" -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"product_id":"<product_id>","qty":1}'
curl -s -X POST "$CF/v1/checkout" -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '<same body the frontend sends>'
curl -s "$CF/v1/orders" -H "authorization: Bearer $TOKEN"
```

Negative checks (must all be 404 from the ALB):
```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST   "$CF/v1/inventory/reserve"
curl -s -o /dev/null -w '%{http_code}\n' -X POST   "$CF/v1/orders"
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE "$CF/v1/product/<id>"
curl -s -o /dev/null -w '%{http_code}\n'           "$CF/v1/payment/<order_id>"
curl -s -o /dev/null -w '%{http_code}\n' "http://<alb-dns>/v1/product/search"   # no header
```

Then click through the UI: search → product → add to cart → checkout → order status moves through its steps.

---

## 13. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Task stops with `CannotPullContainerError` | no public IP / no route out, wrong tag, or image built for arm64 |
| `ResourceInitializationError: unable to pull secrets` | secret ARN/JSON key wrong, or the key doesn't exist in the secret value |
| `exec format error` | image not built with `--platform linux/amd64` |
| TG target `unhealthy`, `Health checks failed` | app crashed on startup (check logs), or ECS SG missing `ecs_from_alb` |
| 502 from ALB | target closed connection: app crashing, or uvicorn not on `0.0.0.0:8000` |
| 504 from ALB | checkout slower than idle timeout, or a downstream alias not resolving |
| `Name or service not known: product-service` | callee has no Service Connect `service` block, or caller started before it; force a new deployment of the caller |
| `Unknown database 'orders_db'` | section 5 not done |
| `no pg_hba.conf entry ... no encryption` | missing SSL; add `sslmode=require` |
| `'cryptography' package is required` | add `cryptography` to the MySQL services' requirements |
| Products disappear after mongo restart | ephemeral storage; add EFS (section 6) |
| API 404 returns HTML | CloudFront custom error responses in use; use the function in 10.3 |

---

## 14. Cost and teardown

Rough always-on cost: ALB ~ $18/month, 9 Fargate tasks (0.25 vCPU/0.5 GB, mongo 0.5/1) ~ $70/month, 2 × `db.t4g.micro` RDS ~ $25/month, public IPv4 per task ~ $3.6/month each, CloudFront/S3/logs/secrets small. Scale services to 0 (`desired_count = 0`) when not testing.

Teardown: empty the S3 bucket and ECR repos (or set `force_delete`), `terraform destroy`, then search by tag `Project = ecom-sd` for leftovers (log groups created by `awslogs-create-group`, RDS snapshots, temporary db-init task definitions). The VPC stays.

---

## 15. AWS Console: exact click paths

Region selector (top right) = **Europe (Stockholm) eu-north-1** for every step. On every create screen add tag `Project` = `ecom-sd`. After each part works: write Terraform, `terraform import`, `terraform plan` = no changes.

### 15.1 Fill the secrets

Secrets already exist with values. First **Retrieve secret value** and check current keys; only add the missing `*_db_url` / `JWT_SECRET` / `INTERNAL_API_KEY` keys, don't overwrite passwords. Confirm `ecom-sd/mysql` username = `mysqldatabase` (open item in memory.md).
**Secrets Manager → Secrets →** `ecom-sd/jwt-secret` **→ Overview tab → Retrieve secret value → Edit → Key/value tab**
- Key `JWT_SECRET`, value = random 64 chars → **Save**.

Repeat:
| Secret | Keys to add |
|---|---|
| `ecom-sd/internal-api-key` | `INTERNAL_API_KEY` |
| `ecom-sd/mysql` | `username`=`mysqldatabase`, `password`, `host`=RDS endpoint, `users_db_url`, `orders_db_url` |
| `ecom-sd/postgress` | `username`=`postgresdatabase`, `password`, `host`, `cart_db_url`, `payment_db_url`, `inventory_db_url` |
| `ecom-sd/mongo` | `username`, `password` |

RDS endpoint: **RDS → Databases → `ecom-sd-mysql` → Connectivity & security → Endpoint** (same for `ecom-sd-postgres`). URL formats: section 4.

Copy each secret's **Secret ARN** (Overview tab), you need it for task definitions.

If the RDS password is unknown: **RDS → Databases → select DB → Modify → Settings → Master password** = the value in the secret → **Continue → Apply immediately → Modify DB instance**.

### 15.2 Push images
CLI only (section 9.1). Images already pushed as `:v1`; new builds need a new tag (repos IMMUTABLE). Check: **ECR → Private registry → Repositories → `ecom-sd/<svc>` → Images** shows the SHA tag. Click the tag → copy **URI**.

### 15.3 Create the 5 databases (one-off task)

**Already done** (per [memory.md](../memory.md): `users_db`, `orders_db`, `cart_db`, `payment_db`, `inventory_db` exist). Skip to 15.4; steps kept for rebuilds.

**A. Task definition: ECS → Task definitions → Create new task definition → Create new task definition**
- Task definition family: `ecom-sd-db-init`
- Launch type: **AWS Fargate**; OS/Architecture: **Linux/X86_64**; CPU `.25 vCPU`, Memory `.5 GB`
- Task role: none; Task execution role: `ecom-sd-ecs-execution-role`
- Container 1: Name `mysql-init`, Image URI `mysql:8.4`, Essential **Yes**, remove the port mapping
  - **Environment variables → Add environment variable**: Key `PW`, Value type **ValueFrom**, Value `<mysql-secret-arn>:password::`
  - **Docker configuration → Command**: `sh,-c,mysql -h <mysql-endpoint> -u mysqldatabase -p"$PW" -e "CREATE DATABASE IF NOT EXISTS users_db; CREATE DATABASE IF NOT EXISTS orders_db;"`
  - Log collection: on (default `awslogs`)
- **Create**.

Make a second task definition `ecom-sd-db-init-pg`: image `postgres:18`, `PW` from `<postgres-secret-arn>:password::`, command:
`sh,-c,for d in cart_db payment_db inventory_db; do PGPASSWORD="$PW" psql "host=<pg-endpoint> user=postgresdatabase dbname=postgres sslmode=require" -c "CREATE DATABASE $d"; done`

**B. Run: ECS → Clusters → `ecom-sd-cluster` → Tasks tab → Run new task**
- Compute options: **Launch type** → FARGATE, Platform version LATEST
- Application type: **Task**; Family `ecom-sd-db-init`, Revision latest
- **Networking**: VPC `vpc-02cb2df1fcebb2cfe`, all subnets, **Use an existing security group** → only `ecom-sd-ecs-sg` (remove default), Public IP **ON**
- **Create**.

**C. Check:** click the task → **Logs** tab; no error = done. Status goes to STOPPED, exit code 0. Repeat with `ecom-sd-db-init-pg`.

**D. Clean up:** **Task definitions → `ecom-sd-db-init` → select revision → Actions → Deregister**, then **Delete**. Same for `-pg`.

### 15.4 Target groups (7×)
**EC2 → Load Balancing → Target Groups → Create target group**
- Step 1:
  - Target type: **IP addresses**
  - Name: `ecom-sd-product-tg`
  - Protocol : Port: **HTTP : 8000**; IP address type IPv4
  - VPC: `vpc-02cb2df1fcebb2cfe`; Protocol version **HTTP1**
  - Health checks: protocol HTTP, path `/health`
  - **Advanced health check settings**: Healthy threshold `2`, Unhealthy `3`, Timeout `5`, Interval `15`, Success codes `200`
  - Tags: `Project=ecom-sd` → **Next**
- Step 2 (Register targets): register nothing (ECS does it) → **Create target group**.
- After create: open TG → **Attributes tab → Edit** → Deregistration delay `30` → **Save changes**.

Repeat for `search`, `user`, `cart`, `inventory`, `orders`, `checkout`. No TG for payment.

### 15.5 Application Load Balancer
**EC2 → Load Balancing → Load Balancers → Create load balancer → Application Load Balancer → Create**
- Name `ecom-sd-alb`; Scheme **Internet-facing**; IP address type **IPv4**
- Network mapping: VPC `vpc-02cb2df1fcebb2cfe`; tick **all AZs**, pick the subnet in each
- Security groups: remove `default`, select `ecom-sd-alb-sg`
- Listeners and routing: Protocol **HTTP**, Port **80**, Default action **Forward to** `ecom-sd-product-tg` (temporary; changed below)
- Tags → **Create load balancer**. Wait for State **Active**. Copy **DNS name**.

Attributes: **ALB → Attributes tab → Edit**: Idle timeout `60`, **Drop invalid header fields** ON, Deletion protection OFF → **Save changes**.

Default action → 404: **ALB → Listeners and rules tab → HTTP:80 → Actions → Edit listener → Default action: Return fixed response** → Response code `404`, Content type `application/json`, Response body `{"detail":"Not Found"}` → **Save changes**.

### 15.6 Listener rules
**ALB → Listeners and rules → HTTP:80 → Manage rules → Add rule** (or open the listener → **Rules** tab → **Add rule**).

For each rule:
1. Name e.g. `search` → **Next**
2. **Add condition** → choose type → **Confirm** (repeat for each condition)
3. **Next** → Actions: **Forward to target groups** (pick TG) or **Return fixed response** → **Next**
4. Priority (number below) → **Next → Create**

| Name | Prio | Conditions | Action |
|---|---|---|---|
| block-by-key | 5 | Path = `/v1/orders/by-key*` | Fixed 404 json |
| search | 10 | HTTP request method = `GET`; Path = `/v1/product/search` **Add value** `/v1/product/search/*` | → search-tg |
| product | 20 | Method `GET`; Path `/v1/product`, `/v1/product/*` | → product-tg |
| user-post | 30 | Method `POST`; Path `/v1/user/register`, `/v1/user/login` | → user-tg |
| user-get | 31 | Method `GET`; Path `/v1/user/me` | → user-tg |
| cart | 40 | Path `/v1/cart`, `/v1/cart/*` | → cart-tg |
| inventory | 50 | Method `GET`; Path `/v1/inventory` | → inventory-tg |
| orders | 60 | Method `GET`; Path `/v1/orders`, `/v1/orders/*` | → orders-tg |
| checkout | 70 | Method `POST`; Path `/v1/checkout` | → checkout-tg |

Add the `X-Origin-Verify` HTTP header condition later (15.12), after CloudFront exists, otherwise direct ALB testing stops working.

### 15.7 Task definitions (one per service)
**First create the log group** (execution role cannot create it): **CloudWatch → Logs → Log groups → Create log group** → name `/ecs/ecom-sd/<svc>`, retention `1 week`, tag `Project=ecom-sd` → **Create**.

**ECS → Task definitions → Create new task definition → Create new task definition**

Infrastructure:
- Family `ecom-sd-<svc>` (e.g. `ecom-sd-cart-service`)
- Launch type **AWS Fargate**; **Linux/X86_64**; Network mode `awsvpc` (fixed)
- CPU `.25 vCPU`, Memory `.5 GB`
- Task role `ecom-sd-ecs-task-role`; Task execution role `ecom-sd-ecs-execution-role`

Container 1:
- Name `<svc>` (exactly, e.g. `cart-service`); Image URI from 15.2 (`...:<sha>`); Essential **Yes**
- Port mappings: Container port `8000`, Protocol `TCP`, **Port name `<svc>-8000-tcp`**, App protocol **HTTP** (FastAPI only; Mongo must stay **None**)
- **Environment variables → Add environment variable** per row of section 8.3:
  - Plain: Value type **Value**
  - Secret: Value type **ValueFrom**, Value `<secret-arn>:<json-key>::` (e.g. `arn:aws:secretsmanager:eu-north-1:898123864521:secret:ecom-sd/postgress-AbCdEf:cart_db_url::`)
- Logging: **Use log collection** on, Amazon CloudWatch; edit `awslogs-group` to `/ecs/ecom-sd/<svc>`
- **Create**.

Do it for all 8 (product-service exists: open it → **Create new revision** only if env changes).

Env quick reference (from 8.3):
| svc | Value | ValueFrom |
|---|---|---|
| product | `MONGO_URL=mongodb://mongo:27017`, `SEED_ON_STARTUP=true` | – |
| search | `MONGO_URL=mongodb://mongo:27017` | – |
| user | – | `DATABASE_URL`→mysql `users_db_url`, `JWT_SECRET`→jwt `JWT_SECRET` |
| cart | `PRODUCT_SERVICE_URL=http://product-service:8000`, `INVENTORY_SERVICE_URL=http://inventory-service:8000` | `DATABASE_URL`→postgress `cart_db_url`, `JWT_SECRET` |
| payment | – | `DATABASE_URL`→postgress `payment_db_url`, `JWT_SECRET` |
| order-status | – | `DATABASE_URL`→mysql `orders_db_url`, `JWT_SECRET`, `INTERNAL_API_KEY` |
| inventory | `PRODUCT_SERVICE_URL=http://product-service:8000` | `DATABASE_URL`→postgress `inventory_db_url`, `INTERNAL_API_KEY` |
| checkout | 5 `*_SERVICE_URL`s (section 8.3) | `JWT_SECRET`, `INTERNAL_API_KEY` |

### 15.8 Fix product-service Service Connect (existing service)
Service Connect mode/protocol cannot be changed on an existing service (memory.md lesson 3), and adding an ALB may be greyed out. Expect to **recreate**: **Services → `product-service` → Delete service → Force delete**, then create it with 15.9 (Client and server + ALB). Try update first:

**ECS → Clusters → `ecom-sd-cluster` → Services → `product-service` → Update service**
- **Service Connect** section: **Use Service Connect** on → **Client and server**
- Namespace `ecom-sd`
- **Add port mappings and applications**: Port alias `product-service-8000-tcp`, Discovery `product-service`, DNS `product-service`, Port `8000`
- **Load balancing**: **Use load balancing** → Application Load Balancer → **Use an existing load balancer** `ecom-sd-alb` → container `product-service 8000:8000` → **Use an existing listener** `80:HTTP` → **Use an existing target group** `ecom-sd-product-tg` (the rule from 15.6 stays as is); Health check grace period `60`
- **Update**.

Note: the console may not allow adding a load balancer to an existing service. If greyed out: delete the service (**Delete service → Force delete**) and create it new with 15.9.

### 15.9 Create each service
**ECS → Clusters → `ecom-sd-cluster` → Services tab → Create**

- **Environment**: Compute options **Launch type**, FARGATE, LATEST
- **Deployment configuration**: Application type **Service**; Family `ecom-sd-<svc>`, latest revision; Service name `<svc>`; Service type **Replica**; Desired tasks `1`
  - Availability Zone rebalancing on
  - **Deployment options**: Rolling update, Min `100`%, Max `200`%
  - **Deployment failure detection**: tick **Use the Amazon ECS deployment circuit breaker** + **Rollback on failures**
- **Service Connect**: on
  - Called by others (product, inventory, cart, order-status, payment): **Client and server**, namespace `ecom-sd`, **Add port mappings and applications** → Port alias `<svc>-8000-tcp`, Discovery `<svc>`, DNS `<svc>`, Port `8000`
  - Others (search, user, checkout): **Client side only**, namespace `ecom-sd`
  - Log collection on (same log group)
- **Networking**: VPC `vpc-02cb2df1fcebb2cfe`, all subnets, **Use an existing security group** → only `ecom-sd-ecs-sg`, Public IP **Turned on**
- **Load balancing** (not for payment): **Use load balancing** → Application Load Balancer → **Use an existing load balancer** `ecom-sd-alb` → Container `<svc> 8000:8000` → Health check grace period `60` → **Use an existing listener** `80:HTTP` → **Use an existing target group** `ecom-sd-<short>-tg`
- Tags: `Project=ecom-sd`; tick **Turn on Amazon ECS managed tags**
- **Create**.

Order: product (15.8) → search → user → inventory → payment → order-status → cart → checkout.

Check each: **Service → Deployments tab** = Completed, **Tasks tab** = 1 RUNNING, **Logs tab** no errors; **EC2 → Target Groups → `<tg>` → Targets tab** = 1 healthy.

If a caller logs `Name or service not known`: **Service → Update service → tick Force new deployment → Update**.

### 15.10 Test the ALB directly
Browser: `http://<alb-dns>/v1/product/search?q=phone` → JSON. `http://<alb-dns>/v1/payment/x` → 404. Run the rest of section 12 with `CF=http://<alb-dns>`.

### 15.11 Frontend: S3 + CloudFront
**A. Bucket: S3 → Buckets → Create bucket**
- Type General purpose; name `ecom-sd-frontend-898123864521`
- Object Ownership **ACLs disabled**; **Block all public access** ticked
- Versioning off; Encryption **SSE-S3** → **Create bucket**.

**B. Upload:** `cd frontend && npm ci && npm run build`, then **bucket → Upload → Add files / Add folder** → contents of `frontend/dist` (not the `dist` folder itself) → **Upload**. (CLI `aws s3 sync dist/ s3://<bucket>/ --delete` is easier.)

**C. CloudFront Function: CloudFront → Functions → Create function**
- Name `ecom-sd-spa-rewrite`, Runtime cloudfront-js-2.0 → **Create**
- **Build tab**: paste code from 10.3 → **Save changes** → **Publish tab → Publish function**.

**D. Distribution: CloudFront → Distributions → Create distribution** (if the new wizard shows "plan", pick **Pay as you go / Free**)
- Origin domain: pick the S3 bucket; Origin access **Origin access control settings (recommended)** → **Create new OAC** (defaults, Sign requests) → **Create**
- Default cache behavior: Viewer protocol **Redirect HTTP to HTTPS**; Allowed methods GET, HEAD; Cache policy **CachingOptimized**
- **Function associations**: Viewer request → CloudFront Functions → `ecom-sd-spa-rewrite`
- WAF: **Do not enable**; Price class **Use only North America and Europe**; Default root object `index.html`
- **Create distribution**.
- Yellow banner → **Copy policy** → **Go to S3 bucket permissions → Bucket policy → Edit** → paste → **Save changes**.

**E. ALB origin: Distribution → Origins tab → Create origin**
- Origin domain: `<alb-dns>` (pick from list under Elastic Load Balancer)
- Protocol **HTTP only**, port 80
- **Add custom header**: `X-Origin-Verify` = random 48 chars (keep it, used in 15.12)
- Response timeout `60` → **Create origin**.

**F. API behavior: Distribution → Behaviors tab → Create behavior**
- Path pattern `/v1/*`; Origin = ALB origin
- Viewer protocol **Redirect HTTP to HTTPS**
- Allowed methods **GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE**
- Cache policy **CachingDisabled**; Origin request policy **AllViewerExceptHostHeader**
- No function association → **Create behavior**.

Do **not** add anything in **Error pages** tab.

Wait for **Last modified** = date (not Deploying). Open `https://<xxx>.cloudfront.net`.

### 15.12 Lock the ALB to CloudFront
**A. SG: EC2 → Security Groups → `ecom-sd-alb-sg` → Inbound rules → Edit inbound rules**
- Delete the `0.0.0.0/0` rule
- **Add rule**: Type HTTP, Port 80, Source **Custom** → type `com.amazonaws.global.cloudfront.origin-facing` → pick the prefix list `pl-...` → **Save rules**.
- If it fails with "rules per security group exceeded": the list counts as ~55 rules; request quota increase (**Service Quotas → Amazon VPC → Inbound or outbound rules per security group**) or rely on the header only.

**B. Header on every rule: EC2 → Load Balancers → `ecom-sd-alb` → Listeners and rules → HTTP:80 → Rules tab**
- Select a rule → **Actions → Edit rule** → **Add condition → HTTP header**: Name `X-Origin-Verify`, Value = same secret as 15.11 E → **Confirm → Save changes**.
- Repeat for all 9 rules.

Test: `http://<alb-dns>/v1/product/search` → 404 (or timeout); `https://<cf>/v1/product/search` → JSON.

### 15.13 Full test
Section 12 with `CF=https://<cf>.cloudfront.net`, then click through the UI.

### 15.14 Console teardown order (if not using Terraform)
1. CloudFront: **Distribution → Disable** → wait → **Delete**; delete function and OAC.
2. S3: **Empty** → **Delete**.
3. ECS: each service **Update → Desired 0**, then **Delete service**; deregister + delete task definitions; delete cluster; **Cloud Map → Namespaces → `ecom-sd` → Delete**.
4. EC2: delete ALB, then the 7 target groups.
5. RDS: **Actions → Delete**, untick final snapshot, tick acknowledgement.
6. ECR: delete repos (tick force). Secrets Manager: **Actions → Delete secret** (min 7 days wait). CloudWatch: delete `/ecs/ecom-sd/*` log groups.
7. Security groups (app ones first, ALB last) and IAM roles.
8. **Resource Groups & Tag Editor → Tag Editor** → Regions all, Resource types all, tag `Project=ecom-sd` → **Search** → nothing left. VPC untouched.
