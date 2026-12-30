# AWS Runbook: from Target Groups to the end

Starting point (from [memory.md](../memory.md)): ECR + `:v1` images, SGs, secrets, IAM, RDS (all 5 DBs), cluster, namespace `ecom-sd`, `mongo` service and `product-service` (client-only Service Connect, no ALB) are done. `terraform plan` = No changes.

Rules for every step:
- Region **Europe (Stockholm) eu-north-1**.
- Tag `Project` = `ecom-sd` on every create screen.
- Before any CLI: `unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy`
- After each step: Terraform block → `terraform -chdir=infra import ...` → `terraform -chdir=infra fmt && terraform -chdir=infra validate && terraform -chdir=infra plan` = **No changes**. Then next step.

Simple picture: the **ALB** is the receptionist at the front door. The **listener** is the receptionist's ear on door 80. **Rules** are the receptionist's list ("search questions → room 2"). A **target group** is a room's door; ECS puts the current task IPs behind it. **Service Connect** is the internal phone line between rooms, it never goes through the receptionist.

---

## Part 0: Values you'll reuse

| Name | Value |
|---|---|
| VPC | `vpc-02cb2df1fcebb2cfe` |
| ALB SG | `ecom-sd-alb-sg` (sg-059ea6adb03eb8f25) |
| ECS SG | `ecom-sd-ecs-sg` (sg-01f8e86b0ca1bb5ab) |
| Cluster | `ecom-sd-cluster` |
| Namespace | `ecom-sd` |
| Exec role | `ecom-sd-ecs-execution-role` |
| Task role | `ecom-sd-ecs-task-role` |
| Image | `898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/<svc>:v1` |

Secret values the services need (each env var must be the full value):

| Env var | Where it comes from |
|---|---|
| `JWT_SECRET` | `ecom-sd/jwt-secret` |
| `INTERNAL_API_KEY` | `ecom-sd/internal-api-key` |
| `DATABASE_URL` (user) | `mysql+pymysql://mysqldatabase:<pw>@<mysql-endpoint>:3306/users_db` |
| `DATABASE_URL` (order-status) | `mysql+pymysql://mysqldatabase:<pw>@<mysql-endpoint>:3306/orders_db` |
| `DATABASE_URL` (cart) | `postgresql+psycopg://postgresdatabase:<pw>@<pg-endpoint>:5432/cart_db?sslmode=require` |
| `DATABASE_URL` (payment) | `...:5432/payment_db?sslmode=require` |
| `DATABASE_URL` (inventory) | `...:5432/inventory_db?sslmode=require` |

### 0.1 Prepare secret keys (once)
ECS can pull **one JSON key** out of a secret: `valueFrom = <secret-arn>:<key>::`. So each value above must be a key.

1. **Secrets Manager → Secrets → `ecom-sd/jwt-secret` → Retrieve secret value**. Note the key name already used (e.g. `JWT_SECRET` or `jwt`). If it's plain text (no key), click **Edit → Key/value → add key `JWT_SECRET`** with the same value → **Save**.
2. Same for `ecom-sd/internal-api-key` → key `INTERNAL_API_KEY`.
3. `ecom-sd/mysql` → **Edit → Key/value** → keep existing keys, **Add row**:
   - `users_db_url` = mysql URL with `users_db`
   - `orders_db_url` = mysql URL with `orders_db`
   - also confirm `username` = `mysqldatabase` (open item)
4. `ecom-sd/postgress` → add `cart_db_url`, `payment_db_url`, `inventory_db_url`.
5. Copy each **Secret ARN** (Overview tab, ends with `-XXXXXX`).

Endpoints: **RDS → Databases → `ecom-sd-mysql` → Connectivity & security → Endpoint**. Same for postgres. If the password has `@ : / ? # %`, URL-encode it in the URL (`@` → `%40`).

Terraform: nothing (values are not in Terraform; only the secret containers are).

---

## Part A: ALB with product-service

### A1. Target group `ecom-sd-product-tg`
**EC2 → (left) Load Balancing → Target Groups → Create target group**

