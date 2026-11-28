"""Initialize accounts for a project-local MongoDB instance."""

import os

from pymongo import MongoClient
from pymongo.errors import OperationFailure


def setup():
    endpoint = "127.0.0.1:" + os.environ["MONGO_PORT"]
    password = os.environ["MONGO_ADMIN_SECRET"]
    with MongoClient(endpoint, timeoutMS=3000) as local:
        try:
            local.admin.command("createUser", "local_admin", pwd=password, roles=["userAdminAnyDatabase"])
        except OperationFailure as error:
            if error.code != 13:
                raise
    with MongoClient(endpoint, username="local_admin", password=password, authSource="admin", timeoutMS=3000) as admin:
        db = admin["incident_routing"]
        if not db.command("usersInfo", "incident_local")["users"]:
            db.command("createUser", "incident_local", pwd=os.environ["MONGO_SECRET"], roles=["readWrite"])


if __name__ == "__main__":
    setup()
