# How the project works (API, product service, MongoDB, Docker)

The state described here is what exists **right now**. Plans for later stages are marked clearly.

## 1. The big picture

```mermaid
flowchart LR
    B[Browser<br/>React app<br/>localhost:5173] -->|HTTP /v1/product...| V[Vite dev server<br/>proxy]
    V -->|HTTP /v1/product/search| S[search-service<br/>FastAPI<br/>localhost:8002]
    V -->|HTTP /v1/user/...| U[user-service<br/>FastAPI<br/>localhost:8003]
    U -->|MySQL protocol<br/>TCP 3306| Y[(MySQL<br/>Docker container<br/>localhost:3306)]
    V -->|HTTP /v1/cart/... + token| C[cart-service<br/>FastAPI<br/>localhost:8004]
    C -->|PostgreSQL protocol<br/>TCP 5432| G[(PostgreSQL<br/>Docker container<br/>localhost:5432)]
    C -->|HTTP: product details| P
    C -->|HTTP: available stock| N[inventory-service<br/>FastAPI<br/>localhost:8008]
    V -->|HTTP /v1/inventory| N
    N -->|PostgreSQL protocol| G
    V -->|HTTP /v1/payment + token| Z[payment-service<br/>FastAPI<br/>localhost:8006]
    Z -->|PostgreSQL protocol| G
    V -->|HTTP /v1/checkout + token| K[checkout-service<br/>FastAPI<br/>localhost:8005]
    K -->|HTTP: cart, prices| C
    K -->|HTTP: reserve, commit, release| N
    K -->|HTTP: charge card| Z
    K -->|HTTP: create order, set status| O[order-status-service<br/>FastAPI<br/>localhost:8007]
    V -->|HTTP /v1/orders + token| O
    O -->|MySQL protocol| Y
    V -->|HTTP /v1/product/...| P[product-service<br/>FastAPI<br/>localhost:8001]
    S -->|MongoDB protocol| M[(MongoDB<br/>Docker container<br/>localhost:27017)]
    P -->|MongoDB protocol<br/>TCP 27017| M
    E[mongo-express<br/>web GUI<br/>localhost:8081] -->|MongoDB protocol| M
```

Thirteen separate running programs:

| Program | What it is | Runs as | Port |
|---|---|---|---|
| **React frontend** | the shop UI in your browser | Vite dev server (Node process) | 5173 |
| **product-service** | the backend API for products (reads and writes) | Python/FastAPI process in your `.venv` | 8001 |
| **search-service** | the backend API for searching products (read-only) | Python/FastAPI process in your `.venv` | 8002 |
| **user-service** | register, login, who-am-I; issues login tokens (JWT) | Python/FastAPI process in your `.venv` | 8003 |
| **MySQL** | databases for users and orders | Docker container | 3306 |
| **cart-service** | each user's shopping cart; checks the login token | Python/FastAPI process in your `.venv` | 8004 |
| **PostgreSQL** | database for carts (inventory joins it later) | Docker container | 5432 |
| **payment-service** | charges an order once (idempotent), mock gateway; stores only the last 4 card digits | Python/FastAPI process in your `.venv` | 8006 |
| **inventory-service** | live stock per product; hold (reserve), sell (commit) or give back (release) stock | Python/FastAPI process in your `.venv` | 8008 |
| **order-status-service** | owns all orders and their status history; moves paid orders through shipping steps on a timer | Python/FastAPI process in your `.venv` | 8007 |
| **checkout-service** | runs a purchase step by step (cart, prices, stock hold, order, payment, commit or release); has no database | Python/FastAPI process in your `.venv` | 8005 |
| **MongoDB** | the database server | Docker container | 27017 |
| **mongo-express** | web page to browse MongoDB | Docker container | 8081 |

They are all on your Mac for now, but they are **separate programs that talk over the network** (to `localhost`), exactly as they would if they were on different machines.

## 2. Terms in plain words

- **Server / service:** a program that waits for requests and answers them. "Server" can mean the program or the machine it runs on; here it means the program.
- **API:** the list of URLs a service answers, and what it returns. It is the "menu" other programs order from.
- **Endpoint:** one URL on that menu, e.g. `GET /v1/product/P1001`.
- **Port:** a numbered door on a machine. One machine can run many servers; the port says which one you want.
- **HTTP/JSON:** how the browser and the service talk. A request goes in, a JSON answer comes back.
- **Database server:** MongoDB, a program only your backend talks to.

## 3. The endpoints (product-service)

