# Changelog

___

## v1.5.0 { id="v1.5.0" }

<small>December 29, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.5.0){:target="_blank"}

#### Features

- Add support for the Gloas fork
- Schedule Glamsterdam on Ethereum mainnet
- Add support for [EIP-8261](https://eips.ethereum.org/EIPS/eip-8261): use scheduled gas limit defaults after Gloas while honoring explicit operator settings
- Add `--builder-urls` flag
- Add `--builder-min-bid` flag
- Add `--builder-max-execution-payment` flag
- Add support for auth data overrides in builder URLs
- Make beacon node and remote signer timeouts configurable
- Remove support for the Electra fork
- Use Lodestar-Z for SSZ encoding, decoding, and hash tree roots via `ssz-z-python`

#### Bugfixes

- Fix race condition in duties update logic ([#339](https://github.com/serenita-org/vero/pull/339))
- Fix voluntary exit signature domain in Keymanager API ([#336](https://github.com/serenita-org/vero/pull/336))
- Cancel pending produce_attestation_data tasks ([#367](https://github.com/serenita-org/vero/pull/367))
- Fix IPv4-mapped IPv6 builder auth data formatting across Python versions ([#380](https://github.com/serenita-org/vero/pull/380))
- Prevent incorrect premature PTC attestations ([#403](https://github.com/serenita-org/vero/pull/403))
- Fix PTC dependent root at Gloas activation ([#405](https://github.com/serenita-org/vero/pull/405))

___

## v1.5.0-rc.1 { id="v1.5.0-rc.1" }

<small>December 1, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.5.0-rc.1){:target="_blank"}

#### Features

- Add support for the Gloas fork
- Add support for [EIP-8261](https://eips.ethereum.org/EIPS/eip-8261): use scheduled gas limit defaults after Gloas while honoring explicit operator settings
- Add `--builder-urls` flag
- Add `--builder-min-bid` flag
- Add `--builder-max-execution-payment` flag
- Use Lodestar-Z for SSZ encoding, decoding, and hash tree roots via `ssz-z-python`

#### Bugfixes

- Fix race condition in duties update logic ([#339](https://github.com/serenita-org/vero/pull/339))
- Fix voluntary exit signature domain in Keymanager API ([#336](https://github.com/serenita-org/vero/pull/336))
- Cancel pending produce_attestation_data tasks ([#367](https://github.com/serenita-org/vero/pull/367))
- Fix IPv4-mapped IPv6 builder auth data formatting across Python versions ([#380](https://github.com/serenita-org/vero/pull/380))

___

## [yanked] v1.5.0-rc.0 { id="v1.5.0-rc.0" }

<small>October 19, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.5.0-rc.0){:target="_blank"}

#### Features

- Add support for the Gloas fork
- Add support for [EIP-8261](https://eips.ethereum.org/EIPS/eip-8261): use scheduled gas limit defaults after Gloas while honoring explicit operator settings
- Add `--builder-urls` flag
- Add `--builder-min-bid` flag
- Add `--builder-max-execution-payment` flag

#### Bugfixes

- Fix race condition in duties update logic ([#339](https://github.com/serenita-org/vero/pull/339))
- Fix voluntary exit signature domain in Keymanager API ([#336](https://github.com/serenita-org/vero/pull/336))

___

## v1.4.2 { id="v1.4.2" }

<small>October 23, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.4.2){:target="_blank"}

#### Bugfixes

- fix: honor `--ignore-spec-mismatch` when beacon spec parsing fails ([#368](https://github.com/serenita-org/vero/pull/368))
- Fix race condition in duties update logic ([#339](https://github.com/serenita-org/vero/pull/339))
- Fix voluntary exit signature domain in Keymanager API ([#336](https://github.com/serenita-org/vero/pull/336))

___

## v1.4.1 { id="v1.4.1" }

<small>July 14, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.4.1){:target="_blank"}

#### Bugfixes

- Ensure attestation data wait tasks are drained ([#320](https://github.com/serenita-org/vero/pull/320))
- Fix shutdown behavior while initializing beacon nodes ([#326](https://github.com/serenita-org/vero/pull/326))

___

## v1.4.0 { id="v1.4.0" }

<small>May 4, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.4.0){:target="_blank"}

#### Features
- Use Python bindings for Grandine's SSZ crates
- Default to SSZ encoding during block proposal flow
- Add `--force-json-wire-format` flag
- Add `--ignore-spec-mismatch` flag
- Use all beacon nodes during doppelganger detection
- Enforce Keymanager API token file owner-only file permissions

#### Bugfixes

- Fix Keymanager API spec deviations and add more input validation

___

## v1.3.3 { id="v1.3.3" }

<small>March 23, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.3.3){:target="_blank"}

#### Features
- Schedule Fusaka on Gnosis Chain

___

## v1.3.2 { id="v1.3.2" }

<small>March 12, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.3.2){:target="_blank"}

#### Features
- Schedule Fusaka on the Chiado testnet

___

## v1.3.1 { id="v1.3.1" }

<small>January 6, 2026</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.3.1){:target="_blank"}

#### Features
- Remove the Holešky testnet from the set of supported networks

#### Bugfixes

- Limit worker count for ProcessPoolExecutor ([#244](https://github.com/serenita-org/vero/pull/244))
- Fix beacon node initialization retry logic ([#246](https://github.com/serenita-org/vero/pull/246))

___

## v1.3.0 { id="v1.3.0" }

<small>November 5, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.3.0){:target="_blank"}

#### Features
- Schedule Fusaka on Ethereum mainnet
- Wait for beacon nodes to become available while starting up
- Optimize finality checkpoint confirmation for low validator counts
- Default gas limit set to 60M for Ethereum mainnet
- Improve block proposal fee recipient handling
- Generate build provenance and SBOM attestations for Vero container images
- Track health of connected remote signers (`remote_signer_score` metric, similar to `beacon_node_score`)
- _Vero Sponsor feature:_ Add support for Devo, a distributed slashing protection database
- Add support for the Fulu fork on the Holešky and Hoodi testnets

#### Bugfixes
- Sync committee duties not being performed for exited validators ([#215](https://github.com/serenita-org/vero/pull/215))
- Incorrect Keymanager API token length ([#189](https://github.com/serenita-org/vero/pull/189))

___

## v1.3.0-rc.0 { id="v1.3.0-rc.0" }

<small>September 25, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.3.0-rc.0){:target="_blank"}

#### Features
- Add support for the Fulu fork on the Holešky and Hoodi testnets

#### Bugfixes
- Incorrect Keymanager API token length

___

## v1.2.0 { id="v1.2.0" }

<small>August 11, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.2.0){:target="_blank"}

#### Features
- Add doppelganger detection on launch using `--enable-doppelganger-detection`
- Attestation consensus optimizations
- Store a limited amount of debug logs in Vero's data directory
- Default gas limit set to 45M for Ethereum mainnet
- Default gas limit set to 60M for the Holešky and Hoodi testnets
- Set default for graffiti value to `Vero <version>`

___

## v1.2.0-rc.0 { id="v1.2.0-rc.0" }

<small>August 1, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.2.0-rc.0){:target="_blank"}

#### Features
- Add doppelganger detection on launch using `--enable-doppelganger-detection`
- Attestation consensus optimizations
- Store a limited amount of debug logs in Vero's data directory
- Default gas limit set to 45M for Ethereum mainnet
- Default gas limit set to 60M for the Holešky and Hoodi testnets

___

## v1.1.3 { id="v1.1.3" }

<small>July 9, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.1.3){:target="_blank"}

#### Bugfixes
- Incorrect serialization of a block attribute leads to the block
  being refused by Nimbus and Prysm beacon nodes

___

## v1.1.2 { id="v1.1.2" }

<small>June 16, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.1.2){:target="_blank"}

#### Features
- Remove some spurious and unnecessary log messages

___

## v1.1.1 { id="v1.1.1" }

<small>June 4, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.1.1){:target="_blank"}

#### Features
- Default gas limit set to 60M for the Holešky testnet and Ethereum mainnet

#### Bugfixes
- Incorrect attester duty updating retry logic while remote signer is unavailable

___

## v1.1.0 { id="v1.1.0" }

<small>May 19, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.1.0){:target="_blank"}

#### Features
- Introduce support for the Keymanager API, enabling per-validator overrides for
  fee recipient, graffiti and gas limit values

___

## v1.1.0-rc.0 { id="v1.1.0-rc.0" }

<small>May 13, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.1.0-rc.0){:target="_blank"}

#### Features
- Introduce support for the Keymanager API, enabling per-validator overrides for
  fee recipient, graffiti and gas limit values

___

## v1.0.0 { id="v1.0.0" }

<small>April 21, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.0.0){:target="_blank"}

#### Features
- Add support for the Electra fork on Ethereum and Gnosis Chain
- Add support for the Electra fork on the Holešky, Hoodi and Chiado testnets
- Add `----DANGER----disable-slashing-detection` CLI flag
- Default gas limit set to 36M for Ethereum mainnet
- Add a warning message for late head events

___

## v1.0.0-rc.2 { id="v1.0.0-rc.2" }

<small>March 16, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.0.0-rc.2){:target="_blank"}

#### Features
- Add support for the Electra fork on the Hoodi and Chiado testnets
- Add `----DANGER----disable-slashing-detection` CLI flag

___

## v1.0.0-rc.1 { id="v1.0.0-rc.1" }

<small>February 14, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.0.0-rc.1){:target="_blank"}

#### Bugfixes
- Incorrect pre-Electra aggregate requests

___

## v1.0.0-rc.0 { id="v1.0.0-rc.0" }

<small>February 13, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v1.0.0-rc.0){:target="_blank"}

#### Features
- Add support for the Electra fork on the Holešky testnet

___

## v0.9.1 { id="v0.9.1" }

<small>February 1, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v0.9.1){:target="_blank"}

#### Features
- Add `--network-custom-config-path` CLI argument
- Default gas limit set to 36M for Ethereum mainnet

___

## v0.9.0 { id="v0.9.0" }

<small>January 20, 2025</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v0.9.0){:target="_blank"}

#### Breaking changes
- Add mandatory `--network` CLI argument

#### Features
- Add per-network gas limit defaults
- Default gas limit set to 36M for the Holešky testnet
- Improvements in shutdown handling
- Track attestation consensus contributions
- Track the value of blocks produced by connected beacon nodes

Metrics            |  Trace Data
:-------------------------:|:-------------------------:
<img width="748" alt="image" src="https://github.com/user-attachments/assets/1d5b0fa0-63fd-4de8-88e2-70ccec307950" />  |  <img width="773" alt="image" src="https://github.com/user-attachments/assets/78c8ed32-70f9-448e-ae2e-90973fcb5559" />

___

## v0.8.3 { id="v0.8.3" }

<small>October 16, 2024</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v0.8.3){:target="_blank"}

#### Bugfixes
- Incorrect value of the `vc_attestation_consensus_failures` metric

___

## v0.8.2 { id="v0.8.2" }

<small>September 24, 2024</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v0.8.2){:target="_blank"}

#### Features
- Various performance optimizations in attestation and aggregation duties

___

## v0.8.1 { id="v0.8.1" }

<small>September 5, 2024</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v0.8.1){:target="_blank"}

#### Features
- Attestation aggregation optimization for high validator counts

#### Bugfixes
- Incorrect beacon node in use when one of them goes offline

___

## v0.8.0 { id="v0.8.0" }

<small>August 24, 2024</small>&nbsp;&nbsp;&nbsp;[:octicons-mark-github-16: GitHub Release](https://github.com/serenita-org/vero/releases/tag/v0.8.0){:target="_blank"}

The first public release of Vero.

#### Features
- Supports Ethereum and Gnosis Chain at the Deneb fork
- Supports all validator duties
- Fully compatible with all CL and EL clients
- Includes support for externally built blocks (mev-boost)
