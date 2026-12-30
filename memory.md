# AWS Deployment Memory (ecom-sd)

Context file for continuing in a new chat. Source plan: `PLAN.md` (Stage 3 = AWS). **Backend + frontend + CloudFront lockdown (Part D) are all done and tested end-to-end. Stage 3 is complete.**

## Working method (user preference)
- Explain each step, then execute (console steps were used for the ALB/product-service; everything after that was done directly via AWS CLI since the agent can't click a GUI).
- Before every AWS CLI command: `export AWS_PAGER=""` (avoids a silent pager hang) and `unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy` (proxy.muc is unreachable).
- Run Terraform as `terraform -chdir=infra ...`. Run `terraform fmt` and `validate` after edits. Always `terraform import` new resources right after creating them, then `terraform plan` must show **No changes** before moving to the next service.
- Do not run Git or GitHub commands unless asked.
- Full detailed runbook with console+CLI steps per service lives in `docs/aws-runbook-alb-onward.md` and `docs/aws-deployment.md`.

## Account facts
- Account `898123864521`, region `eu-north-1`, IAM user `ecom-admin`. An org SCP restricts regions.
- Default VPC `vpc-02cb2df1fcebb2cfe` (172.31.0.0/16), 3 subnets (`subnet-0c27a50d10358f252`, `subnet-058233b2ac6faaba5`, `subnet-0dd7b674afb56902e`), read in Terraform through `data` sources only. Keep it on teardown.
- ALB DNS: `ecom-sd-alb-1613790838.eu-north-1.elb.amazonaws.com`.
- Terraform: v1.15.8, AWS provider `~> 5.0`. Lock file `infra/.terraform.lock.hcl` should be committed.

## Backend status: ALL 8 SERVICES LIVE, TESTED, IN TERRAFORM (0 drift)

| Service | Public via ALB | Service Connect | Notes |
|---|---|---|---|
| mongo | no | client+server `mongo:27017` | Fargate task, no persistence (ephemeral) |
| product-service | GET `/v1/product*` (prio 20) | client+server `product-service:8000` | reads/writes Mongo |
| search-service | GET `/v1/product/search*` (prio 10) | client only | reads Mongo |
| user-service | POST `/v1/user/register,/login` (30), GET `/v1/user/me` (31) | client only | MySQL `users_db` |
| cart-service | `/v1/cart`,`/v1/cart/*` any method (40) | client+server `cart-service:8000` | Postgres `cart_db`; calls product+inventory |
| inventory-service | GET `/v1/inventory` only (50) | client+server `inventory-service:8000` | Postgres `inventory_db`; calls product |
| payment-service | **none** (internal only) | client+server `payment-service:8000` | Postgres `payment_db` |
| order-status-service | block `/v1/orders/by-key*` (prio 5, 404), GET `/v1/orders*` (60) | client+server `order-status-service:8000` | MySQL `orders_db` |
| checkout-service | POST `/v1/checkout` only (70) | client only | calls cart, product, inventory, order-status, payment |

ALB: `ecom-sd-alb` (internet-facing, HTTP:80, default fixed-response 404). 7 target groups (no TG for payment). 9 listener rules total.

**FULL PURCHASE FLOW TESTED SUCCESSFULLY ON AWS**: register → login → add to cart → `POST /v1/checkout` with body `{"address":{"street":..,"city":..,"zip":..},"card_number":".."}` (note: `address` MUST be an object, not a string — the Pydantic schema is `AddressIn{street,city,zip}`) → order reached `PAYMENT_CONFIRMED` with a real `payment_id` → `GET /v1/orders` shows it. Proves the whole mesh (every Service Connect alias, every secret, every DB) works end to end.

`terraform -chdir=infra plan` = **No changes** as of last check.

## Frontend + Part D status: DONE
- **CloudFront distribution** `E3DU6UBZ2A2CIC`, domain `dw7gbvsk25qn0.cloudfront.net`. Origin: private S3 bucket `ecom-sd-frontend-898123864521` (SPA build) + ALB origin for `/v1/*` (HTTP-only, forwards `X-Origin-Verify` header with value from `/tmp/ecom-cf-origin-secret`, 48-char hex secret).
- **Part D (lock ALB to CloudFront) DONE** via console (D1+D2), then reconciled in Terraform (`infra/main.tf`):
  - D1: all 9 listener rules now have an extra `condition { http_header { http_header_name = "X-Origin-Verify" ... } }` block requiring the secret.
  - D2: `aws_security_group.alb` ingress on port 80 changed from `0.0.0.0/0` to `prefix_list_ids = ["pl-fab65393"]` (`com.amazonaws.global.cloudfront.origin-facing`).
  - Verified: direct `http://ecom-sd-alb-...elb.amazonaws.com/...` now times out/connection-refused (`000`). `https://dw7gbvsk25qn0.cloudfront.net/v1/product/search?q=a` still returns `200`.
  - Part E negative checks (via CloudFront) all return `404`: `POST /v1/inventory/reserve`, `POST /v1/orders`, `DELETE /v1/product/x`, `GET /v1/payment/x`, `GET /v1/orders/by-key`.
  - `terraform -chdir=infra plan` = **No changes** after this reconciliation.
- Note: earlier in this session `aws elbv2 describe-*` calls failed with an org SCP **explicit deny** — this was transient/resolved itself; if it recurs, ELB changes must be done manually in the console (can't use CLI or Terraform refresh until the SCP is fixed).

## Remaining work (optional, not required for a working deployment)
1. Stage 4 robustness (Redis, OpenSearch, Kafka, Stripe, etc.) — later, optional, per `PLAN.md`.
2. Stage 5 teardown — only when the project is finished.
3. Minor unconfirmed item: secret `ecom-sd/mysql` username should equal `mysqldatabase` (should already be fine, never saw a login error).

## Key lessons (problems hit and fixes)
1. **Wrong log group / CreateLogGroup denied.** Execution role can't create log groups. Pre-create `/ecs/ecom-sd/<service>` via `aws logs create-log-group` and point `awslogs-group` at it (and don't rely on `awslogs-create-group=true` for CLI-registered task defs — see point 7).
2. **Mongo App protocol must be TCP (none), not HTTP** in the port mapping — FastAPI services use HTTP.
3. **Service Connect mode/protocol cannot be changed on an existing ECS service.** Must delete (force) and recreate.
4. **A service that calls others via Service Connect names needs Service Connect "client" enabled**, even if it's never called itself.
5. **Mongo needs its own SG** (`ecom-sd-mongo-sg`, port 27017 from ECS SG) — don't reuse the generic ECS SG alone.
6. **Terraform import of task definitions needs the full ARN with revision**, e.g. `.../task-definition/ecom-sd-mongo:3`.
7. **CLI-registered task definitions have a DIFFERENT auto-filled JSON shape than console-created ones.** Console adds `environmentFiles=[]`, `ulimits=[]`, `logConfiguration.secretOptions=[]`. CLI-registered ones instead get `mountPoints=[]`, `systemControls=[]`, `volumesFrom=[]`, `environment=[]` auto-filled, but NOT `environmentFiles`/`ulimits`/`secretOptions`. Mismatching this in Terraform's `jsonencode` forces a task definition **replacement**. Always `aws ecs describe-task-definition` the actual registered result and copy that exact shape into the `.tf` file before importing.
8. **Console-created listener rules/target groups have drift vs clean Terraform**: they default to a weighted `forward` with `stickiness` (3600s) enabled even for one target group, and the console TG-attach flow never tags with `Project`. Fix via `aws elbv2 modify-rule --actions '[{"Type":"forward","TargetGroupArn":"..."}]'` (plain single-TG forward wipes stickiness) + `aws elbv2 add-tags`. **Rules/TGs created directly via `aws elbv2 create-rule`/`create-target-group` don't have this problem** — they come out clean, but still need `deregistration_delay=30` and the `Project` tag set manually.
9. **`aws ... --query ... --output text` can silently invoke a pager and hang the terminal.** Fix: `export AWS_PAGER=""` once per session, or send `q` to the hung terminal to clear it.
10. **Harmless noise**: every ECS task's logs include `[error][envoy_bug] ... Using a removed guard envoy.reloadable_features...` from the Service Connect Envoy sidecar. NOT an application error — ignore it, check for the actual app log lines instead (e.g. `INFO: Application startup complete`).
11. RDS auto-generated passwords are unrecoverable — set your own to match Secrets Manager and use `lifecycle.ignore_changes=[password]`.

## Service Connect cheat sheet
- Namespace `ecom-sd` (ns-kw6tyzlayrgkyh3i) is shared by all services.
- Client side only: service just calls others, e.g. `search-service`, `user-service`, `checkout-service`.
- Client and server: also needs a named port mapping (`<svc>-8000-tcp`) and a unique discovery name + client alias (`dns_name = <svc>`, `port = 8000`). Needed by: mongo, product, cart, inventory, payment, order-status (anything another service calls directly).
- Services reached only through the ALB (search, user, checkout) do NOT need a server alias.
- Connection strings use the alias directly: `http://product-service:8000`, `mongodb://mongo:27017`.

## Code facts
- Services: FastAPI on port 8000, Python 3.12-slim, non-root user `app`. Images at `898123864521.dkr.ecr.eu-north-1.amazonaws.com/ecom-sd/<svc>:v1`.
- Env var map per service: see the table in `docs/aws-runbook-alb-onward.md` Part B cards (B1-B7) — has exact plain env vars + which secret:key each `DATABASE_URL`/`JWT_SECRET`/`INTERNAL_API_KEY` comes from.
- `/health` is the ALB health check path on every service.
- Local dev ports: product 8001, search 8002, user 8003, cart 8004, checkout 8005, payment 8006, order-status 8007, inventory 8008 (docker-compose only, not used in AWS).

## Next step for a new chat
Stage 3 (full AWS deployment) is complete: `https://dw7gbvsk25qn0.cloudfront.net` serves the whole app (frontend + API), ALB is locked down to CloudFront-only traffic, and `terraform -chdir=infra plan` = No changes. If asked to continue, next options are Stage 4 (robustness: Redis/OpenSearch/Kafka/Stripe) or Stage 5 (teardown) per `PLAN.md` — otherwise just verify nothing has drifted with a fresh `terraform plan`.
