# E-Commerce System Design — End-to-End Build Plan

Reference: [System Design 3 HTML](System%20Design%203_%20E-Commerce%20Platform%20like%20Amazon%20_%20Flipkart%20Architecture%20Design%20_%20HLD%20_%20LLD%20-%20System%20Design%20Complete%20Course%20_%20Interview%20With%20Bunny.html)

## 1. Environment & Constraints
- **AWS Account:** `898123864521` (`xyz`, IAM user `ecom-admin`)
- **Region:** `eu-north-1` (only region permitted by Org SCP `p-ghrfv3oo`)
- **Existing VPC (KEEP on teardown):** `vpc-02cb2df1fcebb2cfe` (`172.31.0.0/16`, default VPC)
- **Compute:** ECS Fargate (allowed). Managed Kafka (MSK) is denied by the SCP, so Kafka (later) runs as a Fargate task.
- **Lifecycle:** Build and test locally -> create the AWS parts by hand in the console, one part at a time -> keep Terraform in step so one `terraform destroy` removes everything except the VPC.

---

## 2. Approach
Build the **basic working application first**, then make it robust. Version 1 has no Kafka, no Redis and no OpenSearch. Every service talks to its database directly and to other services over plain HTTP.

### Stack (proposed)
- **Frontend:** React + Vite (plain JavaScript), simple pages and `fetch` calls.
- **Backend services:** Python + FastAPI (one container per service).
- **Local run:** Docker Compose. **AWS run:** ECS Fargate behind one ALB.

---

## 3. Version 1 Architecture

```
Browser (React)
   |
 API Gateway / ALB  (path routing: /api/users, /api/products, ...)
   |
   +-- user-service         -> User DB (MySQL)
   +-- product-service      -> Product DB (MongoDB), images in S3
   +-- search-service       -> Product DB (text search in v1)
   +-- cart-service         -> Cart DB (PostgreSQL)
   +-- inventory-service    -> Inventory DB (PostgreSQL): stock, reserve / commit / release
   +-- order-status-service -> Order DB (MySQL): the single owner of orders
   +-- checkout-service     -> stateless orchestrator, no database of its own
   |        \-- calls cart, product, inventory, order-status and payment services (HTTP)
   +-- payment-service      -> Payment DB (PostgreSQL), mock gateway (Stripe test later)
```

| Service | Responsibility | Database |
|---|---|---|
| `user-service` | Register, login (JWT), addresses | MySQL (`users`) |
| `product-service` | Product CRUD, product details, image URLs | MongoDB (`products`) |
| `search-service` | Search by title/category/price | Reads the product DB (MongoDB text index) |
| `cart-service` | Add / update / remove / get cart | PostgreSQL (`cart`) |
| `inventory-service` | Live stock per product; reserve (hold), commit (sold) and release (give back); holds expire after 15 minutes | PostgreSQL (`inventory_db`) |
| `order-status-service` | Single owner of orders: create, read, status history | MySQL (`orders_db`) |
| `checkout-service` | Orchestrates a purchase: cart, current prices, reserve stock, create order, pay, commit or release | none (stateless) |
| `payment-service` | Create payment, record result, idempotency on `order_id` | PostgreSQL (`payments`) |

### Notes on the plan (corrections / decisions)
- **Inventory is its own service** (decided), because cart, product pages and search all need live stock. The product's `qty` in MongoDB is only a starting value used to seed inventory.
- **Order ownership:** `order-status-service` is the single owner of the orders table. `checkout-service` asks it to create and update orders.
- **Price at checkout:** the current price from `product-service` wins, and the user is shown the final total.
- **Stock holds last 15 minutes**, then a background task releases them.
- **Internal endpoints** (reserve, commit, release, restock, create order) require an `X-Internal-Key` header for now. In AWS they are also kept off the internet.
- **Search:** v1 uses a MongoDB text index, not Elasticsearch. A real search engine comes in the robust stage.
- **Payment:** v1 uses a mock gateway that returns success or failure. Stripe test mode and webhooks come later.
- **No Kafka / Redis yet.** Order status changes by direct API calls. Reserving stock is one atomic SQL statement, so the last unit can only go to one buyer.

---

## 4. Build Order

### Stage 1: Frontend first
- [x] Scaffold React + Vite app.
- [x] Pages: product list + search, product details, cart, checkout, order status, login/register.
- [x] Use a mock API layer (JSON data) so every page works before any backend exists.

