import os
import re
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Query, Request
from pymongo import AsyncMongoClient

from .models import SearchResult

# Reads the product database. product-service owns writes; this service never changes data.
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "products_db")

MAX_TERMS = 8
FIELD_WEIGHTS = {"title": 3, "category": 2, "description": 1}


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = AsyncMongoClient(MONGO_URL)
    app.state.products = client[MONGO_DB]["products"]
    yield
    await client.close()


app = FastAPI(title="search-service", lifespan=lifespan)


def split_terms(q: str) -> list[str]:
    return [re.escape(t) for t in q.lower().split()][:MAX_TERMS]


def build_match(terms, category, price_max, min_rating) -> dict:
    match: dict = {}
    # Every word must appear in at least one of the searchable fields.
    if terms:
        match["$and"] = [
            {"$or": [{field: {"$regex": term, "$options": "i"}} for field in FIELD_WEIGHTS]}
            for term in terms
        ]
    if category:
        match["category"] = category
    if price_max is not None:
        match["price"] = {"$lte": price_max}
    if min_rating is not None:
        match["rating"] = {"$gte": min_rating}
    return match


def relevance_score(terms) -> dict:
    """Title hits count more than category hits, which count more than description hits."""
    parts = [
        {"$cond": [{"$regexMatch": {"input": f"${field}", "regex": term, "options": "i"}}, weight, 0]}
        for term in terms
        for field, weight in FIELD_WEIGHTS.items()
    ]
    return {"$add": parts or [0]}


def build_sort(sort_by: str, has_query: bool) -> dict:
    if sort_by == "price_asc":
        return {"price": 1, "product_id": 1}
    if sort_by == "price_desc":
        return {"price": -1, "product_id": 1}
    if sort_by == "rating" or not has_query:
        return {"rating": -1, "product_id": 1}
    return {"_score": -1, "rating": -1, "product_id": 1}


@app.get("/health")
async def health(request: Request):
    await request.app.state.products.database.command("ping")
    return {"status": "ok"}


@app.get("/v1/product/search", response_model=SearchResult)
async def search_products(
    request: Request,
    q: str = Query("", max_length=100),
    category: str | None = None,
    priceMax: float | None = Query(None, ge=0),
    minRating: float | None = Query(None, ge=0, le=5),
    sortBy: Literal["", "relevance", "rating", "price_asc", "price_desc"] = "",
    skip: int = Query(0, ge=0),
    limit: int = Query(12, ge=1, le=100),
):
    terms = split_terms(q)
    pipeline = [
        {"$match": build_match(terms, category, priceMax, minRating)},
        {"$addFields": {"_score": relevance_score(terms)}},
        {"$sort": build_sort(sortBy, bool(terms))},
        {
            "$facet": {
                "items": [{"$skip": skip}, {"$limit": limit}, {"$project": {"_id": 0, "_score": 0}}],
                "total": [{"$count": "n"}],
            }
        },
    ]
    cursor = await request.app.state.products.aggregate(pipeline)
    result = (await cursor.to_list(length=1))[0]
    total = result["total"][0]["n"] if result["total"] else 0
    return {"items": result["items"], "total": total, "skip": skip, "limit": limit}
