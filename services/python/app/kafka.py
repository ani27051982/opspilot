# Author: Animesh Kumar Dubey
"""Kafka clients for the workers; TLS and SASL settings come from the environment."""

from __future__ import annotations

import base64
import json
import os
import time
from collections.abc import Callable
from datetime import UTC
from typing import Any, Protocol

from confluent_kafka import Consumer as KafkaConsumer
from confluent_kafka import Producer as KafkaProducer


class Message(Protocol):
    def error(self) -> Any: ...
    def value(self) -> bytes | None: ...
    def key(self) -> bytes | None: ...
    def topic(self) -> str: ...
    def partition(self) -> int: ...
    def offset(self) -> int: ...


class Consumer(Protocol):
    def subscribe(self, topics: list[str]) -> None: ...
    def consume(self, num_messages: int, timeout: float) -> list[Message]: ...
    def commit(self, *, offsets: list[Any], asynchronous: bool) -> Any: ...
    def seek(self, partition: Any) -> None: ...
    def close(self) -> None: ...


class Producer(Protocol):
    def produce(self, topic: str, value: bytes, key: bytes | None, on_delivery: Callable) -> None: ...
    def flush(self, timeout: float) -> int: ...


def aws_token(_config: str) -> tuple[str, float]:
    """A signed request for Amazon MSK, and when it ends."""
    from aws_msk_iam_sasl_signer import MSKAuthTokenProvider

    region = os.getenv("AWS_REGION") or os.environ["AWS_DEFAULT_REGION"]
    token, ends_ms = MSKAuthTokenProvider.generate_auth_token(region)
    return token, ends_ms / 1000


def google_token(_config: str) -> tuple[str, float]:
    """The access token of the Google service account, in the form Managed Kafka expects."""
    import google.auth
    from google.auth.transport.requests import Request

    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    credentials.refresh(Request())
    ends = credentials.expiry.replace(tzinfo=UTC).timestamp()

    def part(value: str | dict[str, Any]) -> str:
        text = value if isinstance(value, str) else json.dumps(value)
        return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")

    header = {"typ": "JWT", "alg": "GOOG_OAUTH2_TOKEN"}
    claims = {
        "exp": ends,
        "iat": time.time(),
        "iss": "Google",
        "sub": credentials.service_account_email,
    }
    return ".".join((part(header), part(claims), part(credentials.token))), ends


CLOUD_TOKENS = {"AWS_MSK_IAM": aws_token, "GCP_IAM": google_token}


def client_config(env: dict[str, str] | None = None) -> dict[str, Any]:
    env = dict(os.environ) if env is None else env
    config: dict[str, Any] = {
        "bootstrap.servers": env.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:19093"),
        "security.protocol": env.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT"),
    }
    mechanism = env.get("KAFKA_SASL_MECHANISM", "PLAIN")
    if config["security.protocol"].startswith("SASL") and mechanism in CLOUD_TOKENS:
        # Managed Kafka on AWS and Google Cloud: the pod's own cloud identity signs in.
        config["sasl.mechanism"] = "OAUTHBEARER"
        config["oauth_cb"] = CLOUD_TOKENS[mechanism]
    elif config["security.protocol"].startswith("SASL"):
        config["sasl.mechanism"] = mechanism
        config["sasl.username"] = env.get("KAFKA_SASL_USERNAME", "")
        config["sasl.password"] = env.get("KAFKA_SASL_PASSWORD", "")
    return config


def consumer(group: str) -> Consumer:
    return KafkaConsumer(
        {
            **client_config(),
            "group.id": group,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
            # A topic that appears after the start is found within half a minute, not five.
            "topic.metadata.refresh.interval.ms": 30_000,
        }
    )


def producer() -> Producer:
    return KafkaProducer({**client_config(), "enable.idempotence": True})


class DeliveryError(RuntimeError):
    """Kafka did not take a message in time."""


def send_and_wait(client: Producer, topic: str, value: bytes, key: bytes | None) -> None:
    """Send one message and return only when the broker has it."""
    failures: list[Any] = []
    client.produce(topic, value=value, key=key, on_delivery=lambda error, _: error and failures.append(error))
    if client.flush(10.0) > 0 or failures:
        raise DeliveryError(f"Kafka did not accept a message for {topic}: {failures or 'no answer'}")