Step 1 "Specify group details":
1. **Choose a target type**: **IP addresses** (Fargate tasks have their own IP; "Instances" won't work).
2. **Target group name**: `ecom-sd-product-tg`
3. **Protocol : Port**: `HTTP` : `8000`
4. **IP address type**: IPv4
5. **VPC**: `vpc-02cb2df1fcebb2cfe`
6. **Protocol version**: HTTP1
7. **Health checks**: Protocol `HTTP`, Path `/health`
8. Expand **Advanced health check settings**:
   - Port: **Traffic port**
   - Healthy threshold `2`
   - Unhealthy threshold `3`
   - Timeout `5`
   - Interval `15`
   - Success codes `200`
9. **Tags → Add tag**: `Project` / `ecom-sd` → **Next**.

Step 2 "Register targets":
10. Leave the IP list empty (ECS registers tasks itself). Click **Create target group**.

After create:
11. Open the TG → **Attributes** tab → **Edit** → **Deregistration delay** `30` seconds → **Save changes**. (Default 300 s makes every deploy wait 5 min.)

Check: TG detail page shows "0 total targets". Normal.

Terraform:
```hcl
resource "aws_lb_target_group" "product" {
  name                 = "ecom-sd-product-tg"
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
```
```bash
terraform -chdir=infra import aws_lb_target_group.product <tg-arn>
```
TG ARN: TG detail page → **Details → ARN**. Plan may show `protocol_version`, `ip_address_type`; add them with the console values if it does.

### A2. Load balancer `ecom-sd-alb`
**EC2 → Load Balancers → Create load balancer → Application Load Balancer → Create**

Basic configuration:
1. **Load balancer name**: `ecom-sd-alb`
2. **Scheme**: **Internet-facing**
3. **Load balancer IP address type**: **IPv4**

Network mapping:
4. **VPC**: `vpc-02cb2df1fcebb2cfe`
5. **Availability Zones and subnets**: tick all 3 (`eu-north-1a`, `1b`, `1c`), one subnet each (the only one shown).

Security groups:
6. Remove **default** (click the ×). Select `ecom-sd-alb-sg`. (Lesson 6: wizard defaults to the default SG.)

Listeners and routing:
7. Protocol **HTTP**, Port **80**, Default action: **Forward to target groups** → `ecom-sd-product-tg`. (Wizard forces a target group; we change it to 404 in A3.)

8. Skip "Optimize with service integrations" (no CloudFront/WAF/Global Accelerator here).
9. **Tags**: `Project` / `ecom-sd`
10. **Summary** → **Create load balancer**.

Wait: **State** goes `Provisioning` → `Active` (2–3 min). Copy **DNS name** (`ecom-sd-alb-xxxx.eu-north-1.elb.amazonaws.com`).

11. **Attributes** tab → **Edit**:
   - Connection idle timeout `60`
   - **Drop invalid header fields**: On
   - Deletion protection: Off
   - **Save changes**.

### A3. Listener default action → 404
1. ALB → **Listeners and rules** tab → tick **HTTP:80** → **Manage listener → Edit listener**.
2. **Default actions**: **Return fixed response**
   - Response code `404`
   - Content type `application/json`
   - Response body `{"detail":"Not Found"}`
3. **Save changes**.

Check: open `http://<alb-dns>/anything` → `{"detail":"Not Found"}`.

### A4. Listener rule `product`
1. ALB → **Listeners and rules** → click **HTTP:80** → **Rules** tab → **Add rule**.
2. **Name**: `product` → **Next**.
3. **Add condition** → **HTTP request method** → `GET` → **Confirm**.
4. **Add condition** → **Path** → `/v1/product` → **Add OR condition value** → `/v1/product/*` → **Confirm**. **Next**.
5. **Actions**: **Forward to target groups** → `ecom-sd-product-tg`, weight 100. Group stickiness off. **Next**.
6. **Priority**: `20` → **Next** → **Create**.

Why `GET` only: product-service create/update/delete have no auth. Only reads go public.

Terraform for A2–A4:
```hcl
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
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.product.arn
  }

  tags = { Name = "product", Project = "ecom-sd" }
}
```
```bash
terraform -chdir=infra import aws_lb.this <alb-arn>
terraform -chdir=infra import aws_lb_listener.http <listener-arn>
terraform -chdir=infra import aws_lb_listener_rule.product <rule-arn>
```
ARNs: ALB **Details**; listener: click **HTTP:80** → ARN at top; rule: **Rules** tab → tick rule → **Actions → View details** (or `aws elbv2 describe-rules --listener-arn <listener-arn>`). The console stores the rule name as tag `Name`; keep it in Terraform or plan will show a diff.

### A5. Recreate `product-service` (Client and server + ALB)
Why recreate: product-service is client-only today. Cart, inventory and checkout must call it as `http://product-service:8000` → it needs a server alias. Service Connect mode can't be changed on an existing service (lesson 3), and ALB can't be added after creation in the console.

1. **ECS → Clusters → `ecom-sd-cluster` → Services → tick `product-service` → Delete service** → tick **Force delete** → type `delete` → **Delete**. Wait until it's gone from the list (Tasks drain).
2. **Services → Create**.

Environment:
3. **Compute configuration**: **Launch type** → `FARGATE`, Platform version `LATEST`.

Deployment configuration:
4. **Application type**: Service
5. **Task definition family**: `ecom-sd-product-service`, **Revision**: latest (`4`)
6. **Service name**: `product-service`
7. **Service type**: Replica, **Desired tasks**: `1`
8. **Availability Zone rebalancing**: on
9. Expand **Deployment options**: Rolling update, Min running `100`, Max running `200`
10. **Deployment failure detection**: tick **Use the Amazon ECS deployment circuit breaker** and **Rollback on failures**.

Service Connect:
11. Tick **Use Service Connect**
12. **Service Connect configuration**: **Client and server**
13. **Namespace**: `ecom-sd`
14. **Add port mappings and applications**:
    - Port alias: `product-service-8000-tcp`
    - Discovery: `product-service`
    - DNS: `product-service`
    - Port: `8000`
15. **Use log collection**: on, log group `/ecs/ecom-sd/product-service` (pre-created; lesson 1).

Check the task definition's port mapping App protocol = **HTTP** (it's FastAPI, fine).

