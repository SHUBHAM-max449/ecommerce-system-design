# MongoDB: the concepts you need

Everything here uses examples from this project (`products_db.products`).

## 1. What MongoDB is

MongoDB is a **database server**: a program that runs all the time, listens on a network port (default `27017`), and stores and returns data when other programs ask for it.

It is a **document database**. Instead of tables with rows and fixed columns (like MySQL or PostgreSQL), it stores **documents**, which look like JSON objects:

```json
{
  "product_id": "P1001",
  "title": "MacBook Pro 14\"",
  "category": "electronics",
  "price": 1999,
  "qty": 5,
  "specifications": { "RAM": "16GB", "Storage": "512GB SSD" }
}
```

## 2. The vocabulary (SQL vs MongoDB)

| MongoDB | SQL equivalent | In this project |
|---|---|---|
| **Database** | Database | `products_db` |
| **Collection** | Table | `products` |
| **Document** | Row | one product, e.g. `P1001` |
| **Field** | Column | `title`, `price`, ... |
| **Index** | Index | `product_id`, `category + price`, text index |
| `_id` | Primary key | auto-generated unique id on every document |

One MongoDB server can hold many databases. A database holds many collections. A collection holds many documents.

## 3. Why use it for products

Different products have different attributes. A laptop has RAM and processor, a book has author and ISBN, a shirt has size and colour.

- In SQL you would need a column for every possible attribute (most empty), or a separate table per type.
- In MongoDB each document carries its own fields. The `specifications` field is simply a nested object that differs per product, and no schema change is needed to add a new product type.

This flexibility is why the design in the course picks MongoDB for the product catalogue.

## 4. JSON vs BSON

You write and read JSON. MongoDB stores it internally as **BSON** (Binary JSON), which adds types such as dates, integers vs decimals, and binary data, and is faster to scan. You normally don't need to think about it.

## 5. Everyday operations (CRUD)

Shown in `mongosh` (the MongoDB shell). The Python equivalents are in [main.py](../services/product-service/app/main.py).

| Action | mongosh | Used by |
|---|---|---|
| Create | `db.products.insertOne({...})` | `POST /v1/product` |
| Read one | `db.products.findOne({product_id: "P1001"})` | `GET /v1/product/{id}` |
| Read many | `db.products.find({category: "books"})` | `GET /v1/product?category=books` |
| Update | `db.products.updateOne({product_id: "P1001"}, {$set: {price: 1899}})` | `PATCH /v1/product/{id}` |
| Delete | `db.products.deleteOne({product_id: "P1001"})` | `DELETE /v1/product/{id}` |
| Count | `db.products.countDocuments({})` | list endpoint's `total` |

### Querying
- **Filter:** the first argument, `{category: "books", price: {$lt: 30}}` (`$lt` = less than).
- **Projection:** the second argument chooses which fields to return. We use `{_id: 0}` to hide the internal id.
- **Sort / skip / limit:** `.sort("product_id", 1).skip(20).limit(10)`. This is how paging works.

### Update operators
`$set` changes only the named fields. `$inc` adds to a number. `$setOnInsert` sets fields only when a new document is created.

### Upsert
`upsert=True` means "update if it exists, insert if it doesn't". At startup the service upserts every seed product with `$setOnInsert`: missing products are added, and existing ones are left untouched.

## 6. Indexes

An index is a sorted lookup structure that makes queries fast. Without one, MongoDB reads every document (a "collection scan").

| Index | Why |
|---|---|
| `_id` | always exists |
| `product_id` (**unique**) | fast lookup by product id, and rejects duplicates (that is the HTTP 409) |
| `category + price` | fast "electronics under $500" queries |
| `title + description` (**text**) | word search; it will back `search-service` |

Indexes make reads faster and writes slightly slower, and they use memory.

## 7. Aggregation

A pipeline of steps for analysis. Example used to show the category summary:

```js
db.products.aggregate([
  { $group: { _id: "$category", n: { $sum: 1 }, avg_price: { $avg: "$price" } } },
  { $sort: { _id: 1 } }
])
```

## 8. Replica sets, transactions and change streams (later stages)

- **Replica set:** several MongoDB servers holding copies of the same data, with one primary and the rest secondaries. It gives high availability (if the primary dies, another takes over).
- **Change streams:** a live feed of changes in a collection ("this document was updated"). We use this later to keep OpenSearch in sync with MongoDB. **They require a replica set**, even a single-node one. Our current Docker MongoDB is a plain single server, so we will switch it to a one-node replica set in the robust stage.
- **Transactions:** a single document update is always atomic. Updates across several documents need multi-document transactions, which also need a replica set. This is one reason inventory and orders live in SQL databases instead.

## 9. Connecting: the connection string

```
mongodb://localhost:27017
```
`mongodb://` is the protocol, `localhost` is the server's address, `27017` is its port. Cloud versions add a user, password and options, for example `mongodb://user:pass@host:27017/?tls=true`.

The app uses a **driver** (library) to speak this protocol. For Python it is `pymongo`. Our service reads the address from the `MONGO_URL` environment variable, so the same code runs locally and in AWS by changing only that value.

## 10. Tools to look at the data

| Tool | How |
|---|---|
| Web GUI (mongo-express) | http://127.0.0.1:8081 |
| Shell | `docker compose exec mongo mongosh products_db` |
| Desktop app | MongoDB Compass (optional) |

## 11. When MongoDB is the right (and wrong) choice

**Good for:** product catalogues, content, user profiles, data with varied or evolving shapes, read-heavy lookups by key.

**Not ideal for:** money and stock counts that need strict multi-row consistency (we use PostgreSQL and MySQL for carts, inventory and orders), and data with many relationships that you join constantly.

## 12. Licence note

The MongoDB we run is **MongoDB Community Edition**, free to use. Its licence (SSPL) is "source-available" rather than a classic open-source licence, which doesn't matter for learning.
