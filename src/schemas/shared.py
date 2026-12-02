from enum import Enum

import msgspec


class Fork(Enum):
    ELECTRA = "electra"
    FULU = "fulu"
    GLOAS = "gloas"


class BuilderRequestAuth(msgspec.Struct):
    data: str
    slot: str


class SignedBuilderRequestAuth(msgspec.Struct):
    message: BuilderRequestAuth
    signature: str