Networking:
16. VPC `vpc-02cb2df1fcebb2cfe`, all 3 subnets.
17. **Security group**: **Use an existing security group** → remove `default` → select **only** `ecom-sd-ecs-sg`.
18. **Public IP**: **Turned on** (no NAT; task needs internet to pull image/secrets).

Load balancing:
19. Tick **Use load balancing**, type **Application Load Balancer**.
20. **Container**: `product-service 8000:8000`.
21. **Application Load Balancer**: **Use an existing load balancer** → `ecom-sd-alb`.
22. **Health check grace period**: `60`.
23. **Listener**: **Use an existing listener** → `80:HTTP`.
24. **Target group**: **Use an existing target group** → `ecom-sd-product-tg`. (Path/health fields show greyed out from the TG.)

Tags:
25. **Turn on Amazon ECS managed tags**: on. Add `Project` / `ecom-sd`.
26. **Create**.

Verify:
- **Service → Deployments** tab: `Completed` (2–5 min).
- **Tasks** tab: 1 RUNNING → open it → **Logs** tab: uvicorn `Application startup complete`, seed line, no Mongo errors.
- **EC2 → Target Groups → `ecom-sd-product-tg` → Targets** tab: 1 IP, **healthy**.
- Browser: `http://<alb-dns>/v1/product?page=1` → JSON. `http://<alb-dns>/health` → 404 (no rule, correct).

If target is `unhealthy`: check the task log; check `ecom-sd-ecs-sg` inbound 8000 from `ecom-sd-alb-sg` exists.

Terraform:
```bash
terraform -chdir=infra state rm aws_ecs_service.product_service
terraform -chdir=infra import aws_ecs_service.product_service ecom-sd-cluster/product-service
```
Add to `aws_ecs_service.product_service`:
```hcl
  health_check_grace_period_seconds = 60

  load_balancer {
    target_group_arn = aws_lb_target_group.product.arn
    container_name   = "product-service"
    container_port   = 8000
  }
```
and inside `service_connect_configuration`:
```hcl
    service {
      port_name      = "product-service-8000-tcp"
      discovery_name = "product-service"
      client_alias {
        port     = 8000
        dns_name = "product-service"
      }
    }
```
Plan = No changes.

---

## Part B: one recipe per service

