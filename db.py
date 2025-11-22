from typing import Optional

from flask import current_app, g
from pymongo import MongoClient


def get_client() -> MongoClient:
    """Return the shared Mongo client for the current application context."""
    if "mongo_client" not in g:
        mongo_uri = current_app.config["MONGO_URI"]
        g.mongo_client = MongoClient(mongo_uri)
    return g.mongo_client


def get_db():
    """Return the database defined in the Mongo URI."""
    client = get_client()
    return client.get_database()


def close_db(e: Optional[BaseException] = None):
    """Close the Mongo client when the app context is torn down."""
    client: Optional[MongoClient] = g.pop("mongo_client", None)
    if client is not None:
        client.close()


