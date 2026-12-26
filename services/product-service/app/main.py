import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request
from pymongo import ASCENDING, AsyncMongoClient, UpdateOne
from pymongo.errors import DuplicateKeyError

from .models import ProductIn, ProductPage, ProductUpdate
from .seed import seed_products

MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "products_db")
SEED_ON_STARTUP = os.getenv("SEED_ON_STARTUP", "true").lower() == "true"

NO_ID = {"_id": 0}


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = AsyncMongoClient(MONGO_URL)
    products = client[MONGO_DB]["products"]
    await products.create_index("product_id", unique=True)
    await products.create_index([("category", ASCENDING), ("price", ASCENDING)])
    await products.create_index([("title", "text"), ("description", "text")])
    if SEED_ON_STARTUP:
        # Only inserts missing products, so edits made through the API are kept.
        ops = [UpdateOne({"product_id": d["product_id"]}, {"$setOnInsert": d}, upsert=True) for d in seed_products()]
        await products.bulk_write(ops)
    app.state.products = products
    yield
    await client.close()


app = FastAPI(title="product-service", lifespan=lifespan)


def collection(request: Request):
    return request.app.state.products


@app.get("/health")
async def health(request: Request):
    await collection(request).database.command("ping")
    return {"status": "ok"}


@app.get("/v1/product", response_model=ProductPage)
async def list_products(
    request: Request,
    category: str | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    query = {"category": category} if category else {}
    products = collection(request)
    cursor = products.find(query, NO_ID).sort("product_id", ASCENDING).skip(skip).limit(limit)
    return {"items": await cursor.to_list(length=limit), "total": await products.count_documents(query)}


@app.get("/v1/product/{product_id}", response_model=ProductIn)
async def get_product(request: Request, product_id: str):
    product = await collection(request).find_one({"product_id": product_id}, NO_ID)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@app.post("/v1/product", response_model=ProductIn, status_code=201)
async def create_product(request: Request, body: ProductIn):
    doc = body.model_dump()
    try:
        await collection(request).insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="product_id already exists")
    return doc


@app.patch("/v1/product/{product_id}", response_model=ProductIn)
async def update_product(request: Request, product_id: str, body: ProductUpdate):
    changes = body.model_dump(exclude_unset=True)
    products = collection(request)
    if changes:
        result = await products.update_one({"product_id": product_id}, {"$set": changes})
        if result.matched_count == 0:
            raise HTTPException(status_code=404, detail="Product not found")
    product = await products.find_one({"product_id": product_id}, NO_ID)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@app.delete("/v1/product/{product_id}", status_code=204)
async def delete_product(request: Request, product_id: str):
    result = await collection(request).delete_one({"product_id": product_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Product not found")
