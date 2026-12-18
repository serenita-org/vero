import logging
from pathlib import Path
from typing import Annotated

import msgspec

from duty_types import AttesterDuties, ProposerDuties, SyncDuties
from spec.common import Epoch

DutyDependentRoot = Annotated[str, msgspec.Meta(pattern="^0x[a-fA-F0-9]{64}$")]


def _load_bytes_from_fp(fp: Path) -> bytes:
    with Path.open(fp, "rb") as f:
        return f.read()


def _save_bytes_to_fp(bytes_: bytes, fp: Path) -> None:
    with Path.open(fp, "wb") as f:
        f.write(bytes_)


class DutyCache:
    attester_duties_fname = "cache_attester_duties.json"
    attester_dep_roots_fname = "cache_attester_dependent_roots.json"
    proposer_duties_fname = "cache_proposer_duties.json"
    proposer_dep_roots_fname = "cache_proposer_dependent_roots.json"
    sync_duties_fname = "cache_sync_duties.json"

    def __init__(self, data_dir: str) -> None:
        self.logger = logging.getLogger(self.__class__.__name__)
        self.data_dir = Path(data_dir)
        self.json_encoder = msgspec.json.Encoder()

    def load_attester_duties(
        self,
    ) -> tuple[
        AttesterDuties,
        dict[Epoch, DutyDependentRoot],
    ]:
        duties = msgspec.json.decode(
            _load_bytes_from_fp(self.data_dir / self.attester_duties_fname),
            type=AttesterDuties,
        )
        dependent_roots = msgspec.json.decode(
            _load_bytes_from_fp(self.data_dir / self.attester_dep_roots_fname),
            type=dict[Epoch, DutyDependentRoot],
        )
        return duties, dependent_roots

    def cache_attester_duties(
        self,
        duties: AttesterDuties,
        dependent_roots: dict[Epoch, DutyDependentRoot],
    ) -> None:
        _save_bytes_to_fp(
            bytes_=self.json_encoder.encode(duties),
            fp=self.data_dir / self.attester_duties_fname,
        )
        _save_bytes_to_fp(
            bytes_=self.json_encoder.encode(dependent_roots),
            fp=self.data_dir / self.attester_dep_roots_fname,
        )

    def load_proposer_duties(
        self,
    ) -> tuple[
        ProposerDuties,
        dict[Epoch, DutyDependentRoot],
    ]:
        duties = msgspec.json.decode(
            _load_bytes_from_fp(self.data_dir / self.proposer_duties_fname),
            type=ProposerDuties,
        )
        dependent_roots = msgspec.json.decode(
            _load_bytes_from_fp(self.data_dir / self.proposer_dep_roots_fname),
            type=dict[Epoch, DutyDependentRoot],
        )
        return duties, dependent_roots

    def cache_proposer_duties(
        self,
        duties: ProposerDuties,
        dependent_roots: dict[Epoch, DutyDependentRoot],
    ) -> None:
        _save_bytes_to_fp(
            bytes_=self.json_encoder.encode(duties),
            fp=self.data_dir / self.proposer_duties_fname,
        )
        _save_bytes_to_fp(
            bytes_=self.json_encoder.encode(dependent_roots),
            fp=self.data_dir / self.proposer_dep_roots_fname,
        )

    def load_sync_duties(self) -> SyncDuties:
        return msgspec.json.decode(
            _load_bytes_from_fp(self.data_dir / self.sync_duties_fname),
            type=SyncDuties,
        )

    def cache_sync_duties(
        self,
        duties: SyncDuties,
    ) -> None:
        _save_bytes_to_fp(
            bytes_=self.json_encoder.encode(duties),
            fp=self.data_dir / self.sync_duties_fname,
        )
