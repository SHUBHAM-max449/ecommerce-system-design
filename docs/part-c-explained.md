# Part C: Frontend with S3 and CloudFront

This document explains Part C as if AWS resources were computer hardware and Internet routing.

## Big picture

The browser on your laptop should use one public address:

```text
https://dw7gbvsk25qn0.cloudfront.net
```

CloudFront is the front door. It sends different kinds of requests to different back rooms:

```text
Browser
  |
  | https://dw7gbvsk25qn0.cloudfront.net/cart
  v
CloudFront
  |-- /cart, /products, /assets/* --> private S3 bucket (website files)
  |-- /v1/* --> Application Load Balancer --> FastAPI backend services
```

A laptop browser can reach CloudFront over the public Internet. CloudFront fetches files and API responses behind the scenes.

Relevant values in this project:

| Item | Value |
|---|---|
| AWS account | `898123864521` |
| AWS region | `eu-north-1` |
| Frontend S3 bucket | `ecom-sd-frontend-898123864521` |
| CloudFront distribution ID | `E3DU6UBZ2A2CIC` |
| CloudFront domain | `dw7gbvsk25qn0.cloudfront.net` |
| ALB DNS name | `ecom-sd-alb-1613790838.eu-north-1.elb.amazonaws.com` |

## C1: Create the private S3 bucket

### AWS action

In S3:

1. Open **Create bucket**.
2. Choose **General purpose**.
3. Name the bucket `ecom-sd-frontend-898123864521`.
4. Disable ACLs.
5. Block all public access.
6. Disable versioning.
7. Use **SSE-S3** encryption and enable the bucket key.
8. Add tag `Project = ecom-sd`.
9. Create the bucket.

### Why this is needed

S3 is the warehouse that stores the built React website. The website files are similar to files in a folder on a laptop:

```text
Laptop folder:
  index.html
  favicon.svg
  assets/index-B6k2X6m8.js
  assets/index-ei_dzjTx.css
```

S3 stores the same files in object storage, but with no public folder browser.

### Field explanations

| Field | Simple meaning |
|---|---|
| General purpose | Standard S3 bucket type for ordinary objects and website assets. |
| Bucket name | Global Internet name. It must be unique across all AWS accounts. |
| Object ownership: ACLs disabled | AWS uses bucket policies rather than old per-file public ACLs. |
| Block all public access | Nobody can directly open the bucket from the Internet. |
| Versioning disabled | Existing object versions are not retained. A deployment replaces objects. |
| SSE-S3 | AWS encrypts stored objects with AWS-managed encryption keys. |
| Bucket Key | Reduces repeated encryption-key requests and cost. |
| Tag `Project/ecom-sd` | Metadata used for filtering, ownership, cost, and operations. |

### Real laptop analogy

Public access blocking means the house is locked. CloudFront has a special key that it uses to enter the house and retrieve a file.

## C2: Build and upload the React application

### AWS action

The build was created and uploaded with:

```bash
cd frontend
npm ci
npm run build
aws s3 sync dist/ s3://ecom-sd-frontend-898123864521/ --delete
```

Before the AWS command, proxies were cleared:

```bash
export AWS_PAGER=""
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy
```

### Why this is needed

React source code is written for developers. The browser cannot directly use all of that source as one application. `npm run build` converts it into optimized files in `dist/`.

The `aws s3 sync` command:

- uploads all files from `dist/` to the S3 bucket;
- updates changed files;
- removes old bucket objects that no longer exist in `dist/`;
- uses `--delete` to keep the bucket matching the latest build.

### Field explanations

| Command or option | Simple meaning |
|---|---|
| `npm ci` | Installs exactly the dependency versions described by the lock file. |
| `npm run build` | Creates browser-ready production files in `dist/`. |
| `dist/` | The folder containing the finished website. |
| `s3://bucket/` | The address of the S3 bucket. |
| `--delete` | Deletes old S3 objects not present in the latest build. |
| `AWS_PAGER=""` | Prevents AWS CLI output from entering an interactive pager. |
| `unset ...proxy` | Bypasses unreachable workplace proxy variables for AWS access. |

### Real laptop analogy

`npm run build` is like printing or packaging a source project into the final booklet.

`aws s3 sync` is like copying that finished booklet into an Internet storage room.

