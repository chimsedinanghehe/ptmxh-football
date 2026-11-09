import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from neo4j import Driver, GraphDatabase


def driver_from_env() -> Driver:
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD")
    if not password or password == "CHANGE_ME_NOW":
        raise ValueError("Set a non-placeholder NEO4J_PASSWORD in .env/environment")
    return GraphDatabase.driver(uri, auth=(user, password))


@contextmanager
def neo4j_driver() -> Iterator[Driver]:
    driver = driver_from_env()
    try:
        driver.verify_connectivity()
        yield driver
    finally:
        driver.close()


def initialize_schema(driver: Driver, database: str | None = None) -> None:
    database = database or os.getenv("NEO4J_DATABASE", "neo4j")
    script = Path(__file__).with_name("neo4j_schema.cypher").read_text(encoding="utf-8")
    statements = [statement.strip() for statement in script.split(";") if statement.strip()]
    with driver.session(database=database) as session:
        for statement in statements:
            session.run(statement).consume()