Each service uses the same 6 steps. Below: the steps once (B0), then the exact values per service (B1–B7). Do services in this order; callees before callers so their names resolve:

1. search-service
2. user-service
3. inventory-service (calls product)
4. payment-service
5. order-status-service
6. cart-service (calls product, inventory)
7. checkout-service (calls cart, product, inventory, order-status, payment)

### B0. The 6 steps

**Step 1: Log group**
**CloudWatch → Logs → Log groups → Create log group**
- Name `/ecs/ecom-sd/<svc>`
- Retention `1 week`
- Tag `Project` / `ecom-sd` → **Create**.

**Step 2: Task definition**
**ECS → Task definitions → Create new task definition → Create new task definition**

Task definition configuration:
- **Task definition family**: `ecom-sd-<svc>`

Infrastructure requirements:
- **Launch type**: AWS Fargate (untick Managed Instances if ticked)
- **OS, Architecture**: Linux/X86_64
- **Network mode**: awsvpc
- **CPU** `.25 vCPU`, **Memory** `.5 GB`
- **Task role**: `ecom-sd-ecs-task-role`
- **Task execution role**: `ecom-sd-ecs-execution-role`

Container – 1:
- **Name**: `<svc>` (exact)
- **Image URI**: `898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/<svc>:v1`
- **Essential container**: Yes
- **Port mappings**: Container port `8000`, Protocol `TCP`, **Port name** `<svc>-8000-tcp`, **App protocol** `HTTP`
- **Read only root file system**: off
- **Resource allocation limits**: leave empty
- **Environment variables** → **Add environment variable** for each row in the service's card:
  - Plain value: Value type **Value**
  - Secret: Value type **ValueFrom**, value `<secret-arn>:<key>::`
- **Logging**: **Use log collection** on → Amazon CloudWatch → edit **awslogs-group** to `/ecs/ecom-sd/<svc>` (keep region `eu-north-1`, stream prefix `ecs`). Leave `awslogs-create-group` as the console sets it (Terraform must match, lesson 8).
- **HealthCheck**: leave empty (ALB checks `/health`).

Storage / Monitoring / Tags:
- Tag `Project` / `ecom-sd` → **Create**.

**Step 3: Target group** (only public services)
Same as A1, name `ecom-sd-<short>-tg`, then Attributes → deregistration delay `30`.

**Step 4: Listener rule(s)** (only public services)
Same as A4 with the card's conditions and priority.

**Step 5: Service**
Same as A5 steps 2–26, with:
- family `ecom-sd-<svc>`, service name `<svc>`
- Service Connect mode from the card (Client side only / Client and server)
- Load balancing from the card (or **untick Use load balancing** for payment)
- log group `/ecs/ecom-sd/<svc>`

**Step 6: Verify + Terraform**
- Deployments `Completed`, 1 RUNNING, logs clean (`Application startup complete`, no DB errors).
- TG target healthy (if public).
- Run the card's test.
- Terraform: copy the product-service task definition / log group / service blocks, change names/env/secrets, then:
```bash
terraform -chdir=infra import aws_cloudwatch_log_group.<x> /ecs/ecom-sd/<svc>
terraform -chdir=infra import aws_ecs_task_definition.<x> arn:aws:ecs:eu-north-1:898123864521:task-definition/ecom-sd-<svc>:1
terraform -chdir=infra import aws_lb_target_group.<x> <tg-arn>
terraform -chdir=infra import aws_lb_listener_rule.<x> <rule-arn>
terraform -chdir=infra import aws_ecs_service.<x> ecom-sd-cluster/<svc>
```
Secrets in Terraform go into the container definition as:
```hcl
secrets = [
  { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.this["mysql"].arn}:users_db_url::" },
]
```

---

### B1. search-service

| Item | Value |
|---|---|
| Calls | mongo |
| Env (Value) | `MONGO_URL` = `mongodb://mongo:27017` |
| Env (ValueFrom) | – |
| Target group | `ecom-sd-search-tg` |
| Rule | name `search`, priority **10**: Method `GET` + Path `/v1/product/search`, `/v1/product/search/*` → search-tg |
| Service Connect | **Client side only** |
| Load balancing | yes, `ecom-sd-search-tg` |

Priority 10 < 20 so search wins over the product rule (`/v1/product/*` would also match).