## C3: Create the SPA rewrite function

### AWS action

In CloudFront **Functions**, create:

- Name: `ecom-sd-spa-rewrite`
- Runtime: `cloudfront-js-2.0`

Published function code:

```js
function handler(event) {
  var req = event.request;

  if (!req.uri.includes('.')) {
    req.uri = '/index.html';
  }

  return req;
}
```

Save it, then publish it to the LIVE stage.

### Why this is needed

This is a React single-page application. URLs such as `/cart` and `/orders` are controlled by React in the browser. They are not separate files in S3.

Without the function:

```text
Browser requests /cart
S3 looks for an object named cart
S3 returns 403 or 404
```

With the function:

```text
Browser requests /cart
Function sees /cart does not contain a dot
Function changes request to /index.html
S3 returns the React application
React reads /cart and displays the Cart page
```

The condition `.includes('.')` distinguishes normal file requests from route names:

- `/cart` has no dot, so it becomes `/index.html`.
- `/assets/index-B6k2X6m8.js` contains dots, so it remains unchanged.
- `/favicon.svg` contains a dot, so it remains unchanged.

### Field explanations

| Field | Simple meaning |
|---|---|
| Function name | Stable AWS name for the CloudFront function. |
| Runtime `cloudfront-js-2.0` | CloudFront's lightweight JavaScript runtime. |
| Viewer request | The function runs after CloudFront receives a browser request but before it reads S3. |
| Publish | Makes the function version available for use. Development-only code is not live. |

### Why not use CloudFront custom error pages

A global 403/404 to `index.html` rule would also affect API requests. For example, a missing product could incorrectly become HTML instead of a proper API 404.

The SPA function attaches only to the default S3 behavior. The `/v1/*` API behavior does not use this function.

## C4: Create the CloudFront distribution

### AWS action

The distribution was created with:

- Distribution ID: `E3DU6UBZ2A2CIC`
- CloudFront domain: `dw7gbvsk25qn0.cloudfront.net`
- S3 origin: `ecom-sd-frontend-898123864521.s3.eu-north-1.amazonaws.com`
- Origin access control ID: `E3QROBQ6IDPN46`
- Default root object: `index.html`
- Viewer protocol policy: redirect HTTP to HTTPS
- Allowed methods: GET and HEAD
- Cache policy: `CachingOptimized`
- SPA function association: `ecom-sd-spa-rewrite`, viewer request
- Price class: North America and Europe
- IPv6 enabled
- WAF security protections disabled

The CLI corrections discovered after creation were:

- Published the SPA function to LIVE.
- Set the default root object to `index.html`.
- Changed the price class to North America and Europe.
- Changed the S3 origin to the regional `eu-north-1` endpoint.
- Attached the SPA function to the default behavior.

### Why this is needed

An S3 bucket can store files. CloudFront makes those files available at an Internet-facing domain with:

- HTTPS;
- global edge locations;
- caching;
- private S3 access;
- routing rules.

Think of S3 as a warehouse and CloudFront as a network of retail windows around the world. A user near Munich does not repeatedly reach an S3 bucket in another region; CloudFront can serve cached files from a nearby location.

### Field explanations

| Field | Simple meaning |
|---|---|
| Origin domain | The source where CloudFront fetches content. The S3 origin supplies website files. |
| Origin access control | Gives CloudFront signed permission to read the private S3 bucket. |
| OAC signing behavior | CloudFront signs a request to S3 using SigV4. |
| Default cache behavior | Applies to normal website paths unless a more specific behavior matches first. |
| Viewer protocol policy | Redirect HTTP visitors to HTTPS. |
| Allowed HTTP methods: GET, HEAD | The S3 website only needs to read files. POST and DELETE are unnecessary. |
| Cache policy `CachingOptimized` | Saves HTML and assets at edge locations according to AWS cache rules. |
| Function association | Runs the SPA rewrite on the default S3 behavior. |
| WAF disabled | No AWS Web Application Firewall was enabled for this stage. |
| Price class North America and Europe | CloudFront use is limited to those edge regions. It is suitable for this project and cost-conscious. |
| Default root object | When the browser requests `/`, CloudFront asks for `index.html`. |
| IPv6 enabled | Both IPv4 and IPv6 browser networks can reach the distribution. |
| S3 bucket policy | Allows CloudFront to read objects only for this distribution. |
| Distribution | The complete website delivery configuration. |

