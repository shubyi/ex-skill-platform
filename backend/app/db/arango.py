from arango import ArangoClient
from arango.database import StandardDatabase

from app.core.config import get_settings


def get_arango_db() -> StandardDatabase:
    settings = get_settings()
    client = ArangoClient(hosts=settings.arango_url)
    sys_db = client.db("_system", username=settings.arango_user, password=settings.arango_password)
    if not sys_db.has_database(settings.arango_db):
        sys_db.create_database(settings.arango_db)
    return client.db(settings.arango_db, username=settings.arango_user, password=settings.arango_password)