| Method | URL | Does |
|---|---|---|
| GET | `/health` | confirms the service and its database connection work |
| GET | `/v1/product?category=&skip=&limit=` | a page of products (returns `items` and `total`) |
| GET | `/v1/product/{product_id}` | one product (404 if missing) |
| POST | `/v1/product` | create (409 if the id exists, 422 if invalid) |
| PATCH | `/v1/product/{product_id}` | change some fields |
| DELETE | `/v1/product/{product_id}` | delete (204) |

Interactive docs for these: http://127.0.0.1:8001/docs

Code: [main.py](../services/product-service/app/main.py), [models.py](../services/product-service/app/models.py), [seed.py](../services/product-service/app/seed.py).

## 4. Following one request end to end

You open a product page. The browser needs product `P1001`.

```
1. Browser          GET http://localhost:5173/v1/product/P1001
2. Vite proxy       sees the path starts with /v1/product -> forwards it to localhost:8001
3. product-service  receives GET /v1/product/P1001
4. product-service  asks MongoDB:  find one document where product_id = "P1001"
5. MongoDB          finds it using the product_id index, returns it
6. product-service  turns it into JSON (checks it against the Product model)
7. Vite proxy       passes the JSON back
8. Browser          React draws the page
```

The browser **never talks to MongoDB**. Only the product service knows the database exists. That is intentional: the database holds all the data, so only trusted backend code should be allowed to reach it.

### Why a proxy?
The browser only knows one address (`localhost:5173`). The Vite proxy forwards `/v1/product/search...` to the search service and the rest of `/v1/product...` to the product service, so the browser doesn't need to know other ports (and avoids CORS problems). The more specific path is listed first, because the first match wins. In AWS this job is done by the **load balancer (ALB)** with path rules. That is why the paths look like `/v1/product`: the same rule works in both places.

## 4b. What is real and what is still mock

| Feature | Source today |
|---|---|
| Product detail page | **product-service -> MongoDB** (real) |
| Product list, search, filters, sort, paging | **search-service -> MongoDB** (real, done server-side) |
| Register, login, session | **user-service -> MySQL** (real; passwords stored as salted scrypt hashes, login returns a signed JWT) |
| Cart | **cart-service -> PostgreSQL** (real; the user is read from the login token, product details come from product-service) |
| Stock levels | **inventory-service -> PostgreSQL (`inventory_db`)** (real; the shop and the cart read live stock from here. The `qty` in MongoDB is only a starting value) |
| Payment | **payment-service -> PostgreSQL (`payment_db`)** (real; only checkout-service calls it, with the total it computed itself) |
| Checkout | **checkout-service** (real; reads the cart, takes current prices, holds then sells stock, charges the card, retries are safe through an `Idempotency-Key`) |
| Orders and their status | **order-status-service -> MySQL (`orders_db`)** (real; status moves forward on a server timer) |
| Stock changes from checkout | **inventory-service** (real; a hold is made first, sold on success, released on failure) |

## 5. Where the data comes from

1. At startup, product-service reads [seed.py](../services/product-service/app/seed.py) and **inserts only the products that are missing** from MongoDB.
2. Every request after that is answered from MongoDB.
3. MongoDB stores its files in a Docker volume (`mongo-data`), so the data survives restarts. `docker compose down -v` deletes it.

---

# Your questions answered

## Q1. "Product service is on one server and MongoDB on another. The frontend has API endpoints which call the product service, which calls the MongoDB server. Is that right?"

**Almost, with one correction about the frontend.**

- Yes: the product service and MongoDB are two separate programs, each listening on its own port. The product service calls MongoDB over the network, just as it would if they were on different machines.
- Yes: the flow is frontend -> product service -> MongoDB.
- Correction: the **endpoints belong to the product service, not the frontend**. The frontend is only a *client*: it calls the product service's endpoints. The browser (frontend) never calls MongoDB.

Where they live:

| | Now (your Mac) | Later (AWS) |
|---|---|---|
| Frontend | Vite dev server | static files on S3 + CloudFront |
| product-service | process in `.venv` | container on ECS Fargate |
| MongoDB | Docker container | a MongoDB container on Fargate, or DocumentDB |

The service finds the database through one setting, `MONGO_URL`. Locally it is `mongodb://localhost:27017`. In AWS it would be the database's address. The code doesn't change.

## Q2. "What if we use AWS DocumentDB instead? What is the difference?"

**DocumentDB is not MongoDB.** It is Amazon's own database that **pretends to be MongoDB**: it understands the MongoDB protocol, so the same `pymongo` code and tools can connect to it. Under the hood it is a different engine.