### How origin access control works

```text
Browser --> CloudFront
               |
               | Signed request with the distribution identity
               v
           Private S3 bucket
```

The bucket remains non-public. The bucket policy identifies this distribution ARN and permits `s3:GetObject`.

The S3 307 redirect problem was caused by using the wrong global origin endpoint. The regional endpoint fixed it:

```text
Wrong form: bucket.s3.amazonaws.com
Correct form: bucket.s3.eu-north-1.amazonaws.com
```

### C4 smoke tests

The following tests were performed:

```text
https://dw7gbvsk25qn0.cloudfront.net/
  --> 200 text/html

https://dw7gbvsk25qn0.cloudfront.net/cart
  --> 200 text/html from index.html through the SPA function
```

## C5: Add the ALB as an API origin

### AWS action

A second origin was added to the distribution:

- Origin ID: `ecom-sd-alb`
- Origin domain: `ecom-sd-alb-1613790838.eu-north-1.elb.amazonaws.com`
- Origin protocol: HTTP only
- HTTP port: `80`
- Origin response timeout: `60` seconds
- Origin keep-alive timeout: `5` seconds
- Custom header: `X-Origin-Verify: <48-character random secret>`

A behavior was added for:

```text
/v1/*
```

Behavior fields:

- Origin: `ecom-sd-alb`
- Viewer protocol: redirect HTTP to HTTPS
- Allowed methods: GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE
- Cache policy: `CachingDisabled`
- Origin request policy: `AllViewerExceptHostHeader`
- No CloudFront Function association

The exact CloudFront cache and origin request policy IDs are:

| Policy | AWS ID |
|---|---|
| Managed-CachingDisabled | `4135ea2d-6df8-44a3-9df3-4b5a84be39ad` |
| Managed-AllViewerExceptHostHeader | `b689b0a8-53d0-40ab-baf2-68738e2966ac` |

### Why this is needed

The frontend uses relative API paths:

```text
/v1/product/search
/v1/user/login
/v1/cart
/v1/checkout
/v1/orders
```

That means the browser sends all API calls to the CloudFront domain instead of directly naming the ALB.

Before C5:

```text
Browser --> CloudFront /v1/product
         --> default S3 behavior
         --> index.html
```

The browser tried `JSON.parse("<!doctype html>")` and produced:

```text
Unexpected token '<', "<!doctype "... is not valid JSON
```

After C5:

```text
Browser --> CloudFront /v1/product
         --> CloudFront /v1/* behavior
         --> ALB origin
         --> product FastAPI service
         --> JSON response
```

### Field explanations

| Field | Simple meaning |
|---|---|
| Origin domain | The DNS name of the backend load balancer. |
| HTTP only | CloudFront connects to the ALB using HTTP inside AWS on port 80. |
| HTTP port 80 | The ALB listener port receiving the CloudFront request. |
| Response timeout 60 | CloudFront waits up to 60 seconds for an API response. |
| Keep-alive 5 | CloudFront keeps an origin connection reusable for 5 seconds. |
| `X-Origin-Verify` | A private secret added to requests CloudFront sends to the ALB. Later Part D checks this secret. |
| Path pattern `/v1/*` | Matches every API URL beginning with `/v1/`. |
| Origin | The backend destination used for matching `/v1/*` requests. |
| Allowed methods | API calls may use GET, HEAD, OPTIONS, PUT, POST, PATCH, and DELETE. |
| CachingDisabled | Do not cache API responses. They may change with login, cart, and order state. |
| AllViewerExceptHostHeader | Forward browser headers, cookies, authorization, and query data, except the original `Host` header. The ALB listener receives the correct backend host context. |
| No function | API requests must keep `/v1/...` and return JSON, not become `/index.html`. |

### Why API responses must not be cached

A product catalog can be cached, but user-specific API results must not:

- `/v1/cart` differs per user;
- `/v1/orders` differs per user;
- `/v1/checkout` changes state and must not replay a result from cache;
- authorization and login data must stay current.

`CachingDisabled` is therefore required for `/v1/*`.

### How the origin secret works

A random 48-character secret was generated with:

```bash
openssl rand -hex 24
```

