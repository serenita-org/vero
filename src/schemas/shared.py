from enum import Enum
from typing import NewType

import msgspec

UpperCaseForkString = NewType("UpperCaseForkString", str)


class Fork(Enum):
    ELECTRA = "electra"
    FULU = "fulu"
    GLOAS = "gloas"

    def to_uppercase(self) -> UpperCaseForkString:
        return UpperCaseForkString(self.name)


class BuilderRequestAuth(msgspec.Struct):
    data: str
    slot: str


class SignedBuilderRequestAuth(msgspec.Struct):
    message: BuilderRequestAuth
    signature: str