Test: `http://<alb-dns>/v1/product/search?q=phone` → JSON with results.

### B2. user-service

| Item | Value |
|---|---|
| Calls | MySQL `users_db` |
| Env (Value) | – |
| Env (ValueFrom) | `DATABASE_URL` = `<mysql-arn>:users_db_url::`; `JWT_SECRET` = `<jwt-arn>:JWT_SECRET::` |
| Target group | `ecom-sd-user-tg` |
| Rules | `user-post`, priority **30**: Method `POST` + Path `/v1/user/register`, `/v1/user/login`; `user-get`, priority **31**: Method `GET` + Path `/v1/user/me` |
| Service Connect | **Client side only** |
| Load balancing | yes |

Test:
```bash
ALB=http://<alb-dns>
curl -s -X POST $ALB/v1/user/register -H 'content-type: application/json' \
  -d '{"name":"Aws Test","email":"aws@test.com","password":"Passw0rd!"}'
TOKEN=$(curl -s -X POST $ALB/v1/user/login -H 'content-type: application/json' \
  -d '{"email":"aws@test.com","password":"Passw0rd!"}' | jq -r .access_token)
curl -s $ALB/v1/user/me -H "authorization: Bearer $TOKEN"
```
Possible log errors: `'cryptography' package is required` (MySQL 8.4 auth; add `cryptography` to requirements, rebuild as `:v2`), `Access denied` (wrong password in URL), `Unknown database`.

### B3. inventory-service

| Item | Value |
|---|---|
| Calls | Postgres `inventory_db`, product-service (seed stock on startup) |
| Env (Value) | `PRODUCT_SERVICE_URL` = `http://product-service:8000` |
| Env (ValueFrom) | `DATABASE_URL` = `<pg-arn>:inventory_db_url::`; `INTERNAL_API_KEY` = `<internal-arn>:INTERNAL_API_KEY::` |
| Target group | `ecom-sd-inventory-tg` |
| Rule | `inventory`, priority **50**: Method `GET` + Path `/v1/inventory` (exact, no `/*`) |
| Service Connect | **Client and server**: alias `inventory-service-8000-tcp`, discovery/DNS `inventory-service`, port `8000` |
| Load balancing | yes |

Only `GET /v1/inventory` is public. reserve/commit/release/sync/PUT fall to the 404 default.

Test: `http://<alb-dns>/v1/inventory?ids=<product_id>` → `{"<product_id>": <n>}`. `curl -X POST http://<alb-dns>/v1/inventory/reserve` → 404.

Possible error: `product-service` name not resolving → product-service was not Client and server yet (A5).

### B4. payment-service

| Item | Value |
|---|---|
| Calls | Postgres `payment_db` |
| Env (ValueFrom) | `DATABASE_URL` = `<pg-arn>:payment_db_url::`; `JWT_SECRET` = `<jwt-arn>:JWT_SECRET::` |
| Target group | **none** |
| Rule | **none** (internal only, called by checkout) |
| Service Connect | **Client and server**: alias `payment-service-8000-tcp`, discovery/DNS `payment-service`, port `8000` |
| Load balancing | **untick** Use load balancing |

Test: logs show startup complete; `curl http://<alb-dns>/v1/payment/x` → 404.

### B5. order-status-service

| Item | Value |
|---|---|
| Calls | MySQL `orders_db` |
| Env (ValueFrom) | `DATABASE_URL` = `<mysql-arn>:orders_db_url::`; `JWT_SECRET`; `INTERNAL_API_KEY` |
| Target group | `ecom-sd-orders-tg` |
| Rules | `block-by-key`, priority **5**: Path `/v1/orders/by-key*` → **Return fixed response** 404 json; `orders`, priority **60**: Method `GET` + Path `/v1/orders`, `/v1/orders/*` → orders-tg |
| Service Connect | **Client and server**: alias `order-status-service-8000-tcp`, discovery/DNS `order-status-service`, port `8000` |
| Load balancing | yes |

Test: `curl $ALB/v1/orders -H "authorization: Bearer $TOKEN"` → `[]`. `curl -X POST $ALB/v1/orders` → 404.

### B6. cart-service