| | MongoDB (our Docker container) | AWS DocumentDB |
|---|---|---|
| Who makes it | MongoDB Inc. | Amazon |
| Where it runs | anywhere (your laptop, any server) | **only in AWS** |
| Who looks after it | **you** (install, backup, updates, failover) | **AWS** (managed: backups, patching, replicas, failover) |
| Cost | free software; you pay only for the machine it runs on | paid per instance-hour plus storage and I/O, and it runs until you delete it |
| Features | the full MongoDB feature set | a large subset; some operators and features behave differently or are missing, so check AWS's compatibility notes |
| Connecting | plain `mongodb://host:27017` | needs TLS and a username/password, and it only accepts connections from inside your VPC |
| Change streams (for our CDC stage) | work once MongoDB is a replica set | supported, but must be switched on |

**For this project:** running MongoDB in a container on Fargate is the cheaper learning choice. DocumentDB teaches "managed database" concepts, but costs more and has a minimum instance size. Our `product-service` would work with both, and we would only change `MONGO_URL` and add TLS settings.

(A third option you may hear about is **MongoDB Atlas**, MongoDB Inc.'s own managed cloud service. It is not in our plan.)

## Q3. "Explain docker compose in simple terms"

**Docker** runs a program inside an isolated box called a **container**, so it behaves the same on any machine and you don't install it into your Mac.

- An **image** is the recipe or template (for example `mongo:7`).
- A **container** is a running copy made from an image.

**Docker Compose** is a single file ([docker-compose.yml](../docker-compose.yml)) that describes **several containers that should run together** and how they connect. One command, `docker compose up -d`, starts them all.

Here is our file section by section:

```yaml
services:                      # the list of containers to run
  mongo:                       # a container we named "mongo"
    image: mongo:7             # create it from the official MongoDB 7 image
    ports:
      - "27017:27017"          # your Mac's port 27017 -> the container's port 27017
    volumes:
      - mongo-data:/data/db    # keep the database files on a Docker disk that survives restarts
    healthcheck: ...           # a test Docker repeats to know whether MongoDB is ready

  product-service:             # (defined for later; we run this service from .venv for now)
    build: ./services/product-service   # build the image from our own code + Dockerfile
    environment:
      MONGO_URL: mongodb://mongo:27017  # settings passed into the container
    ports:
      - "8001:8000"
    depends_on:
      mongo:
        condition: service_healthy      # don't start until mongo is healthy

  mongo-express:               # the web GUI
    image: mongo-express:1
    ports:
      - "127.0.0.1:8081:8081"  # reachable only from your own Mac
    environment:
      ME_CONFIG_MONGODB_URL: mongodb://mongo:27017  # where to find the database

volumes:
  mongo-data:                  # declares the named disk used above
```

### What each keyword means
| Keyword | Meaning |
|---|---|
| `services` | each entry is one container |
| `image` | download and use this ready-made image |
| `build` | make an image from our own code (using a `Dockerfile`) |
| `ports: "A:B"` | open door **A** on your Mac and send it to door **B** inside the container |
| `volumes` | storage outside the container so data isn't lost when the container is removed |
| `environment` | settings (like `MONGO_URL`) given to the program inside |
| `depends_on` | start order: wait for another container first |
| `healthcheck` | how Docker decides a container is actually ready, not just started |

### How the containers talk to each other
Compose puts all its containers on a private virtual network, and **each service name works as a hostname**. That is why mongo-express uses `mongodb://mongo:27017`: inside that network, `mongo` means "the MongoDB container". Port 27017 there is the container's own port.

Two different "addresses" for the same MongoDB:

| Who is connecting | Address | Why |
|---|---|---|
| a container in the compose network (mongo-express) | `mongo:27017` | service name on the private network |
| a program on your Mac (product-service in `.venv`, the GUI in your browser) | `localhost:27017` | the `ports:` line opened that door on your Mac |

```
Your Mac
 |-- Browser ----> localhost:8081 --(ports)--> [mongo-express container]
 |                                                    |  mongo:27017 (private network)
 |-- product-service (.venv) -> localhost:27017 --(ports)--> [mongo container]
```

### Useful commands
```bash
docker compose up -d              # start everything in the background
docker compose ps                 # what is running
docker compose logs -f mongo      # watch a container's output
docker compose stop               # stop (data kept)
docker compose down               # remove containers (data kept in the volume)
docker compose down -v            # remove containers AND the data volume
```

## Summary of today's confusion points

1. Endpoints belong to the **service**; the frontend is a client. The browser never talks to the database.
2. DocumentDB is Amazon's MongoDB-**compatible** managed database, not MongoDB itself. It is paid, runs only in AWS, and needs less maintenance but supports fewer features.
3. Compose describes containers that run together; each section is one container, `ports` opens doors to your Mac, and service names are the hostnames used between containers.