CloudFront adds this header to backend requests:

```text
X-Origin-Verify: <random secret>
```

Part D will configure the ALB listener to accept API traffic only when this secret is present.

The secret was temporarily stored at:

```text
/tmp/ecom-cf-origin-secret
```

The temporary file is only operational convenience. The durable Terraform or AWS setup should store the value deliberately in a secure local variable or configuration before Part D and future rebuilds.

### C5 smoke test

Before C5, this request returned HTML:

```text
GET https://dw7gbvsk25qn0.cloudfront.net/v1/product
Content-Type: text/html
```

After C5:

```text
GET https://dw7gbvsk25qn0.cloudfront.net/v1/product
Content-Type: application/json
Status: 200
Body: {"items":[...]}
```

This is also direct evidence that the request reached the ALB and returned backend JSON.

## Cache invalidation

A CloudFront invalidation was created for:

```text
/v1/*
```

Invalidation ID:

```text
IETET36YUHAWVFH43AT2X4TA1L
```

### Why this was needed

CloudFront had previously cached the HTML response for `/v1/*` when no API behavior existed. `CachingDisabled` and the new behavior were not enough to make all edge locations forget the old response immediately.

Invalidation tells CloudFront to remove matching cached entries. After deployment and invalidation, `/v1/product` returned JSON.

## Complete request journey

### Website request

```text
Laptop browser
  --> DNS lookup for CloudFront domain
  --> closest CloudFront edge location
  --> default cache behavior
  --> viewer-request SPA function
  --> private S3 origin
  --> HTML or JavaScript file
  --> browser displays React page
```

### SPA route request

```text
Laptop browser requests /cart
  --> CloudFront SPA function changes it to /index.html
  --> CloudFront gets index.html from S3
  --> React JavaScript reads /cart
  --> Cart page appears
```

### API request

```text
React calls /v1/cart
  --> browser sends it to the CloudFront domain
  --> CloudFront matches the /v1/* behavior
  --> CloudFront disables caching
  --> CloudFront forwards authorization and request body to ALB
  --> CloudFront adds X-Origin-Verify
  --> ALB listener routes to cart target group
  --> Cart FastAPI service responds
  --> CloudFront returns JSON to browser
```

### Browser JavaScript and JSON

The frontend API code uses `fetch('/v1/...')` and then calls `res.json()`.

This is the key contract:

```text
res.ok                 --> HTTP success
res.json()             --> response body must be valid JSON
Unexpected HTML        --> request went to the wrong origin or route
```

The HTML response came from S3 before C5 existed. It was not a FastAPI or product-data failure.

## Part C checklist

- [x] Private S3 bucket created.
- [x] React build uploaded to S3.
- [x] SPA rewrite function created and published.
- [x] CloudFront distribution created.
- [x] Default root object set to `index.html`.
- [x] Regional S3 origin configured.
- [x] Private S3 bucket policy installed.
- [x] SPA route smoke test passes.
- [x] ALB origin added to CloudFront.
- [x] `/v1/*` behavior added with caching disabled.
- [x] `X-Origin-Verify` secret header added.
- [x] `/v1/product` returns JSON through CloudFront.
- [ ] Full end-to-end browser test for registration, login, cart, checkout, and orders.
- [ ] Part D ALB locking still required.

## Operational commands

### Verify the website

```bash
export AWS_PAGER=""
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy

curl -I https://dw7gbvsk25qn0.cloudfront.net/
curl -I https://dw7gbvsk25qn0.cloudfront.net/cart
```

### Verify an API route

```bash
curl -i https://dw7gbvsk25qn0.cloudfront.net/v1/product
```

A valid API response should have:

```text
Content-Type: application/json
HTTP status: 200 or a meaningful FastAPI 4xx/5xx status
JSON body, not <!doctype html>
```

### Check distribution status

```bash
aws cloudfront get-distribution \
  --id E3DU6UBZ2A2CIC \
  --query 'Distribution.{Status:Status,DomainName:DomainName}' \
  --output table
```

### Check invalidation status

```bash
aws cloudfront get-invalidation \
  --distribution-id E3DU6UBZ2A2CIC \
  --id IETET36YUHAWVFH43AT2X4TA1L \
  --query 'Invalidation.Status' \
  --output text
```