| Item | Value |
|---|---|
| Calls | Postgres `cart_db`, product-service, inventory-service |
| Env (Value) | `PRODUCT_SERVICE_URL` = `http://product-service:8000`; `INVENTORY_SERVICE_URL` = `http://inventory-service:8000` |
| Env (ValueFrom) | `DATABASE_URL` = `<pg-arn>:cart_db_url::`; `JWT_SECRET` |
| Target group | `ecom-sd-cart-tg` |
| Rule | `cart`, priority **40**: Path `/v1/cart`, `/v1/cart/*` (no method condition; service only has GET/POST/PATCH/DELETE) |
| Service Connect | **Client and server**: alias `cart-service-8000-tcp`, discovery/DNS `cart-service`, port `8000` |
| Load balancing | yes |

Test:
```bash
curl -s -X POST $ALB/v1/cart/add -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"product_id":"<product_id>","qty":1}'
curl -s $ALB/v1/cart -H "authorization: Bearer $TOKEN"
```

### B7. checkout-service

| Item | Value |
|---|---|
| Calls | cart, product, inventory, order-status, payment |
| Env (Value) | `CART_SERVICE_URL` = `http://cart-service:8000`; `PRODUCT_SERVICE_URL` = `http://product-service:8000`; `INVENTORY_SERVICE_URL` = `http://inventory-service:8000`; `ORDER_STATUS_SERVICE_URL` = `http://order-status-service:8000`; `PAYMENT_SERVICE_URL` = `http://payment-service:8000` |
| Env (ValueFrom) | `JWT_SECRET`; `INTERNAL_API_KEY` |
| Target group | `ecom-sd-checkout-tg` |
| Rule | `checkout`, priority **70**: Method `POST` + Path `/v1/checkout` |
| Service Connect | **Client side only** |
| Load balancing | yes |

Test: run checkout with the same body the frontend sends ([frontend/src/api/index.js](../frontend/src/api/index.js) `/v1/checkout`), then `GET /v1/orders` shows the order and its status changes every ~10 s.

If checkout logs `Name or service not known` for a name: that service was created after checkout or is client-only. Fix it, then **checkout-service → Update service → Force new deployment → Update**.

### B8. Listener rule summary (after B1–B7)

| Prio | Name | Conditions | Action |
|---|---|---|---|
| 5 | block-by-key | Path `/v1/orders/by-key*` | 404 |
| 10 | search | GET, `/v1/product/search`, `/v1/product/search/*` | search-tg |
| 20 | product | GET, `/v1/product`, `/v1/product/*` | product-tg |
| 30 | user-post | POST, `/v1/user/register`, `/v1/user/login` | user-tg |
| 31 | user-get | GET, `/v1/user/me` | user-tg |
| 40 | cart | `/v1/cart`, `/v1/cart/*` | cart-tg |
| 50 | inventory | GET, `/v1/inventory` | inventory-tg |
| 60 | orders | GET, `/v1/orders`, `/v1/orders/*` | orders-tg |
| 70 | checkout | POST, `/v1/checkout` | checkout-tg |
| default | | | 404 |

---

## Part C: Frontend (S3 + CloudFront)

### C1. Bucket
**S3 → Buckets → Create bucket**
1. Bucket type: General purpose
2. Name: `ecom-sd-frontend-898123864521`
3. Object Ownership: **ACLs disabled**
4. **Block all public access**: ticked
5. Versioning: Disable; Encryption: **SSE-S3**; Bucket Key: Enable
6. Tag `Project` / `ecom-sd` → **Create bucket**.

### C2. Upload the build
```bash
cd frontend && npm ci && npm run build
aws s3 sync dist/ s3://ecom-sd-frontend-898123864521/ --delete
```
(Console: bucket → **Upload** → **Add files** + **Add folder** with the *contents* of `dist/`.)

### C3. SPA function
**CloudFront → (left) Functions → Create function**
1. Name `ecom-sd-spa-rewrite`, Runtime `cloudfront-js-2.0` → **Create function**.
2. **Build** tab → replace code:
```js
function handler(event) {
  var req = event.request;
  if (!req.uri.includes('.')) {
    req.uri = '/index.html';
  }
  return req;
}
```
3. **Save changes** → **Publish** tab → **Publish function**.