### Stage 2: Backend services, one by one (local, Docker Compose)
Replace the mock data with a real service at each step. Local ports: product 8001, search 8002, user 8003, cart 8004, checkout 8005, payment 8006, order-status 8007, inventory 8008. The frontend reaches them through the Vite proxy (`frontend/vite.config.js`), which mirrors the ALB path routing used in AWS.
1. [x] `product-service` + MongoDB + seed data (frontend product detail wired)
2. [x] `search-service` (MongoDB regex match with relevance score; frontend list, search, filters and paging wired)
3. [x] `user-service` + MySQL (register, login with JWT, `/me`; frontend wired)
4. [x] `cart-service` + PostgreSQL (per-user cart taken from the login token; frontend wired)
5. [x] `payment-service` (mock gateway, idempotent on `order_id`, own `payment_db`; frontend checkout wired)
6. [x] `inventory-service` (stock source of truth, atomic reserve / commit / release, 15 minute holds, restock; frontend stock display and the cart's stock check wired)
7. [x] `order-status-service` (owns orders in MySQL `orders_db`; internal create and status update, user read; server-side fulfilment timer). The Orders pages are wired together with step 8, because only checkout-service can create real orders.
8. [x] `checkout-service` (server-side orchestration of cart, prices, inventory, order and payment; replaces the mock checkout; Orders pages wired to order-status-service)
- [ ] Wire the frontend to each service as it is finished.
- [x] Every service has a Dockerfile (non-root user) and runs from `docker compose up -d` together with the databases.
- [x] End-to-end test: search -> add to cart -> checkout -> pay -> see order status (also verified against the containers).

### Stage 3: Deploy to AWS (`eu-north-1`)
**Decision: the infrastructure is created by hand in the AWS console, one part at a time, and Terraform is kept up to date as we go so everything can be destroyed at once.**

Working rules for every part:
1. Create the part in the console (exact values come from this plan). Tag every resource `Project = ecom-sd`.
2. Right after it works, write the matching Terraform in `infra/` and bring the console-made resource under Terraform with `terraform import`. A resource that is not in the Terraform state would be missed by `terraform destroy`, so a part is not finished until it is imported.
3. `terraform plan` must show no changes (no drift) before moving to the next part.
4. The VPC `vpc-02cb2df1fcebb2cfe` is only read through a `data` source. It is never created, imported or destroyed.
5. Secrets (JWT secret, internal key, database passwords) go into Secrets Manager. The local dev values from `docker-compose.yml` are never reused.

Parts, in order:
- [x] 1. ECR repositories; build and push the eight service images.
- [x] 2. Security groups, IAM roles and Secrets Manager.
- [x] 3. RDS MySQL and RDS PostgreSQL (`users_db`, `orders_db`, `cart_db`, `payment_db`, `inventory_db`).
- [x] 4. MongoDB (Fargate task or DocumentDB).
- [x] 5. ECS cluster and one Fargate service per backend service.
- [x] 6. Application load balancer with path routing (`/v1/...`); internal endpoints are not reachable from the internet.
- [x] 7. Frontend: private S3 bucket + CloudFront (`/v1/*` goes to the ALB, everything else to S3; unknown paths return `index.html`).
- [x] 8. Push images, deploy, test the full purchase flow on the CloudFront URL.

### Stage 4: Make it robust (one item at a time)
- [ ] Redis: cart cache, search cache, `SETNX` inventory lock.
- [ ] OpenSearch for search + Kafka/CDC to keep it in sync with the product DB.
- [ ] Kafka events for order lifecycle (`order.created`, `payment.success`, `order.shipped`) + notification service (SES).
- [ ] Stripe test mode, webhook signature check, payment idempotency.
- [ ] Overselling test: concurrent checkout on the last unit.
- [ ] Failure flows: payment failure, checkout timeout releasing reserved stock.

### Stage 5: Teardown
- [ ] `terraform plan` shows nothing left to create or change, then `terraform destroy` (empty ECR/S3 first if needed).
- [ ] Search for leftovers by tag (`Project = ecom-sd`) to catch anything created in the console but never imported.
- [ ] Confirm `vpc-02cb2df1fcebb2cfe` is intact.
- [ ] Check for leftovers: RDS snapshots, volumes, ECR images, log groups, Elastic IPs, secrets.
- [ ] Delete or deactivate the `ecom-admin` access keys.