Why not "Error pages": those apply to the API too, so a real API 404 would turn into HTML.

### C4. Distribution
**CloudFront → Distributions → Create distribution** (new wizard: choose the **Pay-as-you-go / Free** plan if asked; legacy form fields are the same)
1. **Origin domain**: pick `ecom-sd-frontend-898123864521.s3.eu-north-1.amazonaws.com`
2. **Origin access**: **Origin access control settings (recommended)** → **Create new OAC** → defaults (Sign requests) → **Create**
3. **Default cache behavior**:
   - Viewer protocol policy: **Redirect HTTP to HTTPS**
   - Allowed HTTP methods: **GET, HEAD**
   - Cache policy: **CachingOptimized**
   - **Function associations → Viewer request**: Function type **CloudFront Functions**, `ecom-sd-spa-rewrite`
4. **Web Application Firewall**: **Do not enable security protections**
5. **Settings**: Price class **Use only North America and Europe**; Default root object `index.html`; IPv6 on
6. Tag → **Create distribution**.
7. Yellow banner "S3 bucket policy needs to be updated" → **Copy policy** → **Go to S3 bucket permissions** → **Bucket policy → Edit** → paste → **Save changes**.

### C5. ALB origin + `/v1/*` behavior
1. Distribution → **Origins** tab → **Create origin**
   - Origin domain: `ecom-sd-alb-xxxx.eu-north-1.elb.amazonaws.com`
   - Protocol: **HTTP only**, HTTP port `80`
   - **Add custom header**: Name `X-Origin-Verify`, Value = 48 random chars (`openssl rand -hex 24`). Save it somewhere safe.
   - Response timeout `60`, keep-alive `5` → **Create origin**.
2. **Behaviors** tab → **Create behavior**
   - Path pattern `/v1/*`
   - Origin: the ALB origin
   - Viewer protocol policy: **Redirect HTTP to HTTPS**
   - Allowed HTTP methods: **GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE**
   - Cache policy: **CachingDisabled**
   - Origin request policy: **AllViewerExceptHostHeader**
   - No function → **Create behavior**.
3. Wait until **Last modified** shows a date (not "Deploying").

Test: `https://<id>.cloudfront.net` → app loads; refresh on `/cart` works; search returns products.

Terraform: `aws_s3_bucket`, `aws_s3_bucket_public_access_block`, `aws_s3_bucket_policy`, `aws_cloudfront_origin_access_control`, `aws_cloudfront_function`, `aws_cloudfront_distribution`; import each by name/ID (distribution: its ID `E...`).

---

## Part D: Lock the ALB to CloudFront

### D1. Header condition on every rule
**EC2 → Load Balancers → `ecom-sd-alb` → Listeners and rules → HTTP:80 → Rules** tab. For each of the 9 rules:
1. Tick rule → **Actions → Edit rule**
2. **Add condition → HTTP header**: Header name `X-Origin-Verify`, value = the secret from C5 → **Confirm**
3. **Save changes**.

### D2. ALB security group
**EC2 → Security Groups → `ecom-sd-alb-sg` → Inbound rules → Edit inbound rules**
1. **Add rule**: Type **HTTP**, Source **Custom** → type `cloudfront` → pick `com.amazonaws.global.cloudfront.origin-facing` (`pl-...`)
2. Delete the `0.0.0.0/0` rule → **Save rules**.
   If it errors on rule count: skip D2 and rely on D1.

Test:
- `http://<alb-dns>/v1/product/search?q=a` → 404 or timeout (blocked).
- `https://<cf>/v1/product/search?q=a` → JSON.

Update Terraform (header condition on rules, SG ingress), plan = No changes.

---

## Part E: Full test
In the browser on `https://<cf>.cloudfront.net`: register → login → search → product → add to cart → checkout → Orders page → status moves forward. Then the negative checks:
```bash
CF=https://<cf>.cloudfront.net
for r in "POST /v1/inventory/reserve" "POST /v1/orders" "DELETE /v1/product/x" "GET /v1/payment/x" "GET /v1/orders/by-key"; do
  set -- $r; curl -s -o /dev/null -w "$r -> %{http_code}\n" -X $1 "$CF$2"
done
```
All must be `404`.

Update [memory.md](../memory.md) "Resources done" after each part.
